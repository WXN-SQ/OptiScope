"""Local stdio-only DSS protocol peer; launched with the test's Python interpreter."""

import json
import sys
from pathlib import Path

STATE = {"connected": False, "ccxml_path": None, "target_cpu": None, "engine_version": "QA"}
SYMBOLS = {"g_Kp": 0.5}
PARAM_KEYS = {
    "ping": set(),
    "connect": {"ccxml_path", "target_cpu"},
    "status": set(),
    "read": {"symbol"},
    "write": {"symbol", "value", "verify_readback"},
    "disconnect": set(),
    "shutdown": set(),
}


def failure(code, message, **details):
    return None, {"code": code, "message": message, "details": details}


def dispatch(cmd, params, scenario):
    # params/data shapes include the agreed client integration conventions.
    assert set(params) == PARAM_KEYS[cmd], (cmd, params)
    match cmd:
        case "ping":
            return {"alive": True, "engine": "QA", "dss_version": "test"}, None
        case "connect":
            if scenario == "connect_failure":
                return failure("ERR_BRIDGE_CONNECT_FAILED", "Invalid fake target")
            assert isinstance(params["ccxml_path"], str)
            assert params["target_cpu"] is None or isinstance(params["target_cpu"], str)
            STATE.update(params, connected=True)
            return dict(STATE), None
        case "status":
            return {**STATE, "mode": "dss", "uptime_ms": 7 if STATE["connected"] else 0}, None
        case "read" | "write":
            assert STATE["connected"]
            symbol = params["symbol"]
            if symbol not in SYMBOLS:
                return failure("ERR_SYMBOL_NOT_FOUND", "符号不存在", symbol=symbol)
            previous = SYMBOLS[symbol]
            if cmd == "read":
                return {"symbol": symbol, "value": previous, "value_type": "float"}, None
            assert type(params["value"]) in (int, float)
            verify = params["verify_readback"]
            assert type(verify) is bool
            SYMBOLS[symbol] = params["value"]
            return {
                "symbol": symbol,
                "previous_value": previous,
                "written_value": params["value"],
                "readback_value": SYMBOLS[symbol] if verify else None,
                "verified": verify,
            }, None
        case "disconnect":
            STATE["connected"] = False
            return {"connected": False}, None
        case "shutdown":
            return {"shutdown": True}, None
    raise AssertionError(f"Unknown fake DSS command: {cmd}")


def main():
    transcript = Path(sys.argv[1])
    scenario = sys.argv[2]
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    print("QA peer diagnostic (stderr only)", file=sys.stderr, flush=True)
    for line in sys.stdin:
        assert line.endswith("\n")
        request = json.loads(line)
        assert set(request) == {"protocol_version", "id", "cmd", "params"}
        assert request["protocol_version"] == "1.0"
        cmd = request["cmd"]
        with transcript.open("a", encoding="utf-8") as log:
            log.write(json.dumps(request, ensure_ascii=False) + "\n")
        data, error = dispatch(cmd, request["params"], scenario)
        response = {
            "protocol_version": "1.0",
            "id": request["id"],
            "ok": error is None,
            "data": data,
            "error": error,
        }
        if cmd == "read":
            if scenario == "timeout":
                continue
            if scenario == "process_exit":
                return 23
            if scenario == "bad_json":
                print("{not JSON", flush=True)
                continue
            if scenario == "missing_envelope_field":
                del response["ok"]
            if scenario == "missing_data_field":
                del data["value_type"]
            if scenario == "wrong_id":
                response["id"] = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
            if scenario == "wrong_version":
                response["protocol_version"] = "2.0"
        print(json.dumps(response, ensure_ascii=False, allow_nan=False), flush=True)
        if cmd == "shutdown":
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())
