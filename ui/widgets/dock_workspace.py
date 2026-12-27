"""IDE-style dockable workspace for the Step Response Analysis page."""

from __future__ import annotations

from typing import Any, cast

from PySide6.QtCore import QByteArray, QRect, QSettings, QSize, Qt, Signal
from PySide6.QtGui import QAction, QKeySequence, QMouseEvent, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDockWidget,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QToolBar,
    QToolButton,
    QWidget,
)

from ui.icons import render_svg_icon
from ui.theme import LIGHT_PALETTE, ThemePalette

LAYOUT_V2_VERSION = 2
SETTINGS_STATE_KEY = "ui/layout/v2/step_workspace_state"
SETTINGS_VERSION_KEY = "ui/layout/v2/step_workspace_version"

DOCK_ORDER: tuple[tuple[str, str, str], ...] = (
    ("fileConfigDock", "文件配置", "dock-file"),
    ("curveListDock", "曲线列表", "dock-curves"),
    ("waveformDock", "波形画布", "dock-wave"),
    ("metricsDock", "指标对比表", "dock-metrics"),
    ("sessionLogDock", "会话日志", "dock-log"),
)


class DockTitleBar(QWidget):
    """Compact 26px custom title bar for all 5 step-workspace docks."""

    collapse_requested = Signal()
    maximize_requested = Signal()
    float_requested = Signal()
    close_requested = Signal()

    def __init__(
        self,
        title: str,
        icon_name: str,
        theme: ThemePalette | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._title = title
        self._icon_name = icon_name
        self._theme = theme or LIGHT_PALETTE
        self._collapsed = False
        self._maximized = False
        self._floating = False

        self.setProperty("role", "dockTitleBar")
        self.setFixedHeight(26)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 2, 4, 2)
        layout.setSpacing(4)

        self.grip_label = QLabel("⋮", self)
        self.grip_label.setFixedWidth(8)
        self.grip_label.setProperty("role", "secondary")
        self.grip_label.setToolTip("拖动此标题栏可悬浮、停靠、嵌套或合并为标签页")
        layout.addWidget(self.grip_label)

        self.icon_label = QLabel(self)
        self.icon_label.setFixedSize(16, 16)
        layout.addWidget(self.icon_label)

        self.title_label = QLabel(title, self)
        self.title_label.setProperty("role", "panelTitle")
        self.title_label.setToolTip(title)
        layout.addWidget(self.title_label, 1)

        self.collapse_btn = self._make_action_button(
            "折叠/展开面板（Ctrl+Alt+M）", "折叠/展开面板"
        )
        self.collapse_btn.clicked.connect(self.collapse_requested.emit)
        layout.addWidget(self.collapse_btn)

        self.maximize_btn = self._make_action_button(
            "最大化/还原面板（Ctrl+Alt+Enter）", "最大化/还原面板"
        )
        self.maximize_btn.clicked.connect(self.maximize_requested.emit)
        layout.addWidget(self.maximize_btn)

        self.float_btn = self._make_action_button(
            "浮动/停靠面板（Ctrl+Alt+F）", "浮动/停靠面板"
        )
        self.float_btn.clicked.connect(self.float_requested.emit)
        layout.addWidget(self.float_btn)

        self.close_btn = self._make_action_button(
            "关闭面板（Ctrl+Alt+W）", "关闭面板"
        )
        self.close_btn.clicked.connect(self.close_requested.emit)
        layout.addWidget(self.close_btn)

        self._refresh_icons()

    def _make_action_button(self, tooltip: str, accessible_name: str) -> QToolButton:
        btn = QToolButton(self)
        btn.setProperty("role", "dockAction")
        btn.setToolTip(tooltip)
        btn.setAccessibleName(accessible_name)
        btn.setIconSize(QSize(14, 14))
        btn.setAutoRaise(True)
        return btn

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.maximize_requested.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def set_state(
        self,
        *,
        collapsed: bool | None = None,
        maximized: bool | None = None,
        floating: bool | None = None,
    ) -> None:
        if collapsed is not None:
            self._collapsed = collapsed
        if maximized is not None:
            self._maximized = maximized
        if floating is not None:
            self._floating = floating
        self._refresh_icons()

    def apply_theme(self, theme: ThemePalette) -> None:
        self._theme = theme
        self._refresh_icons()

    def _refresh_icons(self) -> None:
        icon = render_svg_icon(self._icon_name, theme=self._theme, size=14)
        self.icon_label.setPixmap(icon.pixmap(14, 14))
        self.collapse_btn.setIcon(
            render_svg_icon(
                "dock-expand" if self._collapsed else "dock-collapse",
                theme=self._theme,
                size=14,
            )
        )
        self.maximize_btn.setIcon(
            render_svg_icon(
                "dock-restore" if self._maximized else "dock-maximize",
                theme=self._theme,
                size=14,
            )
        )
        self.float_btn.setIcon(
            render_svg_icon(
                "dock-dock" if self._floating else "dock-float",
                theme=self._theme,
                size=14,
            )
        )
        self.close_btn.setIcon(
            render_svg_icon("dock-close", theme=self._theme, size=14)
        )


