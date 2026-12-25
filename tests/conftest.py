from pathlib import Path

import pytest

from tests.fixtures.step_waveforms import generate


@pytest.fixture
def captures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Run from a temporary cwd and exercise relative paths, as real callers can."""
    monkeypatch.chdir(tmp_path)
    return generate(Path("."))


@pytest.fixture
def assert_error():
    """Assert the structured error contract without freezing prose or optional details."""
    def check(exception, expected_code):
        payload = exception.to_dict()
        assert payload == {
            "code": exception.code,
            "message": exception.message,
            "details": exception.details,
            "recoverable": exception.recoverable,
        }
        assert payload["code"] == expected_code
        assert isinstance(payload["message"], str) and payload["message"].strip()
        assert isinstance(payload["details"], dict)
        assert type(payload["recoverable"]) is bool
        return payload

    return check
