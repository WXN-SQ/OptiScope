"""Exercise the frozen updater API offline; never execute downloaded payloads."""

from dataclasses import asdict, replace
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from json import dumps
from pathlib import Path
from threading import Thread
from types import SimpleNamespace

import pytest

from core import updater
from core.config import load_app_config
from core.errors import OptiScopeError

PAYLOAD = bytes(range(256)) * 5000
FILENAME = "OptiScope_Setup_v0.2.1.exe"
DIGEST = sha256(PAYLOAD).hexdigest()


@pytest.fixture
def update_http(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    manifest = {
        "schema_version": "1.0",
        "version": "0.2.1",
        "published_at": "2026-12-27T00:00:00Z",
        "release_notes": "Loopback QA update",
        "min_supported_version": "0.1.0",
        "installer": {"filename": FILENAME, "sha256": DIGEST, "size_bytes": len(PAYLOAD)},
    }

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            bodies = {
                "/latest.json": lambda: dumps(manifest).encode(),
                "/bad": lambda: b"{",
                "/installer": lambda: PAYLOAD,
            }
            if self.path not in bodies:
                self.send_error(503)
                return
            payload = bodies[self.path]()
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            try:
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                pass  # Intentional cancellation may close the client first.

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        base = f"http://127.0.0.1:{server.server_port}"
        manifest["installer"]["url"] = base + "/installer"
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield (
                updater.UpdaterConfig(manifest_url=base + "/latest.json", timeout_ms=1500),
                manifest,
            )
        finally:
            server.shutdown()
            thread.join(timeout=3)
            assert not thread.is_alive()


def test_defaults_match_application_config():
    expected = {
        "enabled": True,
        "check_on_startup": True,
        "timeout_ms": 8000,
        "allow_insecure_http_localhost": True,
        "manifest_url": "https://github.com/WXN-SQ/OptiScope/releases/latest/download/latest.json",
    }
    assert asdict(updater.parse_updater_config({})) == expected
    assert asdict(updater.parse_updater_config(load_app_config())) == expected
    assert updater.parse_updater_config({"updater": {"manifest_url": "  "}}).manifest_url == ""


def test_semver_is_numeric():
    assert updater.parse_semver("v0.2.0") == (0, 2, 0)
    assert updater.is_newer_version("0.10.0", "0.2.9")
    assert not updater.is_newer_version("v0.2.0", "0.2.0")
    assert not updater.is_newer_version("0.1.9", "0.2.0")
    for invalid in ("0.2", "01.0.0", "0.2.0junk"):
        with pytest.raises(ValueError):
            updater.parse_semver(invalid)


@pytest.mark.parametrize(
    "url",
    ["https://example.com/x", "http://127.0.0.1:80/x", "http://localhost/x", "http://[::1]/x"],
)
def test_validate_allowed_url(url):
    assert updater.validate_update_url(url) == url


@pytest.mark.parametrize(
    ("url", "local"),
    [
        ("http://example.com/x", True),
        ("file:///test.exe", True),
        ("ftp://localhost/x", True),
        ("http://127.0.0.1/x", False),
        ("https://user@example.com/x", True),
    ],
)
def test_validate_rejected_url(url, local):
    with pytest.raises(OptiScopeError) as exc:
        updater.validate_update_url(url, allow_insecure_http_localhost=local)
    assert exc.value.code == "ERR_UPDATE_INVALID_URL"


def test_update_status_and_manifest(update_http):
    config, raw = update_http
    result = updater.check_for_update(config)
    assert result == updater.UpdateCheckResult(
        "update_available",
        updater.UpdateManifest(
            "1.0",
            "0.2.1",
            raw["published_at"],
            raw["release_notes"],
            FILENAME,
            raw["installer"]["url"],
            DIGEST,
            len(PAYLOAD),
            "0.1.0",
        ),
    )
    assert updater.check_for_update(config, "0.2.1").status == "up_to_date"
    assert updater.check_for_update(replace(config, enabled=False)).status == "disabled"
    assert updater.check_for_update(replace(config, manifest_url="")).status == "unconfigured"
    bad = replace(config, manifest_url=config.manifest_url.rsplit("/", 1)[0] + "/bad")
    invalid = updater.check_for_update(bad)
    assert (invalid.status, invalid.error_code) == ("error", "ERR_UPDATE_MANIFEST_INVALID")
    raw["schema_version"] = "2.0"
    assert updater.check_for_update(config).error_code == "ERR_UPDATE_MANIFEST_INVALID"


def test_disconnected_loopback_is_structured(monkeypatch):
    from socket import AF_INET, SOCK_STREAM, socket

    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    # Reserve the port without listening; no external traffic or race to reuse a port.
    with socket(AF_INET, SOCK_STREAM) as closed:
        closed.bind(("127.0.0.1", 0))
        config = updater.UpdaterConfig(
            manifest_url=f"http://127.0.0.1:{closed.getsockname()[1]}/latest.json",
            timeout_ms=500,
        )
        result = updater.check_for_update(config)
    assert (result.status, result.error_code) == ("error", "ERR_UPDATE_CHECK_FAILED")


def test_download_streams_and_verifies(update_http, tmp_path):
    config, _ = update_http
    manifest = updater.check_for_update(config).manifest
    progress = []
    result = updater.download_and_verify_installer(
        manifest,
        tmp_path,
        progress_callback=lambda count, total: progress.append((count, total)),
    )
    assert result == updater.DownloadVerifyResult(tmp_path / FILENAME, len(PAYLOAD), DIGEST)
    assert result.path.read_bytes() == PAYLOAD
    assert len(progress) > 1 and progress[-1] == (len(PAYLOAD), len(PAYLOAD))
    assert sorted(set(progress)) == progress
    assert not list(tmp_path.glob("*.part"))


@pytest.mark.parametrize("cancel", [False, True], ids=["hash-mismatch", "cancel-mid-transfer"])
def test_failed_download_removes_partial(update_http, tmp_path, cancel):
    config, _ = update_http
    manifest = updater.check_for_update(config).manifest
    if not cancel:
        manifest = replace(manifest, installer_sha256="0" * 64)
    progress = []

    def on_progress(count, _):
        assert (tmp_path / (FILENAME + ".part")).is_file()
        progress.append(count)

    with pytest.raises(OptiScopeError) as exc:
        updater.download_and_verify_installer(
            manifest,
            tmp_path,
            progress_callback=on_progress,
            cancel_check=(lambda: bool(progress)) if cancel else None,
        )
    assert exc.value.code == ("ERR_UPDATE_CANCELLED" if cancel else "ERR_UPDATE_HASH_MISMATCH")
    assert progress and not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "name", ["", ".", "..", "folder/file.exe", r"folder\file.exe", "C:file.exe"]
)
def test_rejects_invalid_basename_before_io(name, tmp_path, monkeypatch):
    def no_io(*_args, **_kwargs):
        pytest.fail("invalid input reached filesystem or network")

    manifest = updater.UpdateManifest("1.0", "0.2.1", "", "", name, "", DIGEST, len(PAYLOAD))
    with monkeypatch.context() as patch:
        patch.setattr(Path, "mkdir", no_io)
        patch.setattr(updater, "_open_url", no_io)
        with pytest.raises(OptiScopeError) as exc:
            updater.download_and_verify_installer(manifest, tmp_path)
    assert exc.value.code == "ERR_UPDATE_MANIFEST_INVALID"


