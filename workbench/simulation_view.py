"""Read-only surface meshes and nodal CalculiX fields for the workbench.

No contour is inferred from a summary maximum. FRD datasets are kept in their
own frames, and missing or incomplete nodal fields remain unavailable.
ASCII layout: https://www.feacluster.com/CalculiX/cgx_2.18/doc/cgx/node222.html
"""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
import json
import hashlib
import math
from pathlib import Path
import re

SAFE = re.compile(r"[A-Za-z0-9_.-]+")
NUMBER = re.compile(r"[-+]?(?:\d*\.\d+|\d+\.?\d*)(?:[EeDd][-+]?\d+)?")
MAX_INPUT_BYTES = 256 * 1024 * 1024
MAX_FRD_BYTES = 1536 * 1024 * 1024
TET_NODES = {"C3D4": 4, "C3D10": 10}
UNITS = {"length": "mm", "displacement": "mm", "stress": "MPa", "force": "N"}


def _json(path: Path, fallback):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return fallback


def _inside(path: Path, root: Path) -> Path:
    path = path.resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("Simulation inputs must remain inside the selected run.")
    return path


def _signature(path: Path):
    stat = path.stat()
    return str(path.resolve()), stat.st_mtime_ns, stat.st_size


@lru_cache(maxsize=32)
def _digest(path: str, _modified: int, _size: int):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _finite(values):
    if not all(math.isfinite(value) for value in values):
        raise ValueError("Simulation data contains a non-finite number.")
    return values


@lru_cache(maxsize=16)
def _read_input(path_string: str, _modified: int, size: int):
    if size > MAX_INPUT_BYTES:
        raise ValueError("This input file exceeds the visualization size limit.")
    nodes, elements, sets, includes, boundaries, loads, distributed = {}, [], {}, [], [], [], []
    section, options, step, pending = "", {}, 0, []
    unsupported = set()
    path = Path(path_string)
    with path.open(encoding="utf-8", errors="strict") as stream:
        for raw in stream:
            line = raw.strip()
            if not line or line.startswith("**"):
                continue
            if line.startswith("*"):
                if pending:
                    raise ValueError("Truncated finite-element connectivity in " + path.name)
                parts = [item.strip() for item in line[1:].split(",")]
                section = parts[0].upper()
                options = {}
                for item in parts[1:]:
                    key, _, value = item.partition("=")
                    options[key.strip().upper()] = value.strip().strip("\"'")
                if section == "INCLUDE":
                    includes.append(options.get("INPUT", ""))
                if section == "STEP":
                    step += 1
                if section == "ELEMENT" and options.get("TYPE", "").upper() not in TET_NODES:
                    unsupported.add(options.get("TYPE", "unknown"))
                continue
            tokens = [item.strip() for item in line.split(",") if item.strip()]
            if section == "NODE":
                if len(tokens) < 4:
                    raise ValueError("Incomplete mesh coordinate in " + path.name)
                node_id = int(tokens[0])
                nodes[node_id] = tuple(_finite([float(x) for x in tokens[1:4]]))
                if options.get("NSET"):
                    sets.setdefault(options["NSET"].upper(), []).append(node_id)
            elif section == "ELEMENT":
                kind = options.get("TYPE", "").upper()
                if kind not in TET_NODES:
                    continue
                pending.extend(int(item) for item in tokens)
                width = TET_NODES[kind] + 1
                if len(pending) == width:
                    elements.append((kind, tuple(pending[1:])))
                    pending = []
                elif len(pending) > width:
                    raise ValueError("Invalid finite-element connectivity in " + path.name)
            elif section == "NSET":
                name = options.get("NSET", "").upper()
                if not name:
                    continue
                if "GENERATE" in options:
                    start, stop = int(tokens[0]), int(tokens[1])
                    stride = int(tokens[2]) if len(tokens) > 2 else 1
                    if stride <= 0 or stop < start or (stop - start) // stride > 2_000_000:
                        raise ValueError("Invalid generated mesh node set.")
                    sets.setdefault(name, []).extend(range(start, stop + 1, stride))
                else:
                    sets.setdefault(name, []).extend(int(item) if item.lstrip("-").isdigit() else item.upper() for item in tokens)
            elif section == "BOUNDARY":
                boundaries.append((step, tuple(tokens)))
            elif section == "CLOAD":
                loads.append((step, "NEW" if options.get("OP", "").upper() == "NEW" else "MOD", tuple(tokens)))
            elif section == "DLOAD":
                distributed.append((step, tuple(tokens)))
    if pending:
        raise ValueError("Truncated finite-element connectivity in " + path.name)
    return {"nodes": nodes, "elements": elements, "sets": sets, "includes": includes,
            "boundaries": boundaries, "loads": loads, "distributed": distributed, "unsupported": sorted(unsupported)}


