# OptiScope v0.2.0 架构、接口、UI 停靠、自动更新与安装包冻结契约

- **文档状态**：`FROZEN v0.2.0`（冻结日期：2026-12-27）
- **需求来源**：`REQ-20261226-002`（图标瘦身、标准 Windows 安装包、远程自动更新与 12 项实机问题修复）
- **基线提交**：`WXN-SQ/develop_optiScope_Ethan` @ `9954eac703fdfc4d8f17b3903ceda5f10ba24f61`
- **兼容性原则**：完全向后兼容 `contract_v1.0.md` 既有公共签名、21 项错误码、7 个 MCP Tool 名称与返回包络、Python ↔ `dss_server.js` 7 条 JSON Lines 协议及 v1.1 冻结态配置解析优先级；所有新增字段/参数均为向后兼容可选扩展。

---

## 1. 主人已确认的 4 项核心决策

1. **安装与远程更新形态**：PyInstaller `--onedir` 目录版 + **Inno Setup 6** 标准 Windows 安装包（`OptiScope_Setup_vX.Y.Z.exe`，LZMA2 固实压缩目标 `45–65 MB`，升级保留用户本地 `configs/app_config.yaml`）+ 纯 Python 轻量内置自动更新模块（SHA-256 强校验 + `/SILENT /CLOSEAPPLICATIONS /RESTARTAPPLICATIONS` 静默升级重启）。本机获授权使用 `winget install JRSoftware.InnoSetup` 安装 Inno Setup 6。
2. **远端更新托管源**：`https://github.com/WXN-SQ/OptiScope` 已公开（`PUBLIC`）；默认远端清单 URL 为 `https://github.com/WXN-SQ/OptiScope/releases/latest/download/latest.json`，支持在 `app_config.yaml` 的 `updater.manifest_url` 覆盖（含本地 Mock HTTP 验收）。
3. **运行时图标资产**：原 `2000×2000` 母版移至 `assets/design/optiscope_icon_master.png`（不随安装包分发）；运行时 `assets/icons/optiscope_icon.png` 降采样为 `256×256` 优化 PNG，搭配 6 帧（`16/32/48/64/128/256`）PNG 压缩 `assets/icons/optiscope_icon.ico`，两者合计严格 `< 150 KB`（目标 `60–90 KB`）。
4. **界面时间口径**：桌面端所有面向用户的时间展示（底部日志栏、DSS 调参历史表）统一改为**本机时区时间**（`datetime.now().astimezone().strftime("%H:%M:%S")`，列头统一为 `时间`，悬停 Tooltip 展示完整本地 ISO 含时区偏移如 `2026-12-27 14:15:00 +08:00`）；底层 `bridge/` 与 MCP 协议的 `timestamp_iso` 字段保持标准 UTC ISO-8601 不变。

---

## 2. 版本号单一事实来源与配置契约

### 2.1 统一版本常量（`core/version.py`）
- 新增 `core/version.py`：
  ```python
  APP_NAME: str = "OptiScope"
  APP_VERSION: str = "0.2.0"
  __version__: str = APP_VERSION
  ```
- `pyproject.toml` 的 `version` 同步更新为 `"0.2.0"`。
- `agent/mcp_server.py` 构造 `FastMCP("OptiScope", version=APP_VERSION)`，消除 `serverInfo.version` 误报 FastMCP 框架版本问题。
- 打包脚本、Inno Setup `.iss`、`latest.json` 与桌面端“检查更新 / 关于”统一引用 `APP_VERSION`。

### 2.2 `configs/app_config.yaml` 扩展与兼容规则
- 既有 4 个强制顶层节（`features`、`step_analysis_defaults`、`dss`、`ui`）保持必填校验不变，确保老版本升级保留下来的 `app_config.yaml` 可 100% 无缝加载。
- 新增**可选**顶层节 `updater`（不得加入 `_REQUIRED_SECTIONS`；缺省时由 `core/config.py` / `core/updater.py` 自动补齐默认值）：
  ```yaml
  updater:
    enabled: true
    check_on_startup: true
    manifest_url: "https://github.com/WXN-SQ/OptiScope/releases/latest/download/latest.json"
    timeout_ms: 8000
    allow_insecure_http_localhost: true
  ```
