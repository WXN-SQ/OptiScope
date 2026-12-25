"""Offscreen desktop acceptance; Qt signals, real workers, and Mock DSS only."""

from importlib.util import find_spec
from threading import Event, get_ident
from time import monotonic
from xml.etree import ElementTree

import pytest
from PIL import Image

from core.models import AxisConfig, PlotExportConfig
from tests.fixtures.step_waveforms import INITIAL, REF, generate


@pytest.fixture(scope="module")
def qt():
    for dependency in ("PySide6", "pyqtgraph"):
        if find_spec(dependency) is None:
            pytest.skip(f"{dependency} is not installed; offscreen desktop requires both")
    with pytest.MonkeyPatch.context() as env:
        env.setenv("QT_QPA_PLATFORM", "offscreen")
        env.setenv("PYQTGRAPH_QT_LIB", "PySide6")
        from PySide6 import QtCore, QtWidgets

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        assert app.platformName() == "offscreen"
        yield app, QtCore, QtWidgets


def wait_ui(qt, predicate, description, timeout_ms=10_000):
    """Use a real, bounded event loop rather than sleeps or an unbounded spin."""
    if predicate():
        return
    _, core, _ = qt
    loop = core.QEventLoop()
    deadline = core.QTimer()
    deadline.setSingleShot(True)
    deadline.timeout.connect(loop.quit)
    poll = core.QTimer()
    poll.timeout.connect(lambda: loop.quit() if predicate() else None)
    poll.start(5)
    deadline.start(timeout_ms)
    try:
        loop.exec()
    finally:
        deadline.stop()
        poll.stop()
    assert predicate(), f"Timed out waiting for {description}"


def logs(window):
    model = window.status_log_bar.log_model
    return [
        tuple(model.item(row, col).text() for col in range(1, 5)) for row in range(model.rowCount())
    ]


def wait_workers(qt, window):
    # count alone can go to zero before queued Qt completion slots run.
    wait_ui(
        qt,
        lambda: not window._active_workers and not window._thread_pool.activeThreadCount(),
        "worker and queued callbacks to finish",
    )


@pytest.fixture
def show_window(qt, app_config, mock_bridge, tmp_path, monkeypatch):
    app, core, _ = qt
    from ui import main_window

    # Use a fresh file outside the repo instead of touching the host registry.
    monkeypatch.setattr(
        main_window,
        "QSettings",
        lambda *_: core.QSettings(
            str(tmp_path / "desktop.ini"),
            core.QSettings.Format.IniFormat,
        ),
    )
    original_style = app.styleSheet()
    windows = []

    def show(*, bridge_enabled=True):
        app_config["features"]["enable_dss_bridge"] = bridge_enabled
        window = main_window.MainWindow(config=app_config, bridge=mock_bridge)
        windows.append(window)
        window.show()
        app.processEvents()
        return window

    yield show
    try:
        for window in windows:
            if window.isVisible():
                assert window.close()
            wait_workers(qt, window)
            window.deleteLater()
        core.QCoreApplication.sendPostedEvents(None, core.QEvent.Type.DeferredDelete)
    finally:
        app.setStyleSheet(original_style)


def metric_names(window):
    model = window.metrics_table_panel.source_model
    return [model.item(row, 0).text() for row in range(model.rowCount())]


def plotted(window):
    return {item.name(): item for item in window.waveform_canvas.plot_item.listDataItems()}


def initial_batch(qt, window, tmp_path):
    captures = generate(tmp_path)
    paths = [captures["standard"], captures["same_ref"]]
    window.load_step_files(list(map(str, paths)))
    wait_workers(qt, window)
    assert window.bundle is not None, logs(window)
    return captures, [path.stem for path in paths]


def test_layout_six_panels_and_theme_switch(qt, show_window):
    from ui.theme import DARK_THEME_NAME, LIGHT_THEME_NAME

    window = show_window()
    assert (window.minimumWidth(), window.minimumHeight()) == (1280, 720)
    window.resize(800, 500)
    assert window.width() >= 1280 and window.height() >= 720
    panels = (
        window.file_config_panel,
        window.curve_list_panel,
        window.waveform_canvas,
        window.metrics_table_panel,
        window.dss_panel,
        window.status_log_bar,
    )
    assert len({id(panel) for panel in panels}) == 6
    assert all(
        panel is not None and window.isAncestorOf(panel) and panel.isVisible() for panel in panels
    )
    view = window.waveform_canvas.plot_widget
    assert window.current_theme_name == LIGHT_THEME_NAME
    assert view.backgroundBrush().color().name() == "#ffffff"
    window.theme_action.trigger()
    assert window.current_theme_name == DARK_THEME_NAME
    assert view.backgroundBrush().color().name() == "#101820"
    window.theme_action.trigger()
    assert window.current_theme_name == LIGHT_THEME_NAME
    assert view.backgroundBrush().color().name() == "#ffffff"


