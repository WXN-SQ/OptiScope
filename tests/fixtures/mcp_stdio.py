"""Bounded wire-level harness shared by source and external onedir QA."""

import json
import os
import subprocess
from pathlib import Path
from queue import Queue
from threading import Thread
from time import perf_counter

TOOLS = {
    "inspect_data_file",
    "analyze_step_response",
    "plot_and_export",
    "ccs_connect",
    "ccs_status",
    "ccs_read_symbol",
    "ccs_write_symbol",
}
PROTOCOLS = ("2024-11-05", "2025-03-26")
ALIASES = (("--mcp", "--transport", "stdio"), ("--mcp", "--stdio"))


def capture_stdio(command, protocol, *, cwd, env, evidence):
    queue = Queue()
    frames = []
    evidence = Path(evidence)
    report = {
        "argv": list(command),
        "cwd": str(cwd),
        "protocol": protocol,
        "fastmcp_home": env["FASTMCP_HOME"],
    }
    assert not list(Path(env["FASTMCP_HOME"]).iterdir())
    with evidence.with_suffix(".stderr").open("wb") as stderr:
        started = perf_counter()
        with subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        ) as process:

            def read_stdout():
                while line := process.stdout.readline():
                    frames.append(line)
                    queue.put((perf_counter() - started, line))
                queue.put((perf_counter() - started, b""))

            thread = Thread(target=read_stdout, daemon=True)
            thread.start()

            def send(method, identifier=None, **params):
                data = {"jsonrpc": "2.0", "method": method, "params": params}
                if identifier is not None:
                    data["id"] = identifier
                process.stdin.write(json.dumps(data).encode() + b"\n")
                process.stdin.flush()

            def receive(identifier):
                elapsed, line = queue.get(timeout=15)
                if identifier == 1:
                    report["initialize_seconds"] = elapsed
                    report["initialize_under_3_5s"] = bool(line) and elapsed < 3.5
                else:
                    report["tools_list_seconds"] = elapsed
                    report["tools_list_under_3_5s"] = bool(line) and elapsed < 3.5
                assert line, f"EOF before response {identifier}"
                response = json.loads(line)
                assert (response["jsonrpc"], response["id"]) == ("2.0", identifier)
                return response["result"]

            try:
                send(
                    "initialize",
                    1,
                    protocolVersion=protocol,
                    capabilities={},
                    clientInfo={"name": "OptiScope QA", "version": "1.0"},
                )
                report["initialize"] = receive(1)
                send("notifications/initialized")
                send("tools/list", 2)
                report["tools"] = [tool["name"] for tool in receive(2)["tools"]]
                process.stdin.close()
                process.wait(timeout=10)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
                thread.join(timeout=5)
                report.update(
                    exit_code=process.returncode,
                    pid=process.pid,
                    stdout_lines=len(frames),
                    stdout_reader_alive=thread.is_alive(),
                )
                evidence.with_suffix(".stdout").write_bytes(b"".join(frames))
                evidence.with_suffix(".json").write_text(
                    json.dumps(report, indent=2), encoding="utf-8"
                )
    assert report["exit_code"] == 0
    assert not report["stdout_reader_alive"]
    assert len(frames) == 2, frames
    assert report["initialize"]["protocolVersion"] == protocol
    assert report["initialize"]["serverInfo"]["version"] == "0.2.0"
    assert set(report["tools"]) == TOOLS and len(report["tools"]) == 7
    assert b"Errno 2" not in evidence.with_suffix(".stderr").read_bytes()
    return report