- `ui.min_window_size` 默认值由 `[1280, 720]` 下调为 `[960, 600]`，并在启动时按主屏 `availableGeometry()` **扣除真实窗口外框开销（`frameGeometry - geometry`）后动态夹紧客户端最小尺寸与外框**，确保含边框外框严格落入 `availableGeometry()`，根治 `1080p@150%`（可用高度 `672–680 px`）被任务栏遮挡及 `+4 px` 外框越界问题。
- 桌面入口 `main.build_application(..., *, persist_settings: bool = True)` 与 `MainWindow(..., *, persist_settings: bool = True)` 支持在 `--smoke-test` 下默认禁用 `HKCU` 注册表 `QSettings` 读写（置 `None`），并支持通过环境变量 `OPTISCOPE_SETTINGS_INI` 重定向至临时 INI 文件做持久化隔离测试。
- 冻结态配置查找优先级不变：`--config <path>` > `<exe_dir>/configs/app_config.yaml` > `<exe_dir>/app_config.yaml` > `<_MEIPASS>/configs/app_config.yaml`（在 PyInstaller 6 `--onedir` 中 `_MEIPASS` 指向 `<exe_dir>/_internal`）。

---

## 3. `core/` 引擎层契约扩展（向后兼容 v1.0）

架构隔离红线不变：`core/` 严禁导入 `PySide6`、`pyqtgraph`、`ui`、`bridge`、`agent`、`fastmcp`。

### 3.1 懒加载隔离（根治 MCP 冷启动耗时）
- `core/__init__.py` 改用 PEP 562 模块级 `__getattr__(name)` 延迟导出公共符号，严禁在模块顶层急切导入 `core.engine`、`core.plotters.step_plotter`、`numpy` 或 `matplotlib`。
- `core/plotters/step_plotter.py` 延迟到实际调用 `export_plot(...)` 时才导入 `matplotlib` 并设置 `matplotlib.use("Agg", force=True)`。
- `core/engine.py` 延迟到 `export_step_plot(...)` 调用时再导入 `core.plotters.step_plotter`。
- 验收守卫：执行 `import core.config`、`import core.version` 或运行 `main.py --mcp --smoke-test` 后，`sys.modules` 中**不得包含** `matplotlib`、`PySide6`、`pyqtgraph`。

### 3.2 新增数据模型与扩展字段（`core/models.py`）
- 新增 `CurveStyleSpec`：
  ```python
  @dataclass
  class CurveStyleSpec:
      color: str | None = None
      line_width: float | None = None
      line_style: str | None = None  # "solid" | "dash" | "dot" | "dash_dot"
  ```
- `PlotExportConfig` 末尾向后兼容追加 3 个带默认值的可选字段：
  - `default_line_width: float = 2.2`
  - `ref_line_width: float = 2.4`
  - `collapse_legend_to_ref: bool = False`

### 3.3 增量增删与所见即所得导出签名（`core/engine.py`、`core/plotters/step_plotter.py`）
- 既有 `inspect_data_file`、`parse_step_file`、`deduplicate_refs`、`analyze_step_files` 签名保持 100% 不变。
- `core/engine.py` 新增两个纯函数：
  ```python
  def allocate_next_series_id(existing_ids: Sequence[str]) -> str: ...
  def rebuild_step_bundle(
      series_list: Sequence[ParsedStepData],
      parse_config: ParseConfig | None = None,
      metrics_config: StepMetricsConfig | None = None,
      display_names: Mapping[str, str] | None = None,
  ) -> StepAnalysisBundle: ...
  ```
  - `allocate_next_series_id` 返回单调递增的 `"series_<max_n + 1>"`，增删中间曲线永不冲突。
  - `rebuild_step_bundle` 保留已有 `ParsedStepData.series_id` 不顺移、不重读磁盘，自动重跑 `deduplicate_refs` 与 `metrics`；`series_list` 为空时返回空 `StepAnalysisBundle` 不抛异常。
- `core/engine.py:export_step_plot` 与 `core/plotters/step_plotter.py:export_plot` 末尾向后兼容追加可选参数：
  - `line_style_map: Mapping[str, str] | None = None`（合法值 `"solid"` / `"dash"` / `"dot"` / `"dash_dot"`，映射至 `"-"` / `"--"` / `":"` / `"-."`）
  - `line_width_map: Mapping[str, float] | None = None`（须为有限正数 `> 0`，非法值抛 `OptiScopeError(ERR_EXPORT_FAILED, ...)`）
