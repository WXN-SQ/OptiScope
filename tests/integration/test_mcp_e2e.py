"""Exercise frozen tools both directly and through FastMCP's in-memory transport."""

import asyncio
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from importlib.util import find_spec
from pathlib import Path
from threading import Barrier, Event
from xml.etree import ElementTree

import pytest
from PIL import Image

from agent.mcp_server import OptiScopeMCPService, create_mcp_server, run_mcp_server
from tests.fixtures.mcp_stdio import ALIASES, PROTOCOLS, capture_stdio
from tests.fixtures.step_waveforms import INITIAL, REF, generate

TOOLS = {
    "inspect_data_file",
    "analyze_step_response",
    "plot_and_export",
    "ccs_connect",
    "ccs_status",
    "ccs_read_symbol",
    "ccs_write_symbol",
}


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize("args", ALIASES, ids=["transport", "alias"])
def test_source_stdio_wire_contract(protocol, args, tmp_path):
    source = Path(__file__).resolve().parents[2] / "main.py"
    home = tmp_path / "fastmcp"
    home.mkdir()
    env = dict(
        os.environ,
        FASTMCP_HOME=str(home),
        FASTMCP_CHECK_FOR_UPDATES="off",
        FASTMCP_SHOW_SERVER_BANNER="false",
    )
    capture_stdio(
        [sys.executable, "-B", str(source), *args],
        protocol,
        cwd=tmp_path,
        env=env,
        evidence=tmp_path / "wire",
    )


