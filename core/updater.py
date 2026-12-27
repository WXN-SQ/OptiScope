"""Dependency-free remote update checks and verified installer downloads."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .errors import ErrorCode, OptiScopeError

ERR_UPDATE_INVALID_URL = getattr(
    ErrorCode, "ERR_UPDATE_INVALID_URL", "ERR_UPDATE_INVALID_URL"
)
ERR_UPDATE_CHECK_FAILED = getattr(
    ErrorCode, "ERR_UPDATE_CHECK_FAILED", "ERR_UPDATE_CHECK_FAILED"
)
ERR_UPDATE_MANIFEST_INVALID = getattr(
    ErrorCode, "ERR_UPDATE_MANIFEST_INVALID", "ERR_UPDATE_MANIFEST_INVALID"
)
ERR_UPDATE_DOWNLOAD_FAILED = getattr(
    ErrorCode, "ERR_UPDATE_DOWNLOAD_FAILED", "ERR_UPDATE_DOWNLOAD_FAILED"
)
ERR_UPDATE_HASH_MISMATCH = getattr(
    ErrorCode, "ERR_UPDATE_HASH_MISMATCH", "ERR_UPDATE_HASH_MISMATCH"
)
ERR_UPDATE_CANCELLED = getattr(
    ErrorCode, "ERR_UPDATE_CANCELLED", "ERR_UPDATE_CANCELLED"
)
ERR_UPDATE_LAUNCH_FAILED = getattr(
    ErrorCode, "ERR_UPDATE_LAUNCH_FAILED", "ERR_UPDATE_LAUNCH_FAILED"
)

try:
    from .version import APP_VERSION
except ImportError:  # Compatible with the v0.1 tree during staged integration.
    APP_VERSION = "0.2.0"


UpdateStatus = Literal[
    "update_available", "up_to_date", "disabled", "unconfigured", "error"
]
DEFAULT_MANIFEST_URL = (
    "https://github.com/WXN-SQ/OptiScope/releases/latest/download/latest.json"
)
_SEMVER_RE = re.compile(r"^(?:v)?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_LOCAL_HTTP_HOSTS = {"127.0.0.1", "localhost", "::1"}
_CHUNK_SIZE = 1024 * 1024


@dataclass(frozen=True, slots=True)
class UpdaterConfig:
    enabled: bool = True
    check_on_startup: bool = True
    manifest_url: str = DEFAULT_MANIFEST_URL
    timeout_ms: int = 8000
    allow_insecure_http_localhost: bool = True


@dataclass(frozen=True, slots=True)
class UpdateManifest:
    schema_version: str
    version: str
    published_at: str
    release_notes: str
    installer_filename: str
    installer_url: str
    installer_sha256: str
    installer_size_bytes: int
    min_supported_version: str | None = None

    @property
    def filename(self) -> str:
        return self.installer_filename

    @property
    def url(self) -> str:
        return self.installer_url

    @property
    def sha256(self) -> str:
        return self.installer_sha256

    @property
    def size_bytes(self) -> int:
        return self.installer_size_bytes


@dataclass(frozen=True, slots=True)
class UpdateCheckResult:
    status: UpdateStatus
    manifest: UpdateManifest | None = None
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True, slots=True)
class DownloadVerifyResult:
    installer_path: Path
    size_bytes: int
    sha256: str

    @property
    def path(self) -> Path:
        return self.installer_path


def parse_updater_config(app_config: Mapping[str, Any]) -> UpdaterConfig:
    """Parse the optional ``updater`` mapping using safe defaults."""

    raw = app_config.get("updater", {})
    if raw is None:
        raw = {}
    if not isinstance(raw, Mapping):
        raise TypeError("app_config.updater must be a mapping")

    timeout_ms = raw.get("timeout_ms", 8000)
    if isinstance(timeout_ms, bool) or not isinstance(timeout_ms, int) or timeout_ms <= 0:
        raise ValueError("updater.timeout_ms must be a positive integer")

    def _boolean(name: str, default: bool) -> bool:
        value = raw.get(name, default)
        if not isinstance(value, bool):
            raise TypeError(f"updater.{name} must be a boolean")
        return value

    manifest_url = raw.get("manifest_url", DEFAULT_MANIFEST_URL)
    if manifest_url is None:
        manifest_url = ""
    if not isinstance(manifest_url, str):
        raise TypeError("updater.manifest_url must be a string")
    return UpdaterConfig(
        enabled=_boolean("enabled", True),
        check_on_startup=_boolean("check_on_startup", True),
        manifest_url=manifest_url.strip(),
        timeout_ms=timeout_ms,
        allow_insecure_http_localhost=_boolean("allow_insecure_http_localhost", True),
    )


def parse_semver(version_str: str) -> tuple[int, int, int]:
    """Parse a strict three-component semantic version (an optional ``v`` is allowed)."""

    if not isinstance(version_str, str) or not (match := _SEMVER_RE.fullmatch(version_str)):
        raise ValueError(f"Invalid semantic version: {version_str!r}")
    return tuple(int(part) for part in match.groups())  # type: ignore[return-value]


def is_newer_version(candidate: str, current: str) -> bool:
    return parse_semver(candidate) > parse_semver(current)


def validate_update_url(
    url: str, *, allow_insecure_http_localhost: bool = True
) -> str:
    """Return a validated update URL, rejecting credentials and unsafe schemes."""

    try:
        parsed = urlsplit(url)
        port = parsed.port
    except (AttributeError, TypeError, ValueError) as exc:
        raise OptiScopeError(ERR_UPDATE_INVALID_URL, "Invalid update URL") from exc
    host = parsed.hostname
    safe_https = parsed.scheme == "https" and bool(host)
    safe_local_http = (
        allow_insecure_http_localhost
        and parsed.scheme == "http"
        and host in _LOCAL_HTTP_HOSTS
    )
    if (
        not isinstance(url, str)
        or not (safe_https or safe_local_http)
        or parsed.username is not None
        or parsed.password is not None
        or port is None and not parsed.netloc
    ):
        raise OptiScopeError(
            ERR_UPDATE_INVALID_URL,
            "Update URL must use HTTPS (HTTP is allowed only for localhost)",
            {"url": str(url)},
            recoverable=True,
        )
    return url


class _SafeRedirectHandler(HTTPRedirectHandler):
    def __init__(self, allow_insecure_http_localhost: bool) -> None:
        super().__init__()
        self._allow_local = allow_insecure_http_localhost

    def redirect_request(
        self,
        req: Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> Request | None:
        validate_update_url(newurl, allow_insecure_http_localhost=self._allow_local)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open_url(url: str, timeout_ms: int, allow_local: bool) -> Any:
    validate_update_url(url, allow_insecure_http_localhost=allow_local)
    request = Request(url, headers={"User-Agent": f"OptiScope/{APP_VERSION}"})
    return build_opener(_SafeRedirectHandler(allow_local)).open(
        request, timeout=timeout_ms / 1000.0
    )


def _manifest_from_json(payload: Any, allow_local: bool) -> UpdateManifest:
    try:
        if not isinstance(payload, Mapping) or payload.get("schema_version") != "1.0":
            raise ValueError("unsupported schema_version")
        installer = payload["installer"]
        if not isinstance(installer, Mapping):
            raise TypeError("installer must be an object")
        version = payload["version"]
        parse_semver(version)
        minimum = payload.get("min_supported_version")
        if minimum is not None:
            parse_semver(minimum)
        filename = installer["filename"]
        url = installer["url"]
        sha256 = installer["sha256"]
        size_bytes = installer["size_bytes"]
        if (
            not isinstance(filename, str)
            or not filename
            or Path(filename).name != filename
            or not filename.lower().endswith(".exe")
            or not isinstance(sha256, str)
            or not _SHA256_RE.fullmatch(sha256)
            or isinstance(size_bytes, bool)
            or not isinstance(size_bytes, int)
            or size_bytes <= 0
        ):
            raise ValueError("invalid installer metadata")
        validate_update_url(url, allow_insecure_http_localhost=allow_local)
        published_at = payload["published_at"]
        release_notes = payload["release_notes"]
        if not isinstance(published_at, str) or not isinstance(release_notes, str):
            raise TypeError("invalid manifest strings")
        return UpdateManifest(
            schema_version="1.0",
            version=version,
            published_at=published_at,
            release_notes=release_notes,
            installer_filename=filename,
            installer_url=url,
            installer_sha256=sha256.lower(),
            installer_size_bytes=size_bytes,
            min_supported_version=minimum,
        )
    except OptiScopeError:
        raise
    except (KeyError, TypeError, ValueError) as exc:
        raise OptiScopeError(
            ERR_UPDATE_MANIFEST_INVALID,
            "Update manifest is invalid",
            {"reason": str(exc)},
            recoverable=True,
        ) from exc


def check_for_update(
    config: UpdaterConfig, current_version: str = APP_VERSION
) -> UpdateCheckResult:
    """Fetch and validate a manifest, always converting failures to a result."""

    if not config.enabled:
        return UpdateCheckResult("disabled")
    if not config.manifest_url:
        return UpdateCheckResult("unconfigured")
    try:
        parse_semver(current_version)
        with _open_url(
            config.manifest_url,
            config.timeout_ms,
            config.allow_insecure_http_localhost,
        ) as response:
            raw = response.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise OptiScopeError(
                ERR_UPDATE_MANIFEST_INVALID,
                "Update manifest exceeds the 1 MiB limit",
                recoverable=True,
            )
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise OptiScopeError(
                ERR_UPDATE_MANIFEST_INVALID,
                "Update manifest is not valid UTF-8 JSON",
                recoverable=True,
            ) from exc
        manifest = _manifest_from_json(payload, config.allow_insecure_http_localhost)
        status: UpdateStatus = (
            "update_available"
            if is_newer_version(manifest.version, current_version)
            else "up_to_date"
        )
        return UpdateCheckResult(status, manifest=manifest)
    except OptiScopeError as exc:
        return UpdateCheckResult(
            "error", error_code=exc.code, error_message=exc.message
        )
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
        return UpdateCheckResult(
            "error",
            error_code=ERR_UPDATE_CHECK_FAILED,
            error_message=f"Update check failed: {exc}",
        )
    except Exception as exc:  # noqa: BLE001 - update checks must never break startup.
        return UpdateCheckResult(
            "error",
            error_code=ERR_UPDATE_CHECK_FAILED,
            error_message=f"Update check failed: {exc}",
        )


def download_and_verify_installer(
    manifest: UpdateManifest,
    dest_dir: str | Path,
    *,
    timeout_ms: int = 30000,
    allow_insecure_http_localhost: bool = True,
    progress_callback: Callable[[int, int | None], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> DownloadVerifyResult:
    """Download to ``.part``, verify size/SHA-256, then atomically publish it."""

    if timeout_ms <= 0:
        raise ValueError("timeout_ms must be positive")
    filename = manifest.filename
    windows_name = PureWindowsPath(filename) if isinstance(filename, str) else None
    if (
        not isinstance(filename, str)
        or filename in {"", ".", ".."}
        or "/" in filename
        or "\\" in filename
        or ":" in filename
        or Path(filename).name != filename
        or windows_name is None
        or windows_name.drive
        or windows_name.name != filename
    ):
        raise OptiScopeError(
            ERR_UPDATE_MANIFEST_INVALID,
            "Installer filename is invalid",
            {"filename": str(filename)},
            recoverable=True,
        )
    destination = Path(dest_dir)
    final_path = destination / filename
    part_path = final_path.with_name(f"{final_path.name}.part")
    destination.mkdir(parents=True, exist_ok=True)
    part_path.unlink(missing_ok=True)
    downloaded = 0
    digest = hashlib.sha256()
    try:
        if cancel_check is not None and cancel_check():
            raise OptiScopeError(
                ERR_UPDATE_CANCELLED, "Installer download was cancelled", recoverable=True
            )
        with _open_url(
            manifest.installer_url, timeout_ms, allow_insecure_http_localhost
        ) as response, part_path.open("xb") as output:
            while chunk := response.read(_CHUNK_SIZE):
                if cancel_check is not None and cancel_check():
                    raise OptiScopeError(
                        ERR_UPDATE_CANCELLED,
                        "Installer download was cancelled",
                        recoverable=True,
                    )
                output.write(chunk)
                digest.update(chunk)
                downloaded += len(chunk)
                if downloaded > manifest.installer_size_bytes:
                    raise OptiScopeError(
                        ERR_UPDATE_DOWNLOAD_FAILED,
                        "Installer is larger than the manifest size",
                        recoverable=True,
                    )
                if progress_callback is not None:
                    progress_callback(downloaded, manifest.installer_size_bytes)
            output.flush()
            os.fsync(output.fileno())
        if cancel_check is not None and cancel_check():
            raise OptiScopeError(
                ERR_UPDATE_CANCELLED, "Installer download was cancelled", recoverable=True
            )
        if downloaded != manifest.installer_size_bytes:
            raise OptiScopeError(
                ERR_UPDATE_DOWNLOAD_FAILED,
                "Installer size does not match the manifest",
                {"expected": manifest.installer_size_bytes, "actual": downloaded},
                recoverable=True,
            )
        actual_sha256 = digest.hexdigest()
        if actual_sha256 != manifest.installer_sha256.lower():
            raise OptiScopeError(
                ERR_UPDATE_HASH_MISMATCH,
                "Installer SHA-256 does not match the manifest",
                {"expected": manifest.installer_sha256, "actual": actual_sha256},
                recoverable=True,
            )
        os.replace(part_path, final_path)
        return DownloadVerifyResult(final_path, downloaded, actual_sha256)
    except OptiScopeError:
        part_path.unlink(missing_ok=True)
        raise
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        part_path.unlink(missing_ok=True)
        raise OptiScopeError(
            ERR_UPDATE_DOWNLOAD_FAILED,
            "Installer download failed",
            {"reason": str(exc)},
            recoverable=True,
        ) from exc
    except Exception as exc:
        part_path.unlink(missing_ok=True)
        raise OptiScopeError(
            ERR_UPDATE_DOWNLOAD_FAILED,
            "Installer download failed",
            {"reason": str(exc)},
            recoverable=True,
        ) from exc


def build_silent_install_command(
    installer_path: str | Path, *, install_dir: str | Path | None = None
) -> list[str]:
    command = [
        str(installer_path),
        "/SILENT",
        "/CLOSEAPPLICATIONS",
        "/RESTARTAPPLICATIONS",
    ]
    if install_dir is not None:
        command.append(f"/DIR={install_dir}")
    return command


def launch_installer_and_prepare_exit(
    installer_path: str | Path, *, install_dir: str | Path | None = None
) -> int:
    """Launch the verified installer independently and return its process ID."""

    command = build_silent_install_command(installer_path, install_dir=install_dir)
    creationflags = 0
    if os.name == "nt":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=creationflags,
        )
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise OptiScopeError(
            ERR_UPDATE_LAUNCH_FAILED,
            "Failed to launch the installer",
            {"reason": str(exc)},
            recoverable=True,
        ) from exc
    return process.pid