def _input_files(deck: Path, run: Path, seen=None):
    seen = set() if seen is None else seen
    deck = _inside(deck, run)
    if deck in seen:
        raise ValueError("Circular or repeated simulation input include.")
    seen.add(deck)
    if len(seen) > 32:
        raise ValueError("Too many simulation input includes.")
    parsed = _read_input(*_signature(deck))
    result = [(deck, parsed)]
    for name in parsed["includes"]:
        if not name:
            raise ValueError("Simulation input include has no filename.")
        result.extend(_input_files(deck.parent / name, run, seen))
    return result


def _resolve_set(value, sets, seen=None):
    if isinstance(value, int) or str(value).lstrip("-").isdigit():
        return [int(value)]
    name = str(value).upper()
    seen = set() if seen is None else set(seen)
    if name in seen:
        raise ValueError("Circular simulation node-set reference.")
    seen.add(name)
    return [node for item in sets.get(name, []) for node in _resolve_set(item, sets, seen)]


@lru_cache(maxsize=3)
def _surface(signatures: tuple):
    nodes, elements = {}, []
    unsupported = set()
    for signature in signatures:
        item = _read_input(*signature)
        nodes.update(item["nodes"])
        elements.extend(item["elements"])
        unsupported.update(item["unsupported"])
    if unsupported:
        raise ValueError("Surface visualization supports C3D4/C3D10 solids; unsupported elements: " + ", ".join(sorted(unsupported)))
    if not nodes or not elements:
        raise ValueError("No supported volume mesh is saved for this case.")
    # Retain the first face and its incidence count. Shared interior faces are
    # removed, and non-manifold topology is rejected rather than shown as skin.
    faces = {}
    for kind, n in elements:
        if any(node not in nodes for node in n):
            raise ValueError("A finite element references a missing mesh node.")
        corner_faces = [(0, 2, 1, 3), (0, 1, 3, 2), (1, 2, 3, 0), (2, 0, 3, 1)]
        middle = [(6, 5, 4), (4, 8, 7), (5, 9, 8), (6, 7, 9)]
        for index, (a, b, c, opposite) in enumerate(corner_faces):
            face = (n[a], n[b], n[c])
            key = tuple(sorted(face))
            if key in faces:
                count, saved, other = faces[key]
                faces[key] = (count + 1, saved, other)
            else:
                if kind == "C3D10":
                    face += tuple(n[j] for j in middle[index])
                faces[key] = (1, face, n[opposite])
    triangles = []
    for count, face, opposite in faces.values():
        if count > 2:
            raise ValueError("The saved mesh has non-manifold element faces.")
        if count != 1:
            continue
        a, b, c = (nodes[node] for node in face[:3])
        d = nodes[opposite]
        ab, ac, ad = ([q - p for p, q in zip(a, point)] for point in (b, c, d))
        cross = (ab[1]*ac[2]-ab[2]*ac[1], ab[2]*ac[0]-ab[0]*ac[2], ab[0]*ac[1]-ab[1]*ac[0])
        if sum(x*y for x, y in zip(cross, ad)) > 0:
            face = (face[0], face[2], face[1]) + ((face[5], face[4], face[3]) if len(face) == 6 else ())
        if len(face) == 6:
            a, b, c, ab, bc, ca = face
            triangles.extend([(a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca)])
        else:
            triangles.append(face)
    node_ids = sorted({node for triangle in triangles for node in triangle})
    index = {node: i for i, node in enumerate(node_ids)}
    return {"vertices": [value for node in node_ids for value in nodes[node]],
            "triangles": [index[node] for triangle in triangles for node in triangle],
            "node_ids": node_ids, "node_count": len(nodes), "element_count": len(elements),
            "surface_node_count": len(node_ids), "surface_triangle_count": len(triangles),
            "element_types": sorted({kind for kind, _ in elements})}


