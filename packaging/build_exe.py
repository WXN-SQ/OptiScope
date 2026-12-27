"""Build the OptiScope onedir application and optional Inno Setup installer."""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path

MIN_PYTHON: tuple[int, int] = (3, 12)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
ICON_REL_PATH = Path("assets/icons/optiscope_icon.ico")
SPEC_REL_PATH = Path("packaging/optiscope.spec")
ISS_REL_PATH = Path("packaging/optiscope.iss")
DEFAULT_DIST_REL_PATH = Path("dist")
DEFAULT_WORK_REL_PATH = Path("build")
RELEASE_BASE_URL = "https://github.com/WXN-SQ/OptiScope/releases/download"


def read_app_version(project_root: Path = PROJECT_ROOT) -> str:
    """Read ``core/version.py`` without importing it, then fall back to pyproject."""

    version_module = project_root / "core" / "version.py"
    if version_module.is_file():
        tree = ast.parse(version_module.read_text(encoding="utf-8"), filename=str(version_module))
        for statement in tree.body:
            if isinstance(statement, (ast.Assign, ast.AnnAssign)):
                targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
                if any(isinstance(target, ast.Name) and target.id == "APP_VERSION" for target in targets):
                    value = ast.literal_eval(statement.value)
                    if isinstance(value, str) and value:
                        return value
    with (project_root / "pyproject.toml").open("rb") as handle:
        value = tomllib.load(handle)["project"]["version"]
    if not isinstance(value, str) or not value:
        raise ValueError("project.version must be a non-empty string")
    return value


def compute_sha256(file_path: Path) -> str:
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_iscc() -> Path | None:
    """Locate Inno Setup 6 from PATH or its standard installation directories."""

    if executable := shutil.which("ISCC.exe") or shutil.which("ISCC"):
        return Path(executable).resolve()
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
    ]
    return next((path.resolve() for path in candidates if path.is_file()), None)


def validate_prerequisites(
    project_root: Path = PROJECT_ROOT, *, installer: bool = False
) -> list[str]:
    errors: list[str] = []
    if sys.version_info < MIN_PYTHON:
        found = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        errors.append(f"Python >= 3.12 is required (found {found}).")
    if importlib.util.find_spec("PyInstaller") is None:
        errors.append("PyInstaller is not installed; install the packaging extra.")
    for relative in (ICON_REL_PATH, SPEC_REL_PATH):
        if not (project_root / relative).is_file():
            errors.append(f"Required build input not found: {project_root / relative}")
    if installer:
        if not (project_root / ISS_REL_PATH).is_file():
            errors.append(f"Required build input not found: {project_root / ISS_REL_PATH}")
        if find_iscc() is None:
            errors.append("Inno Setup 6 ISCC.exe was not found.")
    return errors


def write_latest_manifest(installer_path: Path, version: str) -> Path:
    """Write the release manifest beside an installer using its exact digest and size."""

    output_path = installer_path.with_name("latest.json")
    payload = {
        "schema_version": "1.0",
        "version": version,
        "published_at": datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "release_notes": f"OptiScope v{version}",
        "installer": {
            "filename": installer_path.name,
            "url": f"{RELEASE_BASE_URL}/v{version}/{installer_path.name}",
            "sha256": compute_sha256(installer_path),
            "size_bytes": installer_path.stat().st_size,
        },
        "min_supported_version": "0.1.0",
    }
    output_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return output_path


def _resolve_output_path(project_root: Path, value: Path | None, default: Path) -> Path:
    path = default if value is None else value
    return (path if path.is_absolute() else project_root / path).resolve()


def build_executable(
    project_root: Path = PROJECT_ROOT,
    *,
    distpath: Path | None = None,
    workpath: Path | None = None,
    installer: bool = False,
) -> int:
    """Build the onedir tree and, when requested, compile the installer and manifest."""

    errors = validate_prerequisites(project_root, installer=installer)
    if errors:
        for message in errors:
            print(f"Error: {message}", file=sys.stderr)
        return 1

    resolved_dist = _resolve_output_path(project_root, distpath, DEFAULT_DIST_REL_PATH)
    resolved_work = _resolve_output_path(project_root, workpath, DEFAULT_WORK_REL_PATH)
    spec_path = (project_root / SPEC_REL_PATH).resolve()
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--clean",
        "--noconfirm",
        "--distpath",
        str(resolved_dist),
        "--workpath",
        str(resolved_work),
        str(spec_path),
    ]
    print(f"Running: {subprocess.list2cmdline(command)}")
    completed = subprocess.run(command, cwd=project_root, check=False)
    if completed.returncode:
        print(f"Error: PyInstaller exited with {completed.returncode}.", file=sys.stderr)
        return int(completed.returncode)

    application_dir = resolved_dist / "OptiScope"
    executable_path = application_dir / "OptiScope.exe"
    if not executable_path.is_file():
        print(f"Error: expected executable not produced: {executable_path}", file=sys.stderr)
        return 1
    print(f"Onedir: {application_dir}")
    print(f"Executable: {executable_path} ({executable_path.stat().st_size} bytes)")

    if not installer:
        return 0

    version = read_app_version(project_root)
    installer_dir = resolved_dist / "installer"
    installer_dir.mkdir(parents=True, exist_ok=True)
    iscc = find_iscc()
    assert iscc is not None
    iss_command = [
        str(iscc),
        f"/DMyAppVersion={version}",
        f"/DSourceDir={application_dir}",
        f"/DProjectRoot={project_root.resolve()}",
        f"/DOutputDir={installer_dir}",
        str((project_root / ISS_REL_PATH).resolve()),
    ]
    print(f"Running: {subprocess.list2cmdline(iss_command)}")
    completed = subprocess.run(iss_command, cwd=project_root, check=False)
    if completed.returncode:
        print(f"Error: ISCC exited with {completed.returncode}.", file=sys.stderr)
        return int(completed.returncode)

    installer_path = installer_dir / f"OptiScope_Setup_v{version}.exe"
    if not installer_path.is_file():
        print(f"Error: expected installer not produced: {installer_path}", file=sys.stderr)
        return 1
    manifest_path = write_latest_manifest(installer_path, version)
    print(f"Installer: {installer_path} ({installer_path.stat().st_size} bytes)")
    print(f"SHA256: {compute_sha256(installer_path)}")
    print(f"Manifest: {manifest_path}")
    return 0


def _argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--distpath", type=Path, default=None)
    parser.add_argument("--workpath", type=Path, default=None)
    parser.add_argument("--installer", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _argument_parser().parse_args(argv)
    return build_executable(
        distpath=args.distpath, workpath=args.workpath, installer=args.installer
    )


if __name__ == "__main__":
    raise SystemExit(main())