@pytest.mark.parametrize("args", [("--mcp", "--stdio", "--transport", "sse"), ("--stdio",)])
def test_stdio_cli_rejects_conflicting_or_desktop_use(args, tmp_path):
    source = Path(__file__).resolve().parents[2] / "main.py"
    result = subprocess.run(
        [sys.executable, "-B", str(source), *args],
        cwd=tmp_path,
        capture_output=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 2 and not result.stdout
    assert b"--stdio" in result.stderr


def envelope(response, code=None):
    assert set(response) == {"ok", "data", "error", "warnings"}
    assert json.loads(json.dumps(response, allow_nan=False)) == response
    assert isinstance(response["warnings"], list)
    assert all(isinstance(warning, str) for warning in response["warnings"])
    assert response["ok"] is (code is None), response
    if code is None:
        assert response["error"] is None
        assert isinstance(response["data"], dict)
        return response["data"]
    assert response["data"] is None
    error = response["error"]
    assert set(error) == {"code", "message", "details"}
    assert error["code"] == code, error
    assert error["message"].strip()
    assert isinstance(error["details"], dict)
    return error


def read_svg(path):
    parser = ElementTree.XMLParser(target=ElementTree.TreeBuilder(insert_comments=True))
    root = ElementTree.parse(path, parser=parser).getroot()
    assert root.tag == "{http://www.w3.org/2000/svg}svg"
    assert root.findall(".//{http://www.w3.org/2000/svg}path")
    # Matplotlib represents text as glyph paths with comments by default; other
    # supported SVG font settings emit <text> elements instead.
    labels = {node.text.strip() for node in root.iter(ElementTree.Comment) if node.text}
    labels.update(
        "".join(node.itertext()).strip() for node in root.iter("{http://www.w3.org/2000/svg}text")
    )
    return labels


async def exercise_data_tools(call, root):
    captures = generate(root)
    result = await call("inspect_data_file", file_path=str(captures["standard"]))
    data = envelope(result)
    assert data["header_declared_samples"] == data["sample_count_total"] == 2000
    assert data["sample_count_per_channel"] == len(data["x_axis"]) == 1000
    assert data["ref"] == [REF] * 1000
    assert data["fdk"][0] == INITIAL
    assert data["fdk"][-1] == REF
    result = await call("inspect_data_file", file_path=str(captures["header_mismatch"]))
    assert envelope(result)["header_declared_samples"] == 10
    assert result["warnings"]
    envelope(
        await call("inspect_data_file", file_path=str(root / "missing.dat")), "ERR_FILE_NOT_FOUND"
    )

    paths = [str(captures[key]) for key in ("standard", "same_ref", "other_ref")]
    analyzed = envelope(await call("analyze_step_response", file_paths=paths))
    assert [Path(series["file_path"]) for series in analyzed["series"]] == list(map(Path, paths))
    ids = [series["series_id"] for series in analyzed["series"]]
    assert len(set(ids)) == 3
    groups = analyzed["merged_refs"]
    assert [group["member_series_ids"] for group in groups] == [ids[:2], ids[2:]]
    refs = [group["ref_group_id"] for group in groups]
    first, noisy, _ = analyzed["metrics"]
    assert first["initial_value"] == INITIAL
    assert first["steady_state_value"] == REF
    assert first["steady_state_error"] == pytest.approx(0.0)
    assert noisy["steady_state_error"] == pytest.approx(43.0)
    assert noisy["peak_value"] == REF + 300
    zero = await call("analyze_step_response", file_paths=[str(captures["zero"])])
    assert envelope(zero)["metrics"][0]["overshoot_percent"] is None
    assert zero["warnings"]

    options = {"file_paths": paths, "dpi": 80, "x_label": "Cycle", "y_label": "Amplitude"}
    png = root / "mcp.png"
    result = envelope(await call("plot_and_export", output_path=str(png), **options))
    assert Path(result["output_path"]) == png
    assert result["format"] == "png"
    assert result["visible_series_ids"] == ids
    assert result["visible_ref_group_ids"] == refs
    with Image.open(png) as image:
        assert image.format == "PNG"
        assert image.size == (result["width_px"], result["height_px"]) == (800, 480)
        image.load()

    names = ["Loop A", "Loop B", "Loop C"]
    defaults = [series["default_name"] for series in analyzed["series"]]
    options.update(format="svg", display_names=dict(zip([ids[0], paths[1], defaults[2]], names)))
    svg = root / "renamed.svg"
    result = envelope(await call("plot_and_export", output_path=str(svg), **options))
    assert result["format"] == "svg" and Path(result["output_path"]) == svg
    assert result["visible_series_ids"] == ids
    labels = read_svg(svg)
    assert set(names) <= labels
    assert set(defaults).isdisjoint(labels)

    # Each FDK selector hides a different series; one reference must remain.
    hidden = [ids[0], paths[1], defaults[2], refs[0]]
    svg = root / "filtered.svg"
    result = envelope(
        await call("plot_and_export", output_path=str(svg), hidden_series=hidden, **options)
    )
    assert result["visible_series_ids"] == []
    assert result["visible_ref_group_ids"] == refs[1:]
    labels = read_svg(svg)
    assert groups[1]["label"] in labels
    assert {groups[0]["label"], *names}.isdisjoint(labels)

    none = root / "no-visible.svg"
    envelope(
        await call(
            "plot_and_export", output_path=str(none), hidden_series=[*hidden, refs[1]], **options
        ),
        "ERR_NO_VISIBLE_CURVES",
    )
    assert not none.exists()


async def exercise_bridge_tools(call):
    assert envelope(await call("ccs_status"))["connected"] is False
    envelope(await call("ccs_read_symbol", symbol="g_Kp"), "ERR_BRIDGE_NOT_CONNECTED")
    connected = envelope(await call("ccs_connect", target_cpu="IntegrationMockCPU"))
    assert connected["connected"] is True
    assert connected["mode"] == "mock"
    assert connected["target_cpu"] == "IntegrationMockCPU"
    status = envelope(await call("ccs_status"))
    assert status["connected"] is True and status["enabled"] is True
    assert status["target_cpu"] == connected["target_cpu"]
    assert {item["symbol"] for item in status["writable_symbols"]} >= {"g_Kp", "counter"}

    async def read(symbol):
        data = envelope(await call("ccs_read_symbol", symbol=symbol))
        assert data["symbol"] == symbol and data["timestamp_iso"]
        return data["value"], data["value_type"]

    previous = await read("g_Kp")
    assert previous[1] == "float" and type(previous[0]) is float
    for confirmation in ({}, {"confirm_write": False}):
        envelope(
            await call("ccs_write_symbol", symbol="g_Kp", value=12.75, **confirmation),
            "ERR_WRITE_CONFIRMATION_REQUIRED",
        )
        assert await read("g_Kp") == previous

    data = envelope(await call("ccs_write_symbol", symbol="g_Kp", value=12.75, confirm_write=True))
    assert data["symbol"] == "g_Kp"
    assert data["previous_value"] == previous[0]
    assert data["written_value"] == data["readback_value"] == 12.75
    assert data["verified"] is True and data["timestamp_iso"]
    assert await read("g_Kp") == (12.75, "float")
    for symbol, value, code in [
        ("g_Kp", 101.0, "ERR_VALUE_OUT_OF_RANGE"),
        ("read_only", 1.0, "ERR_SYMBOL_READ_ONLY"),
        ("counter", 1.5, "ERR_TYPE_MISMATCH"),
    ]:
        original = await read(symbol)
        envelope(
            await call("ccs_write_symbol", symbol=symbol, value=value, confirm_write=True), code
        )
        assert await read(symbol) == original


@pytest.mark.parametrize("backend", ["service", "fastmcp"])
@pytest.mark.parametrize("domain", ["data", "bridge"])
def test_tools_end_to_end(backend, domain, app_config, mock_bridge, tmp_path):
    async def exercise(call):
        if domain == "data":
            await exercise_data_tools(call, tmp_path)
        else:
            await exercise_bridge_tools(call)

    async def run():
        if backend == "service":
            with OptiScopeMCPService(config=app_config, bridge=mock_bridge) as service:

                async def call(name, **kwargs):
                    return getattr(service, name)(**kwargs)

                await exercise(call)
            return

        async with local_client(app_config, mock_bridge) as client:
            tools = await client.list_tools()
            assert sorted(tool.name for tool in tools) == sorted(TOOLS)

            async def call(name, **kwargs):
                return await call_tool(client, name, **kwargs)

            await exercise(call)

    asyncio.run(asyncio.wait_for(run(), timeout=45))


@asynccontextmanager
async def local_client(app_config, mock_bridge):
    if find_spec("fastmcp") is None:
        pytest.skip("FastMCP is not installed; in-memory transport only")
    from fastmcp import Client

    server = create_mcp_server(config=app_config, bridge=mock_bridge)
    try:
        async with Client(server) as client:
            yield client
    finally:
        server.service.close()


async def call_tool(client, name, **kwargs):
    result = await client.call_tool(name, kwargs)
    assert not result.is_error, result
    return result.structured_content


def test_transport_rejects_boolean_write_value(app_config, mock_bridge):
    async def run():
        async with local_client(app_config, mock_bridge) as client:
            envelope(await call_tool(client, "ccs_connect"))
            original = envelope(await call_tool(client, "ccs_read_symbol", symbol="g_Kp"))
            response = await call_tool(
                client,
                "ccs_write_symbol",
                symbol="g_Kp",
                value=True,
                confirm_write=True,
            )
            current = envelope(await call_tool(client, "ccs_read_symbol", symbol="g_Kp"))
            assert (response["ok"], current["value"]) == (False, original["value"]), response
            envelope(response, "ERR_TYPE_MISMATCH")

    asyncio.run(asyncio.wait_for(run(), timeout=15))


@pytest.mark.parametrize(
    "bad_value", [float("nan"), float("inf"), True], ids=["nan", "inf", "bool"]
)
def test_service_rejects_invalid_value_as_strict_json(app_config, mock_bridge, bad_value):
    with OptiScopeMCPService(config=app_config, bridge=mock_bridge) as service:
        envelope(service.ccs_connect())
        previous = envelope(service.ccs_read_symbol("g_Kp"))["value"]
        envelope(service.ccs_write_symbol("g_Kp", bad_value, True), "ERR_TYPE_MISMATCH")
        assert envelope(service.ccs_read_symbol("g_Kp"))["value"] == previous


@pytest.mark.parametrize("injected", [False, True], ids=["owned", "injected"])
def test_service_close_respects_bridge_ownership(app_config, mock_bridge, injected):
    with OptiScopeMCPService(
        config=app_config, bridge=mock_bridge if injected else None
    ) as service:
        bridge = service.bridge
        assert service.owns_bridge is not injected
        assert envelope(service.ccs_connect())["connected"] is True
    service.close()
    assert bridge.status().connected is injected


def test_service_serializes_concurrent_writes(app_config):
    with OptiScopeMCPService(config=app_config) as service, ThreadPoolExecutor(6) as pool:
        envelope(service.ccs_connect())
        initial = envelope(service.ccs_read_symbol("g_Kp"))["value"]
        values = set(range(10, 16))
        write_gate = Barrier(len(values), timeout=5)

        def write(value):
            write_gate.wait()
            return envelope(service.ccs_write_symbol("g_Kp", value, True))

        writes = [pool.submit(write, value) for value in sorted(values)]
        chain = {}
        for write_future in writes:
            result = write_future.result(timeout=5)
            previous, written = result["previous_value"], result["written_value"]
            assert previous not in chain, result
            assert result["verified"] is True and result["readback_value"] == written
            chain[previous] = written
        cursor = initial
        for _ in values:
            cursor = chain.pop(cursor)
        assert not chain
        assert {future.result()["written_value"] for future in writes} == values
        assert envelope(service.ccs_read_symbol("g_Kp"))["value"] == cursor


def test_concurrent_close_drains_inflight_bridge_call_once(app_config, monkeypatch):
    entered, release, disconnected = Event(), Event(), Event()
    with OptiScopeMCPService(config=app_config) as service, ThreadPoolExecutor(3) as pool:
        bridge = service.bridge
        envelope(service.ccs_connect())
        read = bridge.read_symbol
        disconnect = bridge.disconnect
        calls = []

        def gated_read(*args, **kwargs):
            entered.set()
            assert release.wait(5), "test did not release the in-flight read"
            return read(*args, **kwargs)

        def record_disconnect():
            calls.append("disconnect")
            disconnected.set()
            return disconnect()

        monkeypatch.setattr(bridge, "read_symbol", gated_read)
        monkeypatch.setattr(bridge, "disconnect", record_disconnect)
        read_future = pool.submit(service.ccs_read_symbol, "g_Kp")
        try:
            assert entered.wait(5)
            closing = [Event(), Event()]

            def close(started):
                started.set()
                service.close()

            close_futures = [pool.submit(close, started) for started in closing]
            assert all(started.wait(5) for started in closing)
            assert not disconnected.wait(0.2), "close disconnected during an active read"
        finally:
            release.set()
        assert envelope(read_future.result(timeout=5))["symbol"] == "g_Kp"
        for future in close_futures:
            future.result(timeout=5)
        assert calls == ["disconnect"]
        assert bridge.status().connected is False


def test_disabled_mcp_refuses_registration_and_startup(
    app_config, mock_bridge, capsys, monkeypatch
):
    app_config["features"]["enable_mcp_server"] = False
    with pytest.raises(RuntimeError, match=r"features\.enable_mcp_server=false"):
        create_mcp_server(config=app_config, bridge=mock_bridge)

    def must_not_start(**_):
        pytest.fail("the disabled runner attempted to create an MCP server")

    monkeypatch.setattr("agent.mcp_server.create_mcp_server", must_not_start)
    assert run_mcp_server(config=app_config, bridge=mock_bridge, transport="stdio") == 0
    assert "features.enable_mcp_server=false" in capsys.readouterr().err
    assert mock_bridge.status().connected is False


@pytest.mark.parametrize("injected", [False, True], ids=["factory", "injected"])
def test_disabled_bridge_refuses_tools(app_config, mock_bridge, injected):
    app_config["features"]["enable_dss_bridge"] = False
    with OptiScopeMCPService(
        config=app_config, bridge=mock_bridge if injected else None
    ) as service:
        responses = {
            "connect": service.ccs_connect(),
            "read": service.ccs_read_symbol("g_Kp"),
            "write": service.ccs_write_symbol("g_Kp", 1.5, True),
        }
        assert {name: result["ok"] for name, result in responses.items()} == dict.fromkeys(
            responses,
            False,
        ), responses
        for result in responses.values():
            envelope(result, "ERR_BRIDGE_DISABLED")
