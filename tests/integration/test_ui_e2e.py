"""Offscreen desktop acceptance; Qt signals, real workers, and Mock DSS only."""

import re
from datetime import datetime
from importlib.util import find_spec
from threading import Event, get_ident
from time import monotonic
from types import SimpleNamespace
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
        window = main_window.MainWindow(
            config=app_config,
            bridge=mock_bridge,
            check_updates_on_startup=False,
        )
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
    model = window.metrics_table_panel.table.model()
    return [model.index(row, 0).data() for row in range(model.rowCount())]


def plotted(window):
    return {item.name(): item for item in window.waveform_canvas.plot_item.listDataItems()}


def initial_batch(qt, window, tmp_path):
    captures = generate(tmp_path)
    paths = [captures["standard"], captures["same_ref"]]
    window.load_step_files(list(map(str, paths)))
    wait_workers(qt, window)
    assert window.bundle is not None, logs(window)
    return captures, [path.stem for path in paths]


def available_client_size(window, available):
    # Qt minimum sizes apply to the client area, while the screen must fit the frame.
    frame_overhead = window.frameGeometry().size() - window.size()
    return available.size() - frame_overhead


def test_application_shell_and_theme_switch(qt, show_window):
    from ui.theme import DARK_THEME_NAME, LIGHT_THEME_NAME

    window = show_window()
    from ui.widgets.dock_workspace import StepWorkspaceWindow
    from ui.widgets.dss_control_panel import DSSControlPanel
    from ui.widgets.mcp_control_panel import MCPControlPanel

    available = qt[0].primaryScreen().availableGeometry()
    client_size = available_client_size(window, available)
    assert window.windowTitle() == "OptiScope"
    assert window.minimumSize() == qt[1].QSize(
        min(960, client_size.width()),
        min(600, client_size.height()),
    )
    assert available.contains(window.frameGeometry()), (available, window.frameGeometry())
    stack = window.page_stack
    assert stack.count() == 3
    assert isinstance(stack.widget(0), StepWorkspaceWindow)
    assert isinstance(window.dss_panel, DSSControlPanel)
    assert isinstance(window.mcp_panel, MCPControlPanel)
    window.status_log_bar.bridge_label.click()
    assert window.current_page_index == 1 and window.dss_panel.isVisible()
    window.status_log_bar.mcp_label.click()
    assert window.current_page_index == 2 and window.mcp_panel.isVisible()
    window.switch_page(0)
    assert stack.currentWidget() is window.step_workspace
    assert {"检查更新…", "关于 OptiScope…"} <= {
        action.text() for action in (window.check_update_action, window.about_action)
    }
    view = window.waveform_canvas.plot_widget
    assert window.current_theme_name == LIGHT_THEME_NAME
    assert view.backgroundBrush().color().name() == "#ffffff"
    window.theme_action.trigger()
    assert window.current_theme_name == DARK_THEME_NAME
    assert view.backgroundBrush().color().name() == "#101820"
    window.theme_action.trigger()
    assert window.current_theme_name == LIGHT_THEME_NAME
    assert view.backgroundBrush().color().name() == "#ffffff"


