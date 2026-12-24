"""Install and start a language model on this computer.

    python -m scripts.setup_local_model qwen3.5-4b                 # download the runtime and this model
    python -m scripts.setup_local_model qwen3.5-4b --serve         # start it until you press Ctrl+C

Every file is pinned by its SHA-256. A file with another hash is deleted and nothing is installed. Downloads
send nothing about any project. The server listens on 127.0.0.1 only and asks for a key.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import subprocess
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple

import requests

HOME = Path(__file__).resolve().parents[1] / "runs" / "local-llm"
PORT = 8899
CONTEXT = 12288


class File(NamedTuple):
    name: str
    url: str
    size: int
    sha256: str


RUNTIME = File("llama-b13604-bin-win-vulkan-x64.zip",
               "https://github.com/ggml-org/llama.cpp/releases/download/b13604/llama-b13604-bin-win-vulkan-x64.zip",
               31132407, "9abf9b95fa803fb9f8a716b9460283511e4ac590310b72685f8b80932af94e27")
MODELS = {
    "qwen3.5-4b": File("Qwen3.5-4B-Q4_K_M.gguf",
                       "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/"
                       "e87f176479d0855a907a41277aca2f8ee7a09523/Qwen3.5-4B-Q4_K_M.gguf",
                       2740937888, "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4"),
    "qwen3.5-9b": File("Qwen3.5-9B-UD-IQ3_XXS.gguf",
                       "https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/resolve/"
                       "3885219b6810b007914f3a7950a8d1b469d598a5/Qwen3.5-9B-UD-IQ3_XXS.gguf",
                       4016235744, "40d0f32cd3030b04f0784139a589fb63e876cfbf8667d56311b79783c74fd149"),
}


def digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def download(item: File, folder: Path) -> Path:
    """Download one pinned file, or keep the copy that is already there. Nothing unchecked gets the final name."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / item.name
    if path.is_file():
        if digest(path) != item.sha256:
            raise RuntimeError(f"{path} is not the expected file. Remove it and run this again.")
        return path
    part = path.with_name(path.name + ".part")
    checksum, size = hashlib.sha256(), 0
    try:
        with requests.get(item.url, stream=True, timeout=(10, 60)) as response:
            response.raise_for_status()
            with part.open("wb") as file:
                for block in response.iter_content(1 << 20):
                    size += len(block)
                    if size > item.size:
                        raise RuntimeError(f"{item.name} is larger than expected.")
                    checksum.update(block)
                    file.write(block)
        if size != item.size or checksum.hexdigest() != item.sha256:
            raise RuntimeError(f"{item.name} does not have the expected hash. It was deleted.")
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)
    return path


def install(name: str, home: Path = HOME) -> Path:
    """Download the runtime and one model, and return the model's path."""
    archive = download(RUNTIME, home)
    runtime = home / "runtime"
    if not (runtime / "llama-server.exe").is_file():
        with zipfile.ZipFile(archive) as bundle:
            if any(Path(entry).is_absolute() or ".." in Path(entry).parts for entry in bundle.namelist()):
                raise RuntimeError("The runtime archive has unsafe paths.")
            bundle.extractall(runtime)
    return download(MODELS[name], home)


@contextmanager
def served(name: str, home: Path = HOME, port: int = PORT, wait_s: float = 180.0):
    """Run one installed model, with the settings that ``ask_json`` reads, and stop it at the end."""
    item = MODELS[name]
    model, program = home / item.name, home / "runtime" / "llama-server.exe"
    if not model.is_file() or not program.is_file():
        raise RuntimeError(f"{name} is not installed. Run: python -m scripts.setup_local_model {name}")
    if digest(model) != item.sha256:
        raise RuntimeError(f"{model} is not the expected file.")
    base, key = f"http://127.0.0.1:{port}", secrets.token_hex(16)
    try:
        requests.get(base + "/health", timeout=1)
    except requests.RequestException:
        pass
    else:
        raise RuntimeError(f"Port {port} is already in use.")
    settings = {"VAIPER_LLM_BASE_URL": base + "/v1", "VAIPER_LLM_MODEL": name, "VAIPER_LLM_API_KEY": key,
                "VAIPER_LLM_MODEL_SHA256": item.sha256, "VAIPER_LLM_PROVIDER": "local"}
    before = {setting: os.environ.get(setting) for setting in settings}
    with (home / "server.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [str(program), "-m", str(model), "--alias", name, "--host", "127.0.0.1", "--port", str(port),
             "--ctx-size", str(CONTEXT), "--parallel", "1", "--n-gpu-layers", "99", "--jinja", "--reasoning-budget", "0"],
            stdout=log, stderr=subprocess.STDOUT, env={**os.environ, "LLAMA_API_KEY": key})
        try:
            end = time.monotonic() + wait_s
            while True:
                if process.poll() is not None:
                    raise RuntimeError(f"The model server stopped. See {home / 'server.log'}.")
                try:
                    if requests.get(base + "/health", timeout=2).status_code == 200:
                        break
                except requests.RequestException:
                    pass
                if time.monotonic() > end:
                    raise RuntimeError("The model server did not become ready.")
                time.sleep(1)
            os.environ.update(settings)
            yield settings
        finally:
            for setting, value in before.items():
                os.environ.pop(setting, None) if value is None else os.environ.__setitem__(setting, value)
            process.terminate()
            process.wait(timeout=30)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("model", choices=sorted(MODELS))
    parser.add_argument("--home", type=Path, default=HOME, help="Folder for the runtime and models")
    parser.add_argument("--serve", action="store_true", help="Start the installed model instead of downloading it")
    args = parser.parse_args()
    if not args.serve:
        path = install(args.model, args.home)
        print(json.dumps({"model": args.model, "file": str(path), "sha256": MODELS[args.model].sha256}))
        return 0
    with served(args.model, args.home) as settings:
        for name, value in settings.items():
            print(f"$env:{name} = '{value}'")
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