def _markers(files):
    nodes, sets = {}, {}
    for _, item in files:
        nodes.update(item["nodes"])
        for name, values in item["sets"].items():
            sets.setdefault(name, []).extend(values)
    fixed = defaultdict(set)
    forces = defaultdict(lambda: [0., 0., 0.])
    # The first physical analysis step is previewed. Later steps may unload the
    # model; these markers are not silently relabelled as later-frame loading.
    for _, item in files:
        for step, values in item["boundaries"]:
            if step > 1 or len(values) < 2:
                continue
            first = int(values[1]); last = int(values[2]) if len(values) > 2 else first
            prescribed = float(values[3]) if len(values) > 3 else 0.
            for node in _resolve_set(values[0], sets):
                if node in nodes and prescribed == 0:
                    fixed[node].update(range(first, last + 1))
        for step, _op, values in item["loads"]:
            if step > 1 or len(values) < 3:
                continue
            dof = int(values[1])
            amount = float(values[2])
            if 1 <= dof <= 3 and amount:
                for node in _resolve_set(values[0], sets):
                    if node in nodes:
                        forces[node][dof-1] += amount
    distributed = [{"region": values[0], "type": values[1], "parameters": list(values[2:])}
                   for _, item in files for step, values in item["distributed"] if step <= 1 and len(values) > 1]
    return {"fixed": [{"node_id": node, "position": list(nodes[node]), "dofs": sorted(dofs)} for node, dofs in sorted(fixed.items())],
            "loads": [{"node_id": node, "position": list(nodes[node]), "vector": _finite(vector)} for node, vector in sorted(forces.items())],
            "distributed": distributed,
            "basis": "Saved deck boundary conditions and point loads at the first analysis step; rigid-body reference nodes may lie off the surface.",
            "step": 1}


def _nodal_line(line: str):
    """FRD records use I5 or I10 followed by E12.5 components."""
    for end in (13, 8):
        try:
            node = int(line[3:end])
            payload = line[end:].rstrip()
            values = [float(payload[i:i+12].replace("D", "E")) for i in range(0, len(payload), 12) if payload[i:i+12].strip()]
            return node, _finite(values)
        except ValueError:
            pass
    raise ValueError("Invalid or non-finite ASCII FRD nodal record.")


def _frame_header(line):
    try:
        time = float(line[12:24].replace("D", "E"))
        count = int(line[24:36])
        step = int(line[58:63])
        form = int(line[73:75]) if line[73:75].strip() else 1
    except ValueError as exc:
        raise ValueError("Unrecognized FRD result header; ASCII long/short records are required.") from exc
    if form not in (0, 1):
        raise ValueError("Binary FRD output is not supported; use *NODE FILE and *EL FILE ASCII output.")
    _finite([time])
    return {"step": step, "value": time, "declared_nodes": count, "format": form}