- 图例折叠导出：当 `export_config.show_legend=True` 且 `export_config.collapse_legend_to_ref=True` 时，仅将可见的 `ref` 曲线句柄传入 `axis.legend(handles=ref_handles)`；若无可见 `ref` 则不绘制空图例框。

### 3.4 新增错误码（`core/errors.py`）
保留既有 21 个 `ERR_*` 常量不变，新增 7 个更新域错误码（全仓共 28 个）：
- `ERR_UPDATE_INVALID_URL`
- `ERR_UPDATE_CHECK_FAILED`
- `ERR_UPDATE_MANIFEST_INVALID`
- `ERR_UPDATE_DOWNLOAD_FAILED`
- `ERR_UPDATE_HASH_MISMATCH`
- `ERR_UPDATE_CANCELLED`
- `ERR_UPDATE_LAUNCH_FAILED`

---

## 4. 远程自动更新模块契约（`core/updater.py`）

纯 Python 标准库实现（`urllib.request` / `hashlib` / `json` / `subprocess`），零 Qt 依赖，便于独立单测与本地 Mock HTTP 验收。

### 4.1 远端版本清单 `latest.json` 协议（`schema_version: "1.0"`）
```json
{
  "schema_version": "1.0",
  "version": "0.2.0",
  "published_at": "2026-12-27T00:00:00Z",
  "release_notes": "本次更新说明",
  "installer": {
    "filename": "OptiScope_Setup_v0.2.0.exe",
    "url": "https://github.com/WXN-SQ/OptiScope/releases/download/v0.2.0/OptiScope_Setup_v0.2.0.exe",
    "sha256": "<64位十六进制SHA-256>",
    "size_bytes": 55000000
  },
  "min_supported_version": "0.1.0"
}
```

### 4.2 冻结公共 API（`core/updater.py`）
- 数据类：`UpdaterConfig`、`UpdateManifest`、`UpdateCheckResult`（`status` 枚举：`"update_available" | "up_to_date" | "disabled" | "unconfigured" | "error"`）、`DownloadVerifyResult`。
- 公共函数：
  - `parse_updater_config(app_config: Mapping[str, Any]) -> UpdaterConfig`
  - `parse_semver(version_str: str) -> tuple[int, int, int]`
  - `is_newer_version(candidate: str, current: str) -> bool`
  - `validate_update_url(url: str, *, allow_insecure_http_localhost: bool = True) -> str`（仅允许 `https://`；当 `allow_insecure_http_localhost=True` 时放行 `http://127.0.0.1` / `http://localhost` / `http://[::1]`；拒绝其余明文 HTTP、`file://` 及非常规协议，失败抛 `OptiScopeError(ERR_UPDATE_INVALID_URL, ...)`）
  - `check_for_update(config: UpdaterConfig, current_version: str = APP_VERSION) -> UpdateCheckResult`（断网/超时/非法清单绝不向上抛未捕获异常，始终返回结构化 `status="error"`，确保绝不阻塞软件启动）
  - `download_and_verify_installer(manifest: UpdateManifest, dest_dir: str | Path, *, timeout_ms: int = 30000, allow_insecure_http_localhost: bool = True, progress_callback: Callable[[int, int | None], None] | None = None, cancel_check: Callable[[], bool] | None = None) -> DownloadVerifyResult`（流式写入 `.part` 临时文件并同步计算 SHA-256；校验不匹配立即删除 `.part` 并抛 `OptiScopeError(ERR_UPDATE_HASH_MISMATCH, ...)`；用户取消删除 `.part` 并抛 `OptiScopeError(ERR_UPDATE_CANCELLED, ...)`；校验通过后原子重命名）
  - `build_silent_install_command(installer_path: str | Path, *, install_dir: str | Path | None = None) -> list[str]`（固定返回 `[str(installer_path), "/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"]`，传入 `install_dir` 时追加 `f"/DIR={install_dir}"`）
  - `launch_installer_and_prepare_exit(installer_path: str | Path, *, install_dir: str | Path | None = None) -> int`（以独立子进程启动安装器并返回 PID；调用方随后断开桥接并退出主进程）。

---

## 5. MCP STDIO 根治与 CLI 契约（`agent/mcp_server.py`、`main.py`）