class OptiDockWidget(QDockWidget):
    """Dock widget with reversible collapse, maximize state, and custom title bar."""

    def __init__(
        self,
        *,
        object_name: str,
        title: str,
        icon_name: str,
        content: QWidget,
        default_area: Qt.DockWidgetArea,
        theme: ThemePalette | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(title, parent)
        self.setObjectName(object_name)
        self._default_area = default_area
        self._content = content
        self._collapsed = False
        self._maximized = False
        self._expanded_min_height = content.minimumHeight()
        self._expanded_height = max(140, content.sizeHint().height())
        self._last_focus_widget: QWidget | None = None

        self.setAllowedAreas(Qt.DockWidgetArea.AllDockWidgetAreas)
        self.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
            | QDockWidget.DockWidgetFeature.DockWidgetClosable
        )
        self.setWidget(content)

        self.title_bar = DockTitleBar(title, icon_name, theme=theme, parent=self)
        self.setTitleBarWidget(self.title_bar)
        self.topLevelChanged.connect(self._on_top_level_changed)

    @property
    def default_area(self) -> Qt.DockWidgetArea:
        return self._default_area

    @property
    def content_widget(self) -> QWidget:
        return self._content

    def is_collapsed(self) -> bool:
        return self._collapsed

    def is_maximized(self) -> bool:
        return self._maximized

    def set_collapsed(self, collapsed: bool) -> None:
        if self._collapsed == collapsed:
            return
        if collapsed:
            focus_widget = QApplication.focusWidget()
            if focus_widget is not None and self._content.isAncestorOf(focus_widget):
                self._last_focus_widget = focus_widget
            self._expanded_height = max(120, self.height())
            self._expanded_min_height = self._content.minimumHeight()
            self._content.setVisible(False)
            self.setMinimumHeight(26)
            self.setMaximumHeight(26)
        else:
            self.setMaximumHeight(16777215)
            self.setMinimumHeight(max(60, self._expanded_min_height))
            self._content.setVisible(True)
            if self._last_focus_widget is not None and self._last_focus_widget.isVisible():
                self._last_focus_widget.setFocus(Qt.FocusReason.OtherFocusReason)
        self._collapsed = collapsed
        self.title_bar.set_state(collapsed=collapsed)

    def set_maximized_flag(self, maximized: bool) -> None:
        self._maximized = maximized
        self.title_bar.set_state(maximized=maximized)

    def _on_top_level_changed(self, floating: bool) -> None:
        self.title_bar.set_state(floating=floating)
        if not floating and self._maximized:
            self.set_maximized_flag(False)

    def apply_theme(self, theme: ThemePalette) -> None:
        self.title_bar.apply_theme(theme)