@lru_cache(maxsize=2)
def _frd_index(path_string, _modified, size):
    if size > MAX_FRD_BYTES:
        raise ValueError("The FRD file exceeds the visualization size limit.")
    frames, coordinates = [], {}
    ended = False
    in_coordinates, header, block, components, start, count, previous = False, None, None, [], None, 0, None
    with Path(path_string).open("rb") as stream:
        while raw := stream.readline(16384):
            if len(raw) == 16384 and not raw.endswith(b"\n"):
                raise ValueError("FRD contains an oversized or binary record.")
            if b"\x00" in raw:
                raise ValueError("Binary FRD output is not supported; save ASCII nodal fields.")
            try:
                line = raw.decode("ascii")
            except UnicodeDecodeError as exc:
                raise ValueError("Binary or invalid FRD output is not supported.") from exc
            stripped = line.strip()
            if stripped == "9999":
                ended = True
            if re.match(r"^2C(?:\s|$)", stripped):
                in_coordinates = True
            elif stripped.startswith("100C"):
                if block or in_coordinates:
                    raise ValueError("Truncated FRD block before the next result header.")
                header = _frame_header(line)
            elif line[1:3] == "-4":
                if header is None:
                    raise ValueError("FRD result block has no frame header.")
                block = line[5:13].strip().upper()
                components, count, previous = [], 0, None
                start = stream.tell()
            elif block and line[1:3] == "-5":
                components.append(line[5:13].strip().upper())
            elif line[1:3] == "-1":
                if in_coordinates:
                    node, values = _nodal_line(line)
                    if len(values) != 3:
                        raise ValueError("Incomplete FRD mesh coordinate.")
                    coordinates[node] = tuple(values)
                elif block:
                    count += 1
            elif line[1:3] == "-3":
                if in_coordinates:
                    in_coordinates = False
                elif block:
                    if block in {"DISP", "STRESS"}:
                        if count != header["declared_nodes"]:
                            raise ValueError("FRD result block is incomplete: nodal record count differs from its header.")
                        key = (header["step"], header["value"])
                        if not frames or frames[-1]["key"] != key or block in frames[-1]["blocks"]:
                            frames.append({"key": key, **header, "blocks": {}})
                        frames[-1]["blocks"][block] = {"start": start, "end": stream.tell(), "components": components}
                    block = None
    if block or in_coordinates or not ended:
        raise ValueError("FRD output is truncated; the last nodal block is incomplete.")
    if not coordinates:
        raise ValueError("FRD has no readable mesh coordinates.")
    return coordinates, frames


def _read_field(path, block, wanted, minimum):
    values = {}
    with path.open("rb") as stream:
        stream.seek(block["start"])
        while stream.tell() < block["end"]:
            line = stream.readline(16384).decode("ascii")
            if line[1:3] == "-1":
                node, numbers = _nodal_line(line)
                if node in wanted:
                    if len(numbers) < minimum:
                        raise ValueError("FRD field does not contain the required components.")
                    if node in values:
                        raise ValueError("FRD field repeats a surface node.")
                    values[node] = numbers[:minimum]
    if len(values) != len(wanted):
        raise ValueError("FRD field is missing surface-node values; partial fields are not coloured.")
    return values


def _case_entries(run):
    manifest = _json(run / "m8_cae" / "deck_manifest.json", {})
    entries = manifest.get("decks", [])
    if not entries:
        entries = [{"load_case_id": path.stem, "deck": path.relative_to(run).as_posix()} for path in sorted((run / "m8_cae").glob("*.inp")) if not path.stem.endswith(("_mesh", "_sets"))]
    output = []
    seen = set()
    for entry in entries:
        case_id = entry.get("load_case_id", "")
        if not SAFE.fullmatch(case_id) or case_id.startswith(".") or case_id in seen:
            continue
        deck = _inside(run / entry.get("deck", ""), run)
        if not deck.is_file():
            continue
        seen.add(case_id)
        output.append({**entry, "id": case_id, "label": entry.get("dvp_id", case_id) + " · " + case_id,
                       "deck": deck.relative_to(run).as_posix(), "analysis_type": entry.get("analysis_type", "unknown")})
    return output


