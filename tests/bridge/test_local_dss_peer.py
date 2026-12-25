"""Smoke-test the fixture separately so it can run before DSSClientBridge lands."""

import json
import subprocess
import sys
from pathlib import Path
from uuid import uuid4


def test_local_peer_utf8_json_lines(tmp_path):
    script = Path(__file__).resolve().parents[1] / "fixtures" / "fake_dss_jsonl.py"
    frames = [
        {"protocol_version": "1.0", "id": str(uuid4()), "cmd": cmd, "params": params}
        for cmd, params in (
            ("ping", {}),
            ("connect", {"target_cpu": "模拟_CPU", "ccxml_path": "fake.ccxml"}),
            ("status", {}),
            ("write", {"symbol": "g_Kp", "value": 0.75, "verify_readback": True}),
            ("read", {"symbol": "g_Kp"}),
            ("read", {"symbol": "未知"}),
            ("disconnect", {}),
            ("shutdown", {}),
        )
    ]
    result = subprocess.run(
        [sys.executable, "-B", "-u", str(script), "requests.jsonl", "happy"],
        cwd=tmp_path,
        input="".join(json.dumps(frame, ensure_ascii=False) + "\n" for frame in frames),
        encoding="utf-8",
        capture_output=True,
        timeout=10,
        check=True,
    )
    responses = [json.loads(line) for line in result.stdout.splitlines()]
    assert [frame["id"] for frame in responses] == [frame["id"] for frame in frames]
    assert all(frame["protocol_version"] == "1.0" for frame in responses)
    assert responses[0]["data"]["alive"] is True
    assert responses[1]["data"]["target_cpu"] == "模拟_CPU"
    assert responses[2]["data"]["mode"] == "dss"
    assert responses[3]["data"]["readback_value"] == 0.75
    assert responses[4]["data"]["value"] == 0.75
    assert responses[5]["error"] == {
        "code": "ERR_SYMBOL_NOT_FOUND", "message": "符号不存在", "details": {"symbol": "未知"},
    }
    assert responses[6]["data"] == {"connected": False}
    assert responses[7]["data"] == {"shutdown": True}
    assert "stderr only" in result.stderr
    recorded = (tmp_path / "requests.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line) for line in recorded] == frames