class StepWorkspaceWindow(QMainWindow):
    """Embedded QMainWindow hosting all 5 IDE-dockable step-analysis panels."""

    layout_warning = Signal(str)
    add_files_requested = Signal()
    reset_view_requested = Signal()
    global_style_requested = Signal()
    quick_export_requested = Signal()
    export_dialog_requested = Signal()
    reset_layout_requested = Signal()

    def __init__(
        self,
        *,
        file_config_panel: QWidget,
        curve_list_panel: QWidget,
        waveform_canvas: QWidget,
        metrics_table_panel: QWidget,
        session_log_panel: QWidget,
        theme: ThemePalette | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Widget)
        self._theme = theme or LIGHT_PALETTE
        self._docks: dict[str, OptiDockWidget] = {}
        self._maximized_dock_id: str | None = None
        self._pre_max_state: QByteArray | None = None
        self._pre_max_visibility: dict[str, bool] = {}
        self._pre_max_focus: QWidget | None = None
        self._pre_single_state: QByteArray | None = None
        self._pre_single_visibility: dict[str, bool] = {}

        self.setDockOptions(
            QMainWindow.DockOption.AllowNestedDocks
            | QMainWindow.DockOption.AllowTabbedDocks
            | QMainWindow.DockOption.AnimatedDocks
            | QMainWindow.DockOption.GroupedDragging
        )
        self.setTabPosition(
            Qt.DockWidgetArea.AllDockWidgetAreas,
            QTabWidgetTabPosition_North(),
        )

        # Zero-size hidden central placeholder so all 5 panels live purely in QDockWidgets.
        self._central_placeholder = QWidget(self)
        self._central_placeholder.setFixedSize(0, 0)
        self._central_placeholder.hide()
        self.setCentralWidget(self._central_placeholder)

        self._build_toolbar()
        self._build_docks(
            file_config_panel=file_config_panel,
            curve_list_panel=curve_list_panel,
            waveform_canvas=waveform_canvas,
            metrics_table_panel=metrics_table_panel,
            session_log_panel=session_log_panel,
        )
        self._register_shortcuts()
        self.reset_default_layout()

    def _build_toolbar(self) -> None:
        self.step_toolbar = QToolBar("阶跃分析工具栏", self)
        self.step_toolbar.setObjectName("stepWorkspaceToolBar")
        self.step_toolbar.setMovable(False)
        self.step_toolbar.setIconSize(QSize(16, 16))
        self.step_toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)

        self.add_file_action = QAction("添加文件", self)
        self.add_file_action.setToolTip("添加 .dat / .txt 阶跃数据文件（默认追加，Ctrl+O）")
        self.add_file_action.triggered.connect(self.add_files_requested.emit)

        self.reset_view_action = QAction("重置视图", self)
        self.reset_view_action.setToolTip("重置波形坐标范围（Ctrl+0）")
        self.reset_view_action.triggered.connect(self.reset_view_requested.emit)

        self.global_style_action = QAction("全局曲线样式", self)
        self.global_style_action.setToolTip("批量调整全部曲线线宽、线型或重置默认配色")
        self.global_style_action.triggered.connect(self.global_style_requested.emit)

        self.quick_export_action = QAction("快速导出", self)
        self.quick_export_action.setEnabled(False)
        self.quick_export_action.setToolTip("使用上次设置快速导出 PNG/SVG")
        self.quick_export_action.triggered.connect(self.quick_export_requested.emit)

        self.export_action = QAction("导出图表", self)
        self.export_action.setEnabled(False)
        self.export_action.setToolTip("打开高清 PNG/SVG 导出对话框（Ctrl+Shift+E）")
        self.export_action.triggered.connect(self.export_dialog_requested.emit)

        self.reset_layout_action = QAction("重置默认布局", self)
        self.reset_layout_action.setToolTip("恢复 5 个停靠面板默认布局（不清空数据）")
        self.reset_layout_action.triggered.connect(self.reset_layout_requested.emit)

        self.step_toolbar.addAction(self.add_file_action)
        self.step_toolbar.addAction(self.reset_view_action)
        self.step_toolbar.addAction(self.global_style_action)
        self.step_toolbar.addSeparator()
        self.step_toolbar.addAction(self.quick_export_action)
        self.step_toolbar.addAction(self.export_action)
        self.step_toolbar.addSeparator()
        self.step_toolbar.addAction(self.reset_layout_action)

        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.step_toolbar)
        self._refresh_toolbar_icons()

    def _refresh_toolbar_icons(self) -> None:
        self.add_file_action.setIcon(render_svg_icon("add-file", theme=self._theme))
        self.reset_view_action.setIcon(render_svg_icon("reset-view", theme=self._theme))
        self.global_style_action.setIcon(render_svg_icon("curve-style", theme=self._theme))
        self.quick_export_action.setIcon(render_svg_icon("quick-export", theme=self._theme))
        self.export_action.setIcon(render_svg_icon("export-plot", theme=self._theme))
        self.reset_layout_action.setIcon(render_svg_icon("layout-reset", theme=self._theme))

    def _build_docks(
        self,
        *,
        file_config_panel: QWidget,
        curve_list_panel: QWidget,
        waveform_canvas: QWidget,
        metrics_table_panel: QWidget,
        session_log_panel: QWidget,
    ) -> None:
        left_area = Qt.DockWidgetArea.LeftDockWidgetArea
        right_area = Qt.DockWidgetArea.RightDockWidgetArea
        dock_specs = (
            ("fileConfigDock", "文件配置", "dock-file", file_config_panel, left_area),
            ("curveListDock", "曲线列表", "dock-curves", curve_list_panel, left_area),
            ("waveformDock", "波形画布", "dock-wave", waveform_canvas, right_area),
            ("metricsDock", "指标对比表", "dock-metrics", metrics_table_panel, right_area),
            ("sessionLogDock", "会话日志", "dock-log", session_log_panel, right_area),
        )
        for obj_name, title, icon_name, widget, default_area in dock_specs:
            dock = OptiDockWidget(
                object_name=obj_name,
                title=title,
                icon_name=icon_name,
                content=widget,
                default_area=default_area,
                theme=self._theme,
                parent=self,
            )
            dock.title_bar.collapse_requested.connect(
                lambda dock_id=obj_name: self.toggle_dock_collapsed(dock_id)
            )
            dock.title_bar.maximize_requested.connect(
                lambda dock_id=obj_name: self.toggle_dock_maximized(dock_id)
            )
            dock.title_bar.float_requested.connect(
                lambda dock_id=obj_name: self.toggle_dock_floating(dock_id)
            )
            dock.title_bar.close_requested.connect(
                lambda dock_id=obj_name: self.close_dock(dock_id)
            )
            self._docks[obj_name] = dock

        self.file_config_dock = self._docks["fileConfigDock"]
        self.curve_list_dock = self._docks["curveListDock"]
        self.waveform_dock = self._docks["waveformDock"]
        self.metrics_dock = self._docks["metricsDock"]
        self.session_log_dock = self._docks["sessionLogDock"]

    def _register_shortcuts(self) -> None:
        for index, (dock_id, _, _) in enumerate(DOCK_ORDER, start=1):
            shortcut = QShortcut(QKeySequence(f"Ctrl+Shift+{index}"), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda d=dock_id: self.focus_dock(d))

        actions = (
            ("Ctrl+Alt+M", self._shortcut_collapse_focused),
            ("Ctrl+Alt+Return", self._shortcut_maximize_focused),
            ("Ctrl+Alt+Enter", self._shortcut_maximize_focused),
            ("Ctrl+Alt+F", self._shortcut_float_focused),
            ("Ctrl+Alt+W", self._shortcut_close_focused),
        )
        for seq, handler in actions:
            shortcut = QShortcut(QKeySequence(seq), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(handler)

    def _focused_dock_id(self) -> str | None:
        focus_widget = QApplication.focusWidget()
        if focus_widget is None:
            return None
        for dock_id, dock in self._docks.items():
            if focus_widget is dock or dock.isAncestorOf(focus_widget):
                return dock_id
        return None

    def _shortcut_collapse_focused(self) -> None:
        dock_id = self._focused_dock_id()
        if dock_id:
            self.toggle_dock_collapsed(dock_id)

    def _shortcut_maximize_focused(self) -> None:
        dock_id = self._focused_dock_id()
        if dock_id:
            self.toggle_dock_maximized(dock_id)

    def _shortcut_float_focused(self) -> None:
        dock_id = self._focused_dock_id()
        if dock_id:
            self.toggle_dock_floating(dock_id)

    def _shortcut_close_focused(self) -> None:
        dock_id = self._focused_dock_id()
        if dock_id:
            self.close_dock(dock_id)

    def docks(self) -> dict[str, OptiDockWidget]:
        return dict(self._docks)

    def dock_toggle_actions(self) -> list[QAction]:
        return [self._docks[dock_id].toggleViewAction() for dock_id, _, _ in DOCK_ORDER]

    def set_export_enabled(self, enabled: bool) -> None:
        self.export_action.setEnabled(enabled)
        self.quick_export_action.setEnabled(enabled)

    def reset_default_layout(self) -> None:
        """Restore the canonical 5-dock IDE layout without clearing any loaded data."""

        self._maximized_dock_id = None
        self._pre_max_state = None
        self._pre_max_visibility.clear()

        for dock in self._docks.values():
            dock.set_collapsed(False)
            dock.set_maximized_flag(False)
            if dock.isFloating():
                dock.setFloating(False)
            self.removeDockWidget(dock)

        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.file_config_dock)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.curve_list_dock)
        self.splitDockWidget(
            self.file_config_dock,
            self.curve_list_dock,
            Qt.Orientation.Vertical,
        )

        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.waveform_dock)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.metrics_dock)
        self.splitDockWidget(
            self.waveform_dock,
            self.metrics_dock,
            Qt.Orientation.Vertical,
        )
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.session_log_dock)
        self.tabifyDockWidget(self.metrics_dock, self.session_log_dock)

        for dock in self._docks.values():
            dock.setVisible(True)
        self.metrics_dock.raise_()

        total_w = max(self.width(), 960)
        left_w = min(280, max(220, int(total_w * 0.22)))
        right_w = max(480, total_w - left_w)
        self.resizeDocks(
            [self.file_config_dock, self.waveform_dock],
            [left_w, right_w],
            Qt.Orientation.Horizontal,
        )
        total_h = max(self.height(), 520)
        self.resizeDocks(
            [self.file_config_dock, self.curve_list_dock],
            [int(total_h * 0.42), int(total_h * 0.58)],
            Qt.Orientation.Vertical,
        )
        self.resizeDocks(
            [self.waveform_dock, self.metrics_dock],
            [int(total_h * 0.64), int(total_h * 0.36)],
            Qt.Orientation.Vertical,
        )

    def toggle_dock_collapsed(self, dock_id: str) -> None:
        dock = self._docks.get(dock_id)
        if dock is None:
            return
        dock.set_collapsed(not dock.is_collapsed())

    def toggle_dock_maximized(self, dock_id: str) -> None:
        dock = self._docks.get(dock_id)
        if dock is None:
            return

        if dock.isFloating():
            if dock.isMaximized():
                dock.showNormal()
                dock.set_maximized_flag(False)
            else:
                dock.set_collapsed(False)
                dock.showMaximized()
                dock.set_maximized_flag(True)
            return

        if self._maximized_dock_id == dock_id:
            self._restore_from_dock_maximize()
            return

        if self._maximized_dock_id is not None:
            self._restore_from_dock_maximize()

        self._pre_max_state = self.saveState(LAYOUT_V2_VERSION)
        self._pre_max_visibility = {
            did: d.isVisible() for did, d in self._docks.items()
        }
        self._pre_max_focus = QApplication.focusWidget()
        self._maximized_dock_id = dock_id

        dock.set_collapsed(False)
        for did, other in self._docks.items():
            if did == dock_id:
                other.setVisible(True)
                other.set_maximized_flag(True)
                other.raise_()
            elif not other.isFloating():
                other.setVisible(False)
                other.set_maximized_flag(False)

    def _restore_from_dock_maximize(self) -> None:
        state = self._pre_max_state
        visibility = dict(self._pre_max_visibility)
        prev_focus = self._pre_max_focus
        self._maximized_dock_id = None
        self._pre_max_state = None
        self._pre_max_visibility.clear()
        self._pre_max_focus = None

        for dock in self._docks.values():
            dock.set_maximized_flag(False)
        if state is not None and not state.isEmpty():
            self.restoreState(state, LAYOUT_V2_VERSION)
        for did, visible in visibility.items():
            dock = self._docks.get(did)
            if dock is not None:
                dock.setVisible(visible)
        if prev_focus is not None and prev_focus.isVisible():
            prev_focus.setFocus(Qt.FocusReason.OtherFocusReason)

    def toggle_dock_floating(self, dock_id: str) -> None:
        dock = self._docks.get(dock_id)
        if dock is None:
            return
        if self._maximized_dock_id == dock_id:
            self._restore_from_dock_maximize()
        new_floating = not dock.isFloating()
        dock.setFloating(new_floating)
        if new_floating:
            dock.set_collapsed(False)
            dock.resize(max(420, dock.width()), max(300, dock.height()))
            dock.show()
            dock.raise_()

    def close_dock(self, dock_id: str) -> None:
        dock = self._docks.get(dock_id)
        if dock is None:
            return
        if self._maximized_dock_id == dock_id:
            self._restore_from_dock_maximize()
        dock.setVisible(False)

    def focus_dock(self, dock_id: str) -> None:
        dock = self._docks.get(dock_id)
        if dock is None:
            return
        if self._maximized_dock_id is not None and self._maximized_dock_id != dock_id:
            self._restore_from_dock_maximize()
        dock.setVisible(True)
        dock.set_collapsed(False)
        dock.raise_()
        dock.content_widget.setFocus(Qt.FocusReason.OtherFocusReason)

    def focus_single_dock(self, dock_id: str) -> None:
        """Show only the chosen dock while caching the previous layout for recovery."""

        dock = self._docks.get(dock_id)
        if dock is None:
            return
        if self._maximized_dock_id is not None:
            self._restore_from_dock_maximize()
        self._pre_single_state = self.saveState(LAYOUT_V2_VERSION)
        self._pre_single_visibility = {did: d.isVisible() for did, d in self._docks.items()}
        for did, other in self._docks.items():
            other.setVisible(did == dock_id)
        dock.set_collapsed(False)
        dock.raise_()

    def has_previous_layout(self) -> bool:
        return self._pre_single_state is not None and not self._pre_single_state.isEmpty()

    def restore_previous_layout(self) -> bool:
        if not self.has_previous_layout():
            return False
        state = self._pre_single_state
        visibility = dict(self._pre_single_visibility)
        self._pre_single_state = None
        self._pre_single_visibility.clear()
        if state is not None:
            self.restoreState(state, LAYOUT_V2_VERSION)
        for did, visible in visibility.items():
            dock = self._docks.get(did)
            if dock is not None:
                dock.setVisible(visible)
        return True

    def save_layout_v2(self, settings: QSettings) -> None:
        """Persist dock layout under layout v2 QSettings keys."""

        if self._maximized_dock_id is not None:
            self._restore_from_dock_maximize()
        settings.setValue(SETTINGS_VERSION_KEY, LAYOUT_V2_VERSION)
        settings.setValue(SETTINGS_STATE_KEY, self.saveState(LAYOUT_V2_VERSION))

    def restore_layout_v2(self, settings: QSettings) -> bool:
        """Restore layout v2 with version, visibility, and off-screen fallback guards."""

        raw_version = settings.value(SETTINGS_VERSION_KEY)
        if raw_version is None:
            return True
        try:
            version = int(str(raw_version))
        except (TypeError, ValueError):
            self._fallback_layout("保存的布局版本号损坏，已恢复默认布局")
            return False
        if version != LAYOUT_V2_VERSION:
            self._fallback_layout(f"布局版本 v{version} 不兼容，已恢复默认布局")
            return False

        raw_state = settings.value(SETTINGS_STATE_KEY)
        if not isinstance(raw_state, QByteArray) or raw_state.isEmpty():
            self._fallback_layout("保存的停靠布局数据为空，已恢复默认布局")
            return False

        if not self.restoreState(raw_state, LAYOUT_V2_VERSION):
            self._fallback_layout("Qt 停靠布局恢复失败，已回退默认布局")
            return False

        # Guard: if all docks ended up hidden, fall back to default layout.
        if not any(dock.isVisible() for dock in self._docks.values()):
            self._fallback_layout("恢复的布局中所有面板均隐藏，已恢复默认布局")
            return False

        # Guard: pull any off-screen floating dock back to its default docked area.
        screen_rects = [
            screen.availableGeometry() for screen in QApplication.screens()
        ]
        if screen_rects:
            for dock in self._docks.values():
                if dock.isFloating():
                    dock_rect: QRect = dock.frameGeometry()
                    if not any(dock_rect.intersects(rect) for rect in screen_rects):
                        dock.setFloating(False)
                        self.addDockWidget(dock.default_area, dock)
                        self.layout_warning.emit(
                            f"浮动面板“{dock.windowTitle()}”位于屏幕可见区外，已自动重新停靠"
                        )
        return True

    def _fallback_layout(self, reason: str) -> None:
        self.reset_default_layout()
        self.layout_warning.emit(reason)

    def apply_theme(self, theme: ThemePalette) -> None:
        self._theme = theme
        self._refresh_toolbar_icons()
        for dock in self._docks.values():
            dock.apply_theme(theme)


def QTabWidgetTabPosition_North() -> Any:
    """Return QTabWidget.TabPosition.North cleanly for type-checked tab position."""

    from PySide6.QtWidgets import QTabWidget

    return cast(object, QTabWidget.TabPosition.North)
