"""One-click PyInstaller build script for OptiScope v1.1 Windows single-file EXE."""

from __future__ import annotations

import hashlib
import importlib.util
import subprocess
import sys
from pathlib import Path

MIN_PYTHON: tuple[int, int] = (3, 12)
PROJECT_ROOT: Path = Path(__file__).resolve().parents[1]
ICON_REL_PATH: Path = Path("assets/icons/optiscope_icon.ico")
SPEC_REL_PATH: Path = Path("packaging/optiscope.spec")
OUTPUT_EXE_REL_PATH: Path = Path("dist/OptiScope.exe")


def validate_prerequisites(project_root: Path = PROJECT_ROOT) -> list[str]:
    """Validate Python version, PyInstaller availability, and required build inputs."""

    errors: list[str] = []

    if sys.version_info < MIN_PYTHON:
        found = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        errors.append(
            f"Python >= {MIN_PYTHON[0]}.{MIN_PYTHON[1]} is required (found {found})."
        )

    if importlib.util.find_spec("PyInstaller") is None:
        errors.append(
            "PyInstaller is not installed in the active Python environment. "
            "Install packaging dependencies with: pip install '.[packaging]'"
        )

    icon_path = project_root / ICON_REL_PATH
    if not icon_path.is_file():
        errors.append(f"Required icon file not found: {icon_path}")

    spec_path = project_root / SPEC_REL_PATH
    if not spec_path.is_file():
        errors.append(f"Required PyInstaller spec file not found: {spec_path}")

    return errors


def compute_sha256(file_path: Path) -> str:
    """Compute the hexadecimal SHA256 digest of a file."""

    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_executable(project_root: Path = PROJECT_ROOT) -> int:
    """Validate prerequisites, run PyInstaller, and report output EXE metadata."""

    errors = validate_prerequisites(project_root)
    if errors:
        for message in errors:
            print(f"Error: {message}", file=sys.stderr)
        return 1

    print(
        f"Running: {sys.executable} -m PyInstaller --clean --noconfirm packaging/optiscope.spec"
    )

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--clean",
            "--noconfirm",
            "packaging/optiscope.spec",
        ],
        cwd=project_root,
        check=False,
    )
    if completed.returncode != 0:
        print(
            f"Error: PyInstaller exited with status code {completed.returncode}.",
            file=sys.stderr,
        )
        return int(completed.returncode)

    exe_path = (project_root / OUTPUT_EXE_REL_PATH).resolve()
    if not exe_path.is_file():
        print(f"Error: Expected executable was not produced: {exe_path}", file=sys.stderr)
        return 1

    size_bytes = exe_path.stat().st_size
    size_mb = size_bytes / (1024 * 1024)
    sha256_hex = compute_sha256(exe_path)

    print("OptiScope build succeeded:")
    print(f"  Path:   {exe_path}")
    print(f"  Size:   {size_mb:.2f} MB ({size_bytes} bytes)")
    print(f"  SHA256: {sha256_hex}")
    return 0


def main() -> int:
    return build_executable()


if __name__ == "__main__":
    raise SystemExit(main())