@pytest.mark.parametrize(("width", "height"), [(1280, 672), (960, 492)])
def test_startup_frame_fits_available_geometry(qt, show_window, monkeypatch, width, height):
    _, core, widgets = qt
    available = core.QRect(40, 25, width, height)
    screen = SimpleNamespace(availableGeometry=lambda: available)
    monkeypatch.setattr(widgets.QApplication, "primaryScreen", lambda: screen)
    window = show_window()
    client_size = available_client_size(window, available)
    assert window.is_constrained_screen == (height < 600)
    assert window.minimumSize() == core.QSize(
        min(960, client_size.width()),
        min(600, client_size.height()),
    )
    assert available.contains(window.frameGeometry()), (available, window.frameGeometry())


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
    assert [responses.child(row).text() for row in range(2)] == names
    assert set(metric_names(window)) == set(names)
    ref_label = f"◆ {ref.label}"
    assert set(plotted(window)) == {ref_label, *names}
    assert list(plotted(window)[ref_label].yData[[0, -1]]) == [REF, REF]
    assert list(plotted(window)[names[0]].yData[[0, -1]]) == [INITIAL, REF]
    assert window.metrics_table_panel.source_model.item(0, 1).text() == "39112.000"

    responses.child(0).setText("Tuned loop")
    assert window.curve_list_panel.display_names()[first.series_id] == "Tuned loop"
    assert set(metric_names(window)) == {"Tuned loop", names[1]}
    assert set(plotted(window)) == {ref_label, "Tuned loop", names[1]}
    responses.child(0).setCheckState(core.Qt.CheckState.Unchecked)
    assert window.curve_list_panel.visibility_map()[first.series_id] is False
    assert set(plotted(window)) == {ref_label, names[1]}
    assert metric_names(window) == [names[1]]
    window.theme_action.trigger()
    assert set(plotted(window)) == {ref_label, names[1]}
    assert metric_names(window) == [names[1]]
    window.curve_list_panel.clear_vis_btn.click()
    assert not plotted(window)
    assert not window.export_action.isEnabled()
    responses.child(1).setCheckState(core.Qt.CheckState.Checked)
    assert set(plotted(window)) == {names[1]}
    assert window.export_action.isEnabled()

    # New path reuses series_1, which must not inherit the old path's overrides.
    window.load_step_files([str(captures["other_ref"])], append=False)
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


def test_dss_feature_off_still_has_accessible_page(qt, show_window, mock_bridge):
    from ui.widgets.dss_control_panel import DSSControlPanel

    window = show_window(bridge_enabled=False)
    window.status_log_bar.bridge_label.click()
    assert window.findChildren(DSSControlPanel) == [window.dss_panel]
    assert window.dss_panel.isVisible()
    assert not window.dss_panel.connect_btn.isEnabled()
    assert "功能关闭" in window.status_log_bar.bridge_label.text()
    assert mock_bridge.status().connected is False


@pytest.mark.parametrize(
    "dock_name",
    [
        "fileConfigDock",
        "curveListDock",
        "waveformDock",
        "metricsDock",
        "sessionLogDock",
    ],
)
def test_dock_title_bar_is_reversible(qt, show_window, dock_name):
    app, _, widgets = qt
    workspace = show_window().step_workspace
    assert len(workspace.findChildren(widgets.QDockWidget)) == 5
    docks = workspace.docks()
    dock = docks[dock_name]
    dock.raise_()
    title = dock.titleBarWidget()
    for button in (title.collapse_btn, title.maximize_btn, title.float_btn, title.close_btn):
        assert not button.icon().isNull() and button.toolTip()
    initial_area = workspace.dockWidgetArea(dock)
    title.collapse_btn.click()
    assert dock.is_collapsed() and dock.content_widget.isHidden()
    title.collapse_btn.click()
    assert not dock.is_collapsed() and not dock.content_widget.isHidden()
    title.maximize_btn.click()
    assert dock.is_maximized()
    assert all(other.isHidden() for other in docks.values() if other is not dock)
    title.maximize_btn.click()
    assert not dock.is_maximized()
    assert not any(other.isHidden() for other in docks.values())
    title.float_btn.click()
    app.processEvents()
    assert dock.isFloating()
    title.float_btn.click()
    assert not dock.isFloating() and workspace.dockWidgetArea(dock) == initial_area
    title.close_btn.click()
    assert dock.isHidden()
    workspace.reset_default_layout()
    assert not dock.isHidden() and not dock.isFloating()


def test_append_then_single_batch_and_delete_key(qt, show_window, tmp_path, monkeypatch):
    from PySide6.QtTest import QTest

    _, core, widgets = qt
    window = show_window()
    captures = generate(tmp_path)
    for file in ("standard", "same_ref", "other_ref"):
        window.load_step_files([str(captures[file])])
        wait_workers(qt, window)
    first, middle, last = [row.series_id for row in window.bundle.series]
    panel = window.curve_list_panel
    selector = panel.tree.selectionModel()
    flags = core.QItemSelectionModel.SelectionFlag

    def select(*rows):
        selector.clearSelection()
        for row in rows:
            selector.select(panel.model.item(1).child(row).index(), flags.Select | flags.Rows)

    row_delete = panel.model.item(1).child(1, 2).index()
    panel.tree.scrollTo(row_delete)
    qt[0].processEvents()
    rect = panel.tree.visualRect(row_delete)
    assert rect.isValid()
    QTest.mouseClick(panel.tree.viewport(), core.Qt.MouseButton.LeftButton, pos=rect.center())
    assert [row.series_id for row in window.bundle.series] == [first, last]
    assert len(metric_names(window)) == 2
    panel.undo_btn.click()
    assert len(window.bundle.series) == 3
    select(next(i for i, row in enumerate(window.bundle.series) if row.series_id == middle))
    QTest.keyClick(panel.tree, core.Qt.Key.Key_Delete)
    assert [row.series_id for row in window.bundle.series] == [first, last]
    assert len(metric_names(window)) == 2
    monkeypatch.setattr(
        widgets.QMessageBox, "question", lambda *_: widgets.QMessageBox.StandardButton.Yes
    )
    select(0, 1)
    panel.delete_btn.click()
    assert middle not in panel.visibility_map()
    assert window.bundle is None and not metric_names(window) and not plotted(window)