1. **彻底根除 FastMCP `Errno 2` 崩溃（问题 2 首要根因）**：
   - 在导入 `fastmcp` 前无条件执行：
     - `os.environ.setdefault("FASTMCP_CHECK_FOR_UPDATES", "off")`
     - `os.environ.setdefault("FASTMCP_SHOW_SERVER_BANNER", "false")`
   - `run_mcp_server(...)` 调用 `server.run(...)` 时显式传入 `show_banner=False`（带签名兼容检查）。
   - 所有日志输出强制走 `sys.stderr`，确保 `stdio` 模式下 `stdout` 逐字节仅输出纯净 JSON-RPC 2.0 帧。
2. **CLI 兼容与快速自检（`main.py`）**：
   - 规范调用：`OptiScope.exe --mcp --transport stdio|sse|streamable-http [--config PATH]`。
   - 兼容别名：`--mcp --stdio`（与 `--mcp --transport stdio` 等价；若同时传冲突的 `--transport sse|streamable-http` 则返回退出码 `2`）。
   - `--mcp --smoke-test` 校验 7 个工具完整注册、`serverInfo.version == APP_VERSION` 且 `matplotlib` 未被加载。
3. **STDIO 性能目标**：在 `--onedir` 安装态下，隔离空 `FASTMCP_HOME` 启动 `OptiScope.exe --mcp --transport stdio` 完成 `initialize`（`2024-11-05` 与 `2025-03-26`）+ `tools/list` 端到端握手耗时 **`< 3.5 s`**，`stdout` 零杂讯，`rc = 0`。

---

## 6. UI / UX 重构契约（修复问题 1、3、4、5、6、7、8、9、10、11、12）

详细视觉规范与尺寸像素预算由 `UI/UX设计师Maya` 在 `docs/design/ui_spec_v0.2.md` 落地，架构冻结硬性约束如下：

1. **窗口标题（问题 4）**：固定为 `"OptiScope"`，去除所有副标题后缀。
2. **三大并列独立顶层工作区（问题 1）**：
   - 外层 `MainWindow` 提供紧凑左侧导航栏（或顶层轻量切换栏）+ `QStackedWidget`，并列承载：
     1. **阶跃响应分析页**（内嵌独立子 `QMainWindow`：`StepWorkspaceWindow`，彻底隔离 Dock 停靠状态）；
     2. **CCS / DSS 在线调试页**（承载 `DSSControlPanel`，无论默认配置是否启用均可切入查看状态、配置路径或在线调参）；
     3. **MCP 服务与接入页**（新增 `MCPControlPanel`：展示配置开关、服务版本号、7 个工具清单、一键复制豆包/Cursor STDIO JSON 配置、标准参数 `--mcp --transport stdio` 指引、一键运行本机 MCP 自检）。
   - 底部状态栏中的 Bridge / MCP 状态胶囊升级为**可点击交互按钮**（保留 `bridge_label` / `mcp_label` 属性与 `.text()` 兼容既有测试，同时暴露点击信号直接切换至对应独立页面）。
   - `MainWindow` 保留 `window.dss_panel` 与 `window.status_log_bar` 属性兼容既有集成测试。
3. **IDE 级可停靠面板系统（问题 8）**：
   - 阶跃响应分析页（`StepWorkspaceWindow`）启用 `QMainWindow.DockOption.AllowNestedDocks | AllowTabbedDocks | AnimatedDocks | GroupedDragging`，5 个核心功能框（文件配置、曲线列表、波形画布、指标对比表、会话日志）均以 `QDockWidget` 承载（零尺寸隐藏中央占位控件），支持自由拖动悬浮、边缘自动吸附、嵌套拆分与标签页合并。
   - 统一自定义紧凑标题栏（`DockTitleBar`）：标题 + `最小化/折叠` + `最大化/还原`（缓存 `saveState` 并隐藏同级其他 Dock，悬浮态则 `showMaximized`）+ `浮动/停靠` + `关闭`（全图标 + Tooltip）。
   - 菜单栏「视图(&V)」提供全部面板显隐切换（`toggleViewAction()`）与「重置默认布局」动作；使用新版 `QSettings` layout 版本号持久化（不与旧 v1.0 splitter 冲突）。
