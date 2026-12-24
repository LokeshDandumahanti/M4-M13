"""Install CalculiX 2.24 with the PARDISO solver into .tools/ (Windows x64).

The official dhondt.de Windows package contains ``ccx_i4.exe``, built with
SPOOLES, PaStiX and PARDISO. PARDISO needs Intel's ``mkl_rt.3.dll``, which the
package does not ship. This script takes it from Intel's ``mkl`` and
``intel-openmp`` wheels on PyPI. Every download is checked against a pinned
SHA-256 before anything is unpacked.

    uv run --no-sync python -m scripts.setup_calculix

``modules.m8_cae_prep.ccx_runner.find_ccx_binary`` finds the result when
``CCX_BIN`` is unset and no ``ccx`` is on PATH. Delete ``.tools/`` to remove it.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / ".tools" / "calculix-2.24"

DOWNLOADS = {
    "calculix": (
        "https://www.dhondt.de/calculix_2.24_4win.zip",
        "8c22c627a2e134b988121a9028a4b0c20fa9aa834448c94040c5cefadee49905",
    ),
    "mkl": (
        "https://files.pythonhosted.org/packages/45/20/f23a068cb474f3cb72ac180d5e7eedf6767b4c75a6e1704f52d0d9a6811d/"
        "mkl-2026.3.0-py2.py3-none-win_amd64.whl",
        "f8bc30732ace86d56da9665d8d6261f110242affb43eadf14d603f19089d28f3",
    ),
    "openmp": (
        "https://files.pythonhosted.org/packages/58/44/e486e8b7871eaa4b0ad325271eab0f5baaa4c964c13a190352edc3d7518a/"
        "intel_openmp-2026.3.0-py2.py3-none-win_amd64.whl",
        "8cfd19b6b5aac0f96e10ec40ed34930b0761142fb4f056e3a495d440ab559785",
    ),
}

# The PARDISO runtime: the MKL single dynamic library, its threading and
# CPU-specific kernels, and the Intel OpenMP runtime.
MKL_DLLS = [
    "mkl_rt.3.dll", "mkl_core.3.dll", "mkl_intel_thread.3.dll", "mkl_sequential.3.dll", "mkl_def.3.dll",
    "mkl_mc3.3.dll", "mkl_avx2.3.dll", "mkl_avx512.3.dll", "mkl_avx10.3.dll", "mkl_vml_def.3.dll",
    "mkl_vml_mc3.3.dll", "mkl_vml_avx2.3.dll", "mkl_vml_avx512.3.dll", "mkl_vml_avx10.3.dll", "mkl_vml_cmpt.3.dll",
]
OPENMP_DLLS = ["libiomp5md.dll"]


def _download(name: str, folder: Path) -> Path:
    url, expected = DOWNLOADS[name]
    path = folder / url.rsplit("/", 1)[-1]
    print(f"Downloading {url}")
    with urllib.request.urlopen(url, timeout=300) as response, path.open("wb") as out:
        shutil.copyfileobj(response, out)
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != expected:
        raise RuntimeError(f"{path.name}: SHA-256 {actual} does not match the pinned {expected}.")
    return path


def _extract_named(archive: Path, names: list[str], target: Path) -> None:
    with zipfile.ZipFile(archive) as bundle:
        members = {Path(item).name: item for item in bundle.namelist() if item.endswith(".dll")}
        for name in names:
            if name not in members:
                raise RuntimeError(f"{archive.name} has no {name}.")
            (target / name).write_bytes(bundle.read(members[name]))


def install(target: Path = TARGET, *, force: bool = False) -> Path:
    if sys.platform != "win32":
        raise SystemExit("This installer is for Windows. On Linux, build ccx with PARDISO or use a distribution package.")
    binary = target / "ccx_i4.exe"
    if binary.is_file() and not force:
        print(f"Already installed: {binary}")
        return binary
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        package = _download("calculix", folder)
        staging = folder / "unpacked"
        with zipfile.ZipFile(package) as bundle:
            bundle.extractall(staging)
        source = next(staging.glob("calculix_*_4win"))
        _extract_named(_download("mkl", folder), MKL_DLLS, source)
        _extract_named(_download("openmp", folder), OPENMP_DLLS, source)
        if target.exists():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), target)
    print(f"Installed {binary}")
    return binary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--force", action="store_true", help="Reinstall even if the build is present")
    install(force=parser.parse_args().force)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