def test_styles_legend_and_wysiwyg_svg(qt, show_window, tmp_path):
    _, core, _ = qt
    window = show_window()
    _, names = initial_batch(qt, window, tmp_path)
    panel, canvas = window.curve_list_panel, window.waveform_canvas
    ref_name = next(name for name in plotted(window) if name not in names)
    assert [plotted(window)[name].opts["pen"].widthF() for name in names] == [2.4, 2.4]
    assert plotted(window)[ref_name].opts["pen"].widthF() == 2.6
    first = window.bundle.series[0].series_id
    panel.apply_global_style(
        "all_fdk", line_width=3.6, line_style="dash", color_action="uniform", color="#123456"
    )
    assert plotted(window)[names[1]].opts["pen"].widthF() == 3.6
    assert plotted(window)[names[1]].opts["pen"].color().name() == "#123456"
    for style, qt_style in [
        ("solid", "SolidLine"),
        ("dash", "DashLine"),
        ("dot", "DotLine"),
        ("dash_dot", "DashDotLine"),
    ]:
        panel.set_curve_style(first, color="#ab4137", line_width=4.1, line_style=style)
        pen = plotted(window)[names[0]].opts["pen"]
        assert (pen.color().name(), pen.widthF(), pen.style()) == (
            "#ab4137",
            4.1,
            getattr(core.Qt.PenStyle, qt_style),
        )
    assert len(canvas.legend.items) == 3
    canvas.legend_btn.click()
    assert canvas.legend_mode == "collapsed_ref_only"
    assert [label.text for _, label in canvas.legend.items] == [ref_name]
    assert set(plotted(window)) == {*names, ref_name}
    target = tmp_path / "style.svg"
    window.export_plot_async(
        PlotExportConfig(output_path=str(target), format="svg", collapse_legend_to_ref=True)
    )
    wait_workers(qt, window)
    svg = target.read_text(encoding="utf-8")
    assert "#ab4137" in svg and "#123456" in svg and "stroke-width: 4.1" in svg
    assert window.bundle.merged_refs[0].label in svg and all(name not in svg for name in names)
    panel.model.item(0).child(0).setCheckState(core.Qt.CheckState.Unchecked)
    assert not canvas.legend.isVisible() and not canvas.legend.items
    canvas.legend_btn.click()
    assert canvas.legend_mode == "hidden" and not canvas.legend.isVisible()
    canvas.legend_btn.click()
    assert canvas.legend_mode == "expanded"
    assert [label.text for _, label in canvas.legend.items] == names


def test_two_log_models_show_local_time_with_offset(qt, show_window):
    window = show_window()
    window.status_log_bar.append_log("INFO", "QA", "clock", "check")
    window.dss_panel._append_history(
        symbol="counter", previous="0", requested="1", readback="1", verified="yes", outcome="ok"
    )
    for model in (window.status_log_bar.log_model, window.dss_panel.history_model):
        assert model.horizontalHeaderItem(0).text() == "时间"
        cell = model.item(model.rowCount() - 1, 0)
        assert re.fullmatch(r"\d{2}:\d{2}:\d{2}", cell.text())
        full = datetime.fromisoformat(cell.toolTip().replace(" +", "+").replace(" -", "-"))
        assert full.utcoffset() == datetime.now().astimezone().utcoffset()
        assert full.strftime("%H:%M:%S") == cell.text()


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