4. **分辨率适配、零重叠与紧凑图标化（问题 3、7、10）**：
   - 移除所有导致垂直溢出的刚性 `520`/`300`/`200` `setMinimumSize` 与 `setFixedHeight(44)`；`min_window_size` 设为 `[960, 600]` 并按屏幕可用区动态夹紧。
   - 消除 `QDockWidget` 内冗余的 `QGroupBox` 嵌套框；基础字号 `12px`，按钮/输入高度 `24–26px`，表格行高 `24px`，拖放区紧凑化。
   - 顶部工具栏与波形画布工具栏全部改为**紧凑内置 SVG 矢量图标按钮**（基于已打包的 `PySide6.QtSvg`），悬停显示完整中文功能名与快捷键 Tooltip。
5. **曲线增量追加与删除（问题 6）**：
   - 拖放文件与“添加文件”默认以**追加模式**（`load_step_files(..., append=True)`）叠加至现有曲线，不清空已有曲线；同时保留显式 `append=False` / “清空全部”操作。
   - 曲线列表支持单条删除按钮、多选删除、`Delete` 键及右键菜单删除，删除后通过 `rebuild_step_bundle` 同步刷新画布、`ref` 分组与指标对比表。
6. **曲线样式全局与单线调节（问题 5）**：
   - 画布默认线宽上调至 `fdk = 2.4`（选中 `3.2`）、`ref = 2.6`。
   - 提供**全局批量调节**（统一修改全部响应曲线线宽、线型、或重置默认配色）与**单条曲线独立调节**（行内色块/右键菜单/样式弹窗单独修改线宽、线型 `solid/dash/dot/dash_dot`、颜色），并实时同步画布与 PNG/SVG 导出。
7. **指标表与曲线显隐联动（问题 9）**：
   - `_NumericSortProxy` 重写 `filterAcceptsRow()`，仅显示当前未隐藏的 `fdk` 曲线行，显隐切换后同步刷新冻结首列几何。
8. **图例折叠功能（问题 11）**：
   - 画布提供图例展开/折叠（仅显 `ref`）/隐藏控制；折叠时保留图元 `item.name()` 供测试读取，通过重建 `LegendItem` 仅展示可见的 `ref` 曲线图例；导出对话框支持勾选“折叠图例（仅参考曲线）”透传 `collapse_legend_to_ref`。
9. **远程更新 UI 集成**：
   - 菜单栏「帮助(&H)」新增「检查更新…」与「关于 OptiScope…」入口；启动时若 `updater.enabled && updater.check_on_startup`，在 `QThreadPool` 后台异步静默检查，仅在发现新版时弹出非破坏性更新提示对话框（显示版本号与更新日志、进度条、取消、SHA-256 校验通过后确认静默升级重启）。
10. **时间显示修正（问题 12）**：
    - `status_log_bar.py` 与 `dss_control_panel.py` 统一显示本机时区时间 `HH:MM:SS`，列头改为 `时间`，单元格 Tooltip 展示完整本地 ISO 时间（含 `+08:00` 等时区偏移）。

---

## 7. 图标资产瘦身与 `--onedir` + Inno Setup 6 打包契约

1. **图标资产**：
   - `assets/design/optiscope_icon_master.png`：保留原 `2000×2000` RGBA 母版（**严禁**打入 PyInstaller `datas` 或 Inno Setup 安装包）。
   - `assets/icons/optiscope_icon.png`：`256×256` RGBA 优化 PNG（`packaging/generate_icons.py` 生成）。
   - `assets/icons/optiscope_icon.ico`：6 帧（`16/32/48/64/128/256`）PNG 帧压缩 ICO。
   - 验收硬门槛：`size(optiscope_icon.png) + size(optiscope_icon.ico) < 153600` 字节（`< 150 KB`）。
2. **PyInstaller `--onedir`（`packaging/optiscope.spec`、`packaging/rthook_mcp_lazy_qt.py`）**：
   - 由 `--onefile` 迁移为 `--onedir`（`EXE(..., exclude_binaries=True)` + `COLLECT(..., name="OptiScope")`），产物输出至 `dist/OptiScope/OptiScope.exe` + `dist/OptiScope/_internal/`。
   - 注册自定义运行时钩子 `packaging/rthook_mcp_lazy_qt.py`，在 `--mcp` 启动分支跳过 PyInstaller 内置 `pyi_rth_pyside6` 的 `PySide6.QtCore` 预载，确保冻结态 `--mcp --smoke-test` 严格零 Qt/Matplotlib 加载。
   - 保留 `console=False` 与图标绑定，内嵌 `_internal/configs/app_config.yaml`、`_internal/assets/icons/*`、`_internal/bridge/dss_server.js` 及 `PySide6.QtSvg` / `fastmcp` / `mcp` 元数据。