def _records(run, entry):
    records = []
    activity = entry.get("dvp_id")
    if not activity:
        return records
    for path in (run / "verification_evidence").glob("*.json"):
        try:
            path = _inside(path, run)
            record = _json(path, {})
            if record.get("run_id") == run.name and record.get("source") == "CALCULIX" and record.get("activity_id") == activity:
                records.append((path, record))
        except (ValueError, OSError):
            continue
    return sorted(records, key=lambda item: (item[1].get("recorded_at", ""), item[1].get("id", "")), reverse=True)


def _record_output(run, record, suffix=".frd"):
    for relative in record.get("output_files", []):
        if not isinstance(relative, str) or Path(relative).suffix.lower() != suffix:
            continue
        try:
            path = _inside(run / relative, run)
            if path.is_file():
                return path
        except ValueError:
            continue
    return None


def _result_source(run, entry, files, suffix=".frd"):
    """Resolve normal app solves retained under verification_evidence, by hashes.

    The source deck's adjacent FRD is only a fallback for standalone/imported
    solves. Recorded assembly solves must not be projected onto a nominal mesh.
    """
    records = _records(run, entry)
    reason = None
    expected = {path.relative_to(run).as_posix(): _digest(*_signature(path)) for path, _ in files}
    plan = run / "m7_dvp/dvp_package.json"
    plan_digest = _digest(*_signature(plan)) if plan.is_file() else None
    for record_path, record in records:
        source = _record_output(run, record, suffix)
        if source is None:
            continue
        solver = record.get("solver_result") or {}
        if record.get("working_load_assembly"):
            reason = "The saved result belongs to a separate reviewed assembly mesh. It cannot be coloured on this nominal part mesh."
            continue
        if solver.get("completed") is not True or solver.get("return_code") not in (None, 0) or record.get("outcome") not in ("EVALUATED", "PASSED", "FAILED"):
            reason = "A retained solver result is incomplete or failed; its nodal contour is unavailable."
            continue
        if not plan_digest or record.get("plan_sha256") != plan_digest:
            reason = "The retained solver evidence does not match the current verification plan."
            continue
        inputs = {str(item.get("file", "")).replace("\\", "/"): item.get("sha256") for item in record.get("inputs", [])}
        if inputs != expected:
            reason = "The retained solver evidence does not match the current deck and mesh input hashes."
            continue
        execution = record.get("execution") or {}
        if execution:
            try:
                snapshot = _inside(run / execution.get("deck_file", ""), run)
                if not snapshot.is_file() or _digest(*_signature(snapshot)) != execution.get("deck_sha256"):
                    raise ValueError("Changed execution deck")
                original = (run / entry["deck"]).read_text(encoding="utf-8")
                from modules.m7_dvp.evidence import fast_settings
                fast, _ = fast_settings(original)
                iterative = re.sub(r"(?im)^\*STATIC[ \t]*$", "*STATIC, SOLVER=ITERATIVE CHOLESKY", original)
                executed = snapshot.read_text(encoding="utf-8")
                if executed not in (original, fast, iterative):
                    raise ValueError("Unverified execution override")
            except (OSError, ValueError):
                reason = "The retained execution deck cannot be verified against the current source model."
                continue
        return source, {"path": record_path.relative_to(run).as_posix(), "id": record.get("id"),
                        "recorded_at": record.get("recorded_at"), "solver_result": solver,
                        "verified_input_hashes": expected, "plan_sha256": plan_digest,
                        "execution": execution}, None
    if reason:
        return None, None, reason
    direct = _inside((run / entry["deck"]).with_suffix(suffix), run)
    return (direct, None, None) if direct.is_file() else (None, None, None)


def cases(run: Path):
    run = run.resolve()
    def has_result(entry):
        return (run / entry["deck"]).with_suffix(".frd").is_file() or any(
            (record.get("solver_result") or {}).get("completed") is True and _record_output(run, record)
            for _, record in _records(run, entry))
    return {"run": run.name, "units": UNITS, "cases": [{
        "id": entry["id"], "label": entry["label"], "analysis_type": entry["analysis_type"],
        "has_results": bool(has_result(entry)),
        "field_status": "RESULT_FILE_AVAILABLE" if has_result(entry) else "MESH_ONLY",
        "screening_only": entry.get("screening_only", False), "req_ids": entry.get("req_ids", [])
    } for entry in _case_entries(run)]}


