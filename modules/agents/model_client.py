"""The only place that sends text to a language model.

A project's ``data_policy`` decides where its data may go. ``local_only``, the default, allows this computer
and nothing else. The address is checked before anything is sent, and redirects and proxies are not used,
because either could carry the data to another machine.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import requests

from core.project import Project

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


class ModelUnavailable(RuntimeError):
    """No model answered. An agent stops here; it never falls back to rules."""


class LocalOnlyError(ModelUnavailable):
    """The address is not on this computer, and the project does not allow that."""


@dataclass(frozen=True)
class ModelReply:
    """One reply. ``problem`` says why ``data`` is missing."""
    text: str
    data: dict | None
    problem: str | None
    model: str
    seconds: float
    usage: dict


def is_local_only(project: Project | None) -> bool:
    return project is None or project.spec.data_policy == "local_only"


def require_local(url: str, project: Project | None) -> None:
    """Refuse an address that the project's data may not be sent to."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        parts = host = None
    if not host or parts.scheme not in ("http", "https"):
        raise LocalOnlyError("The model address is not a valid http address.")
    if is_local_only(project) and host not in LOCAL_HOSTS:
        name = project.spec.name if project else "This project"
        raise LocalOnlyError(f"{name} keeps its data on this computer, so {host} was not contacted.")


def post_json(url: str, payload: dict, project: Project | None, *, headers: dict | None = None,
              timeout: float | tuple[float, float] = (3, 80)) -> dict:
    """Send one request to an allowed address and return its JSON reply."""
    require_local(url, project)
    with requests.Session() as session:
        session.trust_env = not is_local_only(project)
        response = session.post(url, json=payload, headers=headers, timeout=timeout, allow_redirects=False)
    if response.is_redirect:
        raise ModelUnavailable("The model server tried to redirect the request. It was not followed.")
    response.raise_for_status()
    return response.json()


def ask_json(messages: list[dict], schema: dict, project: Project, *, max_tokens: int = 2048,
             seed: int = 1, temperature: float = 0.0, timeout_s: float = 600.0) -> ModelReply:
    """Ask the model for one JSON object that follows ``schema``.

    The server only enforces part of a JSON schema, so the caller must still validate ``data``.
    """
    base = os.getenv("VAIPER_LLM_BASE_URL")
    if not base:
        raise ModelUnavailable("No model is set up. Start one with scripts.setup_local_model.")
    model = os.getenv("VAIPER_LLM_MODEL", "vaiper-local")
    key = os.getenv("VAIPER_LLM_API_KEY")
    payload = {
        "model": model, "messages": messages, "stream": False, "temperature": temperature, "seed": seed,
        "max_tokens": max_tokens, "chat_template_kwargs": {"enable_thinking": False},
        "response_format": {"type": "json_schema", "json_schema": {"name": "draft", "strict": True, "schema": schema}},
    }
    started = time.monotonic()
    try:
        reply = post_json(base.rstrip("/") + "/chat/completions", payload, project,
                          headers={"Authorization": f"Bearer {key}"} if key else None, timeout=(3, timeout_s))
        choice = reply["choices"][0]
        text = choice["message"]["content"] or ""
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as error:
        raise ModelUnavailable(f"The model did not answer: {type(error).__name__}.") from error
    data, problem = None, None
    if choice.get("finish_reason") == "length":
        problem = "The reply was cut off at the length limit."
    else:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as error:
            problem = f"The reply is not valid JSON: {error.msg}."
        if data is not None and not isinstance(data, dict):
            data, problem = None, "The reply is not a JSON object."
        elif data is None and problem is None:
            problem = "The reply is empty."
    return ModelReply(text, data, problem, model, time.monotonic() - started, reply.get("usage") or {})