3. **Inno Setup 6 安装包（`packaging/optiscope.iss`）**：
   - 输出 `dist/installer/OptiScope_Setup_v0.2.0.exe`（LZMA2 固实压缩 `Compression=lzma2/ultra64`，目标体积 `45–65 MB`）。
   - 默认安装路径 `C:\OptiScope`（无空格无中文，配置 `PrivilegesRequired=lowest` 与 `PrivilegesRequiredOverridesAllowed=dialog commandline`，支持非管理员免 UAC 静默安装及管理员覆盖），提供桌面快捷方式（可选）、开始菜单项、卸载项与 `AppId` 固定值以支持覆盖升级。
   - **配置保护铁律**：将默认 `configs\app_config.yaml` 安装到 `{app}\configs\app_config.yaml` 并加 **`Flags: onlyifdoesntexist uninsneveruninstall`**（升级覆盖绝不覆盖用户已改的 `app_config.yaml`！）；程序内 `_internal\configs\app_config.yaml` 随版本更新作为兜底。
   - 支持 `/SILENT /CLOSEAPPLICATIONS /RESTARTAPPLICATIONS` 静默升级与自动重启。
4. **一键构建脚本（`packaging/build_exe.py`）**：
   - 默认构建 `--onedir` 目录版；新增 `--installer` 开关调用 `ISCC.exe` 编译 `packaging/optiscope.iss` 并自动生成 `dist/installer/latest.json`（含精确版本号、文件名、GitHub Release 下载地址、精确 SHA-256 与字节数）。

---

## 8. 模块独占文件边界与团队分阶段派单计划

| 阶段 | 角色 | 独立子分支名 | 独占允许修改文件范围 | 验收对应 |
| --- | --- | --- | --- | --- |
| **阶段 0** | 架构主管 Arthur | `WXN-SQ/develop_optiScope_Ethan` | `docs/architecture/contract_v0.2.md`, `docs/requirements/REQ-20261226-002.md`, `pyproject.toml`, `configs/app_config.yaml` | 契约冻结基线 |
| **阶段 1A** | UI/UX 设计师 Maya | `WXN-SQ/optiscope-ui-spec-v02` | `docs/design/ui_spec_v0.2.md` | AC-04, AC-05, AC-06, AC-07 |
| **阶段 1B** | 数据引擎工程师 Owen | `WXN-SQ/optiscope-core-v02` | `core/version.py`, `core/__init__.py`, `core/errors.py`, `core/config.py`, `core/models.py`, `core/engine.py`, `core/plotters/step_plotter.py` | AC-03(懒加载), AC-05, AC-06 |
| **阶段 1C / 3** | 工具链专员 Victor | `WXN-SQ/optiscope-toolchain-v02` / `-fix` | `core/updater.py`, `assets/design/optiscope_icon_master.png`, `assets/icons/optiscope_icon.png`, `assets/icons/optiscope_icon.ico`, `packaging/generate_icons.py`, `packaging/optiscope.spec`, `packaging/rthook_mcp_lazy_qt.py`, `packaging/optiscope.iss`, `packaging/build_exe.py`（只读核验 `bridge/dss_client.py` 兼容 `--onedir`，必要时同步最小补丁） | AC-01, AC-02, AC-03 |
| **阶段 2** | 集成开发工程师 Liam | `WXN-SQ/optiscope-app-v02` | `agent/mcp_server.py`, `main.py`, `ui/**`, `docs/OptiScope_使用说明书.md` | AC-02(UI), AC-03, AC-04, AC-05, AC-06, AC-07, AC-08 |
| **阶段 3** | QA 工程师 Rachel | `WXN-SQ/optiscope-qa-v02` | `tests/**`（含本地 Mock HTTP 更新测试、干净 `FASTMCP_HOME` STDIO 握手实测、Inno Setup 实机构建与安装升级保配置验收） | AC-01 ~ AC-08 全量验收 |