def test_multifile_linkage_rename_visibility_and_new_batch(qt, show_window, tmp_path):
    _, core, _ = qt
    window = show_window()
    captures, names = initial_batch(qt, window, tmp_path)
    assert window.bundle is not None
    (ref,) = window.bundle.merged_refs
    first, second = window.bundle.series
    assert ref.member_series_ids == [first.series_id, second.series_id]
    model = window.curve_list_panel.model
    refs, responses = model.item(0), model.item(1)
    assert (refs.rowCount(), responses.rowCount()) == (1, 2)
    assert [responses.child(row).text() for row in range(2)] == metric_names(window) == names
    ref_label = f"◆ {ref.label}"
    assert set(plotted(window)) == {ref_label, *names}
    assert list(plotted(window)[ref_label].yData[[0, -1]]) == [REF, REF]
    assert list(plotted(window)[names[0]].yData[[0, -1]]) == [INITIAL, REF]
    assert window.metrics_table_panel.source_model.item(0, 1).text() == "39112.000"

    responses.child(0).setText("Tuned loop")
    assert window.curve_list_panel.display_names()[first.series_id] == "Tuned loop"
    assert metric_names(window) == ["Tuned loop", names[1]]
    assert set(plotted(window)) == {ref_label, "Tuned loop", names[1]}
    responses.child(0).setCheckState(core.Qt.CheckState.Unchecked)
    assert window.curve_list_panel.visibility_map()[first.series_id] is False
    assert set(plotted(window)) == {ref_label, names[1]}
    assert metric_names(window) == ["Tuned loop", names[1]]
    window.theme_action.trigger()
    assert set(plotted(window)) == {ref_label, names[1]}
    assert metric_names(window) == ["Tuned loop", names[1]]
    window.curve_list_panel.clear_vis_btn.click()
    assert not plotted(window)
    assert not window.export_action.isEnabled()
    responses.child(1).setCheckState(core.Qt.CheckState.Checked)
    assert set(plotted(window)) == {names[1]}
    assert window.export_action.isEnabled()

    # New path reuses series_1, which must not inherit the old path's overrides.
    window.load_step_files([str(captures["other_ref"])])
    wait_workers(qt, window)
    assert len(window.bundle.series) == 1, logs(window)
    new_series = window.bundle.series[0]
    assert new_series.series_id == first.series_id
    assert metric_names(window) == ["other-ref"]
    assert model.item(1).child(0).text() == "other-ref"
    assert window.curve_list_panel.visibility_map() == {new_series.series_id: True}
    assert "other-ref" in plotted(window) and "Tuned loop" not in plotted(window)


@pytest.mark.parametrize("fmt", ["png", "svg", "error"])
def test_async_export_and_nonmodal_status(qt, show_window, tmp_path, monkeypatch, fmt):
    app, core, widgets = qt
    from ui import main_window

    window = show_window()
    initial_batch(qt, window, tmp_path)
    window.curve_list_panel.model.item(1).child(0).setText("Publication loop")
    window.theme_action.trigger()
    target = tmp_path / f"offscreen.{fmt}"
    if fmt == "error":
        # Export to an existing directory to provoke the real Agg error path.
        target.mkdir()
    config = PlotExportConfig(
        output_path=str(target),
        format="png" if fmt == "error" else fmt,
        dpi=80,
        axis=AxisConfig(x_label="Cycle", y_label="Amplitude"),
    )
    release = Event()
    calls = []
    modal_windows = []
    heartbeats = []
    real_export = main_window.export_step_plot

    def gated_export(*args, **kwargs):
        calls.append(get_ident())
        if not release.wait(timeout=3):
            raise RuntimeError("Qt did not process a heartbeat while the export was running")
        return real_export(*args, **kwargs)

    def monitor():
        modal = app.activeModalWidget()
        if modal is not None:
            modal_windows.append(modal.windowTitle())
            if isinstance(modal, widgets.QDialog):
                modal.reject()  # Let a regressed exec() return so the assertion can fail.
            else:
                modal.close()
        heartbeats.append(not window.export_action.isEnabled())
        release.set()

    monkeypatch.setattr(main_window, "export_step_plot", gated_export)
    timer = core.QTimer()
    timer.timeout.connect(monitor)
    timer.start(5)
    try:
        window.export_plot_async(config)
        assert not window.export_action.isEnabled()
        wait_workers(qt, window)
        monitor()
    finally:
        release.set()
        timer.stop()
    assert calls and len(calls) == 1 and calls[0] != get_ident()
    assert any(heartbeats)
    assert not modal_windows
    assert window.export_action.isEnabled()

    bar = window.status_log_bar
    if fmt == "error":
        assert "ERR_EXPORT_FAILED" in bar.task_label.text()
        assert bar.copy_err_btn.isVisible()
        assert any(
            source == "Export" and "ERR_EXPORT_FAILED" in details
            for _, source, _, details in logs(window)
        )
    else:
        assert fmt.upper() in bar.task_label.text() and target.name in bar.task_label.text()
        assert str(target) in bar.task_label.toolTip()
        assert bar.open_export_btn.isVisible()
        assert any(
            source == "Export" and str(target) in details and "800x480" in details
            for _, source, _, details in logs(window)
        )
    if fmt == "png":
        with Image.open(target) as image:
            assert image.format == "PNG" and image.size == (800, 480)
            assert image.convert("RGB").getpixel((0, 0)) == (255, 255, 255)
    elif fmt == "svg":
        root = ElementTree.parse(target).getroot()
        assert root.tag == "{http://www.w3.org/2000/svg}svg"
        assert root.findall(".//{http://www.w3.org/2000/svg}path")
        assert "Publication loop" in target.read_text(encoding="utf-8")