@pytest.mark.parametrize("bad_hash", [False, True])
def test_update_dialog_downloads_loopback_and_gates_install(
    update_http, tmp_path, monkeypatch, bad_hash
):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtCore, QtWidgets
    from PySide6.QtWidgets import QApplication

    from tests.integration.test_ui_e2e import wait_ui
    from ui.widgets.update_dialog import UpdateDialog

    app = QApplication.instance() or QApplication([])
    config, raw = update_http
    if bad_hash:
        raw["installer"]["sha256"] = "0" * 64
    dialog = UpdateDialog(config, download_dir=tmp_path)
    dialog.show()
    qt = app, QtCore, QtWidgets
    try:
        wait_ui(qt, lambda: dialog.download_btn.isVisible(), "loopback update check")
        assert dialog.current_ver_lbl.text() == "v0.2.0"
        assert dialog.remote_ver_lbl.text() == "v0.2.1"
        assert dialog.notes_edit.toPlainText() == raw["release_notes"]
        assert not dialog.install_btn.isVisible()
        dialog.download_btn.click()
        wait_ui(qt, lambda: not dialog.is_downloading, "loopback download and verification")
        if bad_hash:
            assert "ERR_UPDATE_HASH_MISMATCH" in dialog.error_banner.text()
            assert not dialog.install_btn.isVisible() and not list(tmp_path.iterdir())
        else:
            assert dialog.install_btn.isVisible() and dialog.install_btn.isEnabled()
            assert (tmp_path / FILENAME).read_bytes() == PAYLOAD
        assert not list(tmp_path.glob("*.part"))
    finally:
        assert dialog._thread_pool.waitForDone(5000)
        dialog.close()
        app.processEvents()


def test_silent_install_command_and_launch_stub(tmp_path, monkeypatch):
    installer = tmp_path / FILENAME
    target = tmp_path / "Install with spaces"
    expected = [str(installer), "/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"]
    assert updater.build_silent_install_command(installer) == expected
    expected.append(f"/DIR={target}")
    assert updater.build_silent_install_command(installer, install_dir=target) == expected
    calls = []

    def spawn(command, **kwargs):
        calls.append(command)
        assert kwargs["close_fds"]
        return SimpleNamespace(pid=42)

    monkeypatch.setattr(updater.subprocess, "Popen", spawn)
    assert updater.launch_installer_and_prepare_exit(installer, install_dir=target) == 42
    assert calls == [expected]