def view(run: Path, case_id: str, frame_index: int | None = None):
    run = run.resolve()
    if not SAFE.fullmatch(case_id) or case_id.startswith("."):
        raise FileNotFoundError("Simulation case not found.")
    entry = next((entry for entry in _case_entries(run) if entry["id"] == case_id), None)
    if not entry:
        raise FileNotFoundError("Simulation case not found.")
    deck = _inside(run / entry["deck"], run)
    files = _input_files(deck, run)
    # Surface caching excludes the case's reference-node-only deck when possible,
    # so all load cases sharing one mesh reuse its large extracted skin.
    mesh_files = [(path, item) for path, item in files if item["elements"]]
    if not mesh_files:
        raise ValueError("No supported volume mesh is saved for this case.")
    signatures = tuple(_signature(path) for path, _ in mesh_files)
    mesh = _surface(signatures)
    boundary = _markers(files)
    frd, evidence, source_error = _result_source(run, entry, files)
    warnings = ["Contours are visualization of nodal, extrapolated/averaged solver output; they do not constitute engineering approval."]
    if boundary["distributed"]:
        warnings.append("This deck also contains distributed/body loads. The point-load arrows do not represent those loads; their saved definitions are available in boundary.distributed.")
    validity = "SCREENING_ONLY" if entry.get("screening_only") else "UNREVIEWED_VISUALIZATION"
    material_status, fixture_status = "UNKNOWN", "UNKNOWN"
    with deck.open(encoding="utf-8") as stream:
        for _ in range(40):
            line = stream.readline()
            if not line:
                break
            if "MATERIAL_MODEL_STATUS:" in line:
                material_status = line.split("MATERIAL_MODEL_STATUS:", 1)[1].strip()
            if "FIXTURE_MODEL_STATUS:" in line:
                fixture_status = line.split("FIXTURE_MODEL_STATUS:", 1)[1].strip()
    if material_status == "UNVALIDATED":
        validity = "EXPLORATORY_ONLY"
    response = {"run": run.name, "case": entry, "mesh": mesh, "fields": {}, "boundary": boundary,
                "units": UNITS, "frames": [], "selected_frame": None, "status": "MESH_ONLY",
                "field_status": "MESH_ONLY", "warnings": warnings,
                "engineering_validity": validity, "material_status": material_status, "fixture_status": fixture_status,
                "provenance": {"deck": entry["deck"], "source_files": [{"path": path.relative_to(run).as_posix(), "modified_ns": path.stat().st_mtime_ns, "bytes": path.stat().st_size} for path, _ in files]},
                "available_fields": ["mesh"]}
    if source_error:
        response.update(status="UNAVAILABLE_RESULTS", field_status="UNAVAILABLE_RESULTS")
        warnings.append(source_error)
        return response
    if frd is None:
        warnings.append("No nodal solver result file is saved for this case. Mesh and saved loads/supports are shown; stress and deformation contours are unavailable.")
        return response
    response["provenance"]["result_file"] = {"path": frd.relative_to(run).as_posix(), "modified_ns": frd.stat().st_mtime_ns, "bytes": frd.stat().st_size}
    if evidence:
        response["provenance"]["evidence"] = evidence
        response["engineering_validity"] = evidence["solver_result"].get("engineering_validity", validity)
        response["material_status"] = evidence["solver_result"].get("material_status", material_status)
    if not evidence and frd.stat().st_mtime_ns < max(path.stat().st_mtime_ns for path, _ in files):
        response.update(status="STALE_RESULTS", field_status="STALE_RESULTS")
        warnings.append("The result file predates its current deck or mesh. Regenerate this case before displaying its contour.")
        return response
    try:
        coordinates, frames = _frd_index(*_signature(frd))
        node_ids = mesh["node_ids"]
        wanted = set(node_ids)
        for index, node in enumerate(node_ids):
            position = coordinates.get(node)
            original = mesh["vertices"][3*index:3*index+3]
            if position is None or any(not math.isclose(a, b, rel_tol=2e-5, abs_tol=1e-3) for a, b in zip(position, original)):
                raise ValueError("FRD surface nodes do not match the selected deck mesh.")
        response["frames"] = [{"index": i, "step": item["step"], "value": item["value"],
                               "label": f"Frame {i+1} · step {item['step']} · value {item['value']:g}",
                               "fields": ["displacement" if name == "DISP" else "von_mises" for name in item["blocks"]]} for i, item in enumerate(frames)]
        if not frames:
            raise ValueError("The result file has no complete displacement or stress dataset.")
        selected = frame_index if frame_index is not None else next((i for i, frame in enumerate(frames) if {"DISP", "STRESS"}.issubset(frame["blocks"])), 0)
        if selected < 0 or selected >= len(frames):
            raise IndexError("Choose an available simulation frame.")
        frame = frames[selected]
        response["selected_frame"] = selected
        response["frame"] = response["frames"][selected]
        response["frame_selection"] = "Explicit frame" if frame_index is not None else "First complete displacement/stress frame, or first available frame; no loaded/unloaded assumption."
        if frame["step"] != boundary["step"]:
            warnings.append("Load/support markers describe deck step 1; the selected result frame is from another step.")
        if "DISP" in frame["blocks"]:
            vectors = _read_field(frd, frame["blocks"]["DISP"], wanted, 3)
            flat = [value for node in node_ids for value in vectors[node]]
            magnitude = [math.hypot(*vectors[node]) for node in node_ids]
            response["fields"]["displacement"] = {"values": flat, "vectors": flat, "magnitude": _finite(magnitude), "unit": "mm", "min": min(magnitude), "max": max(magnitude)}
        if "STRESS" in frame["blocks"]:
            stresses = _read_field(frd, frame["blocks"]["STRESS"], wanted, 6)
            values = []
            components = frame["blocks"]["STRESS"]["components"]
            if components[:6] not in (["SXX", "SYY", "SZZ", "SXY", "SYZ", "SZX"], ["SXX", "SYY", "SZZ", "SXY", "SYZ", "SXZ"]):
                raise ValueError("Stress component ordering is unsupported; a von Mises contour cannot be verified.")
            for node in node_ids:
                xx, yy, zz, xy, yz, zx = stresses[node]
                values.append(math.hypot((xx-yy)/math.sqrt(2), (yy-zz)/math.sqrt(2), (zz-xx)/math.sqrt(2), math.sqrt(3)*xy, math.sqrt(3)*yz, math.sqrt(3)*zx))
            _finite(values)
            response["fields"]["von_mises"] = {"values": values, "unit": "MPa", "min": min(values), "max": max(values), "basis": "von Mises from FRD nodal extrapolated/averaged stress tensor"}
            from workbench.hotspot_diagnostics import for_run
            try:
                response['hotspot_diagnostic'] = for_run(run, files, mesh, values)
                if message := response['hotspot_diagnostic'].get('warning'):
                    warnings.append(message)
            except (ValueError, OSError, KeyError, AttributeError) as error:
                response['hotspot_diagnostic'] = {'status': 'UNAVAILABLE', 'reason': str(error)}
        response["available_fields"].extend(response["fields"])
        response.update(status="FIELDS_AVAILABLE", field_status="FIELDS_AVAILABLE")
    except IndexError as error:
        raise ValueError(str(error)) from error
    except (ValueError, OSError, UnicodeError) as error:
        response["fields"] = {}
        response["available_fields"] = ["mesh"]
        response.update(status="UNAVAILABLE_RESULTS", field_status="UNAVAILABLE_RESULTS")
        warnings.append(str(error))
    return response