def test_dss_feature_off_hides_controls(qt, show_window, mock_bridge):
    from ui.widgets.dss_control_panel import DSSControlPanel

    window = show_window(bridge_enabled=False)
    assert not any(
        panel.isVisible() and panel.isEnabled() for panel in window.findChildren(DSSControlPanel)
    )
    assert "功能关闭" in window.status_log_bar.bridge_label.text()
    assert mock_bridge.status().connected is False


def answer_confirmation(qt, button, *, approve):
    app, core, widgets = qt
    from ui.widgets.dss_control_panel import ConfirmWriteDialog

    seen = []
    deadline = monotonic() + 3

    def handle_dialog():
        dialog = app.activeModalWidget()
        if isinstance(dialog, ConfirmWriteDialog):
            seen.append([label.text() for label in dialog.findChildren(widgets.QLabel)])
            buttons = dialog.findChild(widgets.QDialogButtonBox)
            choice = buttons.StandardButton.Ok if approve else buttons.StandardButton.Cancel
            buttons.button(choice).click()
        elif dialog is not None and monotonic() >= deadline:
            dialog.close()  # Release a modal of the wrong type; fail below.

    timer = core.QTimer()
    timer.timeout.connect(handle_dialog)
    timer.start(5)
    try:
        button.click()
    finally:
        timer.stop()
    assert len(seen) == 1, "expected one real write confirmation dialog"
    assert app.activeModalWidget() is None
    return seen[0]


@pytest.mark.parametrize(("symbol", "requested"), [("counter", 7), ("g_Kp", 7.25)])
def test_mock_dss_read_confirm_cancel_write_verify(
    qt, show_window, mock_bridge, monkeypatch, symbol, requested
):
    window = show_window()
    panel = window.dss_panel
    assert panel is not None
    panel.set_collapsed(False)
    row = panel._symbol_rows[symbol]
    assert not row.read_btn.isEnabled() and not row.write_btn.isEnabled()
    panel.cpu_edit.setText("OffscreenMockCPU")
    panel.connect_btn.click()
    wait_workers(qt, window)
    assert mock_bridge.status().connected and mock_bridge.status().target_cpu == "OffscreenMockCPU"
    assert panel.mode_badge.text() == "MOCK"
    assert row.read_btn.isEnabled() and row.write_btn.isEnabled()
    initial = mock_bridge.read_symbol(symbol)
    assert type(initial.value) is type(requested)
    row.read_btn.click()
    wait_workers(qt, window)
    assert f"{symbol} = {initial.value} ({initial.value_type})" in logs(window)[-1][-1]
    assert "—" not in row.current_label.text()

    writes = []
    real_write = mock_bridge.write_symbol

    def watch_write(symbol, value, **kwargs):
        writes.append((symbol, value, kwargs["verify_readback"]))
        return real_write(symbol, value, **kwargs)

    monkeypatch.setattr(mock_bridge, "write_symbol", watch_write)
    history_rows = panel.history_model.rowCount()
    row.input_edit.setText(str(requested))
    labels = answer_confirmation(qt, row.write_btn, approve=False)
    assert "MOCK" in labels and "OffscreenMockCPU" in labels
    assert any(symbol in label for label in labels)
    assert any(label.startswith("[") and initial.value_type in label for label in labels)
    assert f"{requested:g}" in labels
    assert any("verify_readback=True" in label for label in labels)
    wait_workers(qt, window)
    assert not writes and panel.history_model.rowCount() == history_rows
    assert mock_bridge.read_symbol(symbol).value == initial.value

    answer_confirmation(qt, row.write_btn, approve=True)
    wait_workers(qt, window)
    assert writes == [(symbol, requested, True)] and type(writes[0][1]) is type(requested)
    result = mock_bridge.read_symbol(symbol)
    assert result.value == requested and type(result.value) is type(requested)
    assert result.value_type == initial.value_type
    assert panel.history_model.rowCount() == history_rows + 1
    assert f"readback={requested}, verified=True" in logs(window)[-1][-1]
    row.read_btn.click()
    wait_workers(qt, window)
    assert f"{symbol} = {requested} ({result.value_type})" in logs(window)[-1][-1]

    # Close after submitting another real read, before its callback is dispatched.
    row.read_btn.click()
    assert window._active_workers
    assert window.close()
    wait_workers(qt, window)
    assert not window.isVisible()
    assert mock_bridge.status().connected is False
