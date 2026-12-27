# OptiScope v0.2.0 软件使用说明书

> **适用版本**：OptiScope v0.2.0
> **适用平台**：Windows 10/11 x64（标准安装包 `OptiScope_Setup_v0.2.0.exe` / `--onedir` 目录版，或 Python `>= 3.12` 源码环境）

---

## 一、安装部署、远程自动更新与配置优先级

### 1.1 两种运行与安装方式

1. **标准 Windows 安装包（推荐）**：
   - 安装包产物：`OptiScope_Setup_v0.2.0.exe`（基于 PyInstaller `--onedir` + Inno Setup 6 LZMA2 固实压缩）。
   - 默认安装目录：`C:\OptiScope`（无空格、无中文，亦支持自定义目录与用户级/管理员级平滑安装），主程序为 `C:\OptiScope\OptiScope.exe`，运行时依赖位于 `C:\OptiScope\_internal\`。
   - **升级保留用户配置**：覆盖安装或静默升级时，安装程序会自动保留用户已修改的 `{app}\configs\app_config.yaml`（`onlyifdoesntexist uninsneveruninstall`），不会覆盖你的本地 DSS/MCP/更新配置；`_internal\configs\app_config.yaml` 随新版本更新作为默认兜底。
   - 相较于旧版 `--onefile`，`--onedir` 无需每次启动向临时目录解压，冷启动与 MCP STDIO 握手速度显著提升。
2. **源码运行（开发 / 交互式调试）**：
   - 环境要求：Python `>= 3.12`。
   - 按需安装依赖（`pyproject.toml` 定义的可选依赖组为 `[ui]`、`[mcp]`、`[dev]`、`[all]`、`[packaging]`）：
     - 仅核心离线分析：`pip install .`
     - 含桌面界面：`pip install ".[ui]"`
     - 含 MCP 服务：`pip install ".[mcp]"`
     - 全量功能与打包：`pip install ".[all,packaging]"`

### 1.2 统一命令行参数（`OptiScope.exe` 与 `python main.py` 一致）

| 启动场景 | 命令示例 | 说明 |
| --- | --- | --- |
| 启动桌面 GUI | `OptiScope.exe` 或 `python main.py` | 默认进入三页应用壳；未知参数透传给 Qt |
| 指定配置文件启动桌面 | `OptiScope.exe --config D:\my\app_config.yaml` | 显式配置最高优先级 |
| 桌面模式自检 | `OptiScope.exe --smoke-test` | 校验窗口、主题、图标加载后退出（返回 `0`） |
| 启动 MCP（`stdio`，规范写法） | `OptiScope.exe --mcp --transport stdio` | 供豆包 / Cursor / Claude Desktop 等 MCP 宿主拉起（推荐） |
| 启动 MCP（`stdio`，兼容别名） | `OptiScope.exe --mcp --stdio` | 与 `--mcp --transport stdio` 等价 |
| 启动 MCP（HTTP / SSE） | `OptiScope.exe --mcp --transport streamable-http` | 启动无界面 HTTP MCP 服务（也支持 `--transport sse`） |
| MCP 模式自检 | `OptiScope.exe --mcp --smoke-test` | 校验 7 个工具、`version=0.2.0` 且未加载 `matplotlib`/`PySide6`（返回 `0`） |
| 源码独立 MCP 入口 | `python -m agent.mcp_server [--transport ...\|--stdio] [--config ...]` | 与 `python main.py --mcp` 等价 |

> **参数约束**：`--transport` 与 `--stdio` 只能与 `--mcp` 组合使用；若同时传入冲突参数（如 `--mcp --stdio --transport sse`）或在桌面模式传入 `--stdio`，返回退出码 `2`；运行期异常返回 `1`。

### 1.3 配置文件查找优先级（无需重新打包即可改配置）

`app_config.yaml` 必须包含 4 个顶层节：`features`、`step_analysis_defaults`、`dss`、`ui`；v0.2.0 新增可选顶层节 `updater`（缺省时自动补齐默认值，100% 兼容旧版保留下来的配置文件）。系统**不读取环境变量覆盖配置路径**，查找优先级如下：

1. **最高优先级**：命令行显式 `--config <路径>`（若文件不存在直接抛出 `FileNotFoundError`，不会回退）。
2. **`OptiScope.exe` 冻结态（`--onedir`）**（按序取首个存在的文件）：
   1. `<安装目录>\configs\app_config.yaml`（推荐修改此处，升级保留）
   2. `<安装目录>\app_config.yaml`
   3. `<安装目录>\_internal\configs\app_config.yaml`（随版本内置默认配置）
3. **源码态**：固定读取 `<仓库根目录>\configs\app_config.yaml`。

### 1.4 远程自动更新与 `latest.json`

OptiScope v0.2.0 内置纯 Python 轻量自动更新模块，默认托管于公开仓库 `https://github.com/WXN-SQ/OptiScope`：

```yaml
updater:
  enabled: true
  check_on_startup: true
  manifest_url: "https://github.com/WXN-SQ/OptiScope/releases/latest/download/latest.json"
  timeout_ms: 8000
  allow_insecure_http_localhost: true
```

- **启动静默检查**：开启 `enabled` 与 `check_on_startup` 时，启动后在后台线程异步检查版本清单；断网、超时或清单异常**绝不阻塞启动**，也不弹打扰框，仅记入会话日志。仅在检测到更高语义化版本时弹出更新对话框。
- **手动检查**：点击菜单栏「帮助(&H) → 检查更新…」（`Ctrl+Shift+U`）可随时手动检查；点击「帮助(&H) → 关于 OptiScope…」查看当前版本号 `0.2.0` 与仓库信息。
- **下载、强校验与静默升级**：
  - 仅允许 `https://` 地址（启用 `allow_insecure_http_localhost` 时放行 `127.0.0.1` / `localhost` / `::1` 本地联调）；
  - 流式下载至 `.part` 临时文件并同步计算 **SHA-256**，支持随时取消并清理 `.part`；
  - 若文件大小或 SHA-256 与 `latest.json` 不匹配，立即删除临时文件并中止，绝不拉起安装器；
  - 校验通过后，经用户点击「安装并重启」，以 `/SILENT /CLOSEAPPLICATIONS /RESTARTAPPLICATIONS` 启动安装程序，同时优雅断开 Bridge 并退出主程序完成覆盖升级。

---

## 二、重点一：MCP 服务接入与豆包 / Cursor 配置指南

OptiScope 内置基于 **FastMCP** 的 MCP Server（服务名 `OptiScope`，`serverInfo.version == "0.2.0"`），支持 AI Agent 直接完成 **阶跃波形解析 → 指标计算 → 出版级绘图导出** 以及 **TI CCS/DSS 在线读写调参**。

### 2.1 v0.2.0 STDIO 根治改进与快速自检

- 在导入 `fastmcp` 前无条件禁用框架自动更新检查与 ASCII Banner（`FASTMCP_CHECK_FOR_UPDATES=off`、`FASTMCP_SHOW_SERVER_BANNER=false`），并在 `server.run(...)` 显式传 `show_banner=False`，所有诊断日志严格走 `stderr`，保证 `stdio` 模式下 `stdout` 逐字节仅输出纯净 JSON-RPC 2.0 帧。
- 彻底实施冷启动懒加载：启动 MCP 与自检时不加载 `matplotlib`、`PySide6`、`pyqtgraph`，即使在隔离空 `FASTMCP_HOME` 环境中也能稳定快速握手。
- 接入客户端前，可在桌面端「MCP 服务与接入」页点击「运行本机 MCP 自检」，或在终端执行：

```powershell
C:\OptiScope\OptiScope.exe --mcp --smoke-test
```

预期输出：`OptiScope MCP smoke-test OK (version=0.2.0, tools=7)`。

### 2.2 豆包 / Cursor / Claude Desktop STDIO 接入配置

桌面端「MCP 服务与接入」页提供**一键复制豆包 JSON**与**一键复制 Cursor JSON**。标准配置模板如下（按本机实际安装路径调整）：

```json
{
  "mcpServers": {
    "optiscope": {
      "command": "C:\\OptiScope\\OptiScope.exe",
      "args": ["--mcp", "--transport", "stdio"]
    }
  }
}
```

- **指定外置配置时**：在 `args` 末尾追加 `"--config", "D:\\optiscope_work\\app_config.yaml"`。
- **豆包图形化表单逐项填写提示**：
  - 命令（Command）：`C:\OptiScope\OptiScope.exe`
  - 参数（Args）依次填入：`--mcp`、`--transport`、`stdio`（规范写法；CLI 同时兼容 `--mcp` + `--stdio` 别名）。
- **源码环境接入**：`command` 填 Python 3.12 解释器路径，`args` 填 `["C:\\path\\to\\OptiScope\\main.py", "--mcp", "--transport", "stdio"]`。
- **HTTP / SSE 模式**：`OptiScope.exe --mcp --transport streamable-http`（或 `--transport sse`）。因打包为 `console=False`，后台常驻需通过任务管理器或 `taskkill /T /F /PID <pid>` 停止；需终端 `Ctrl+C` 调试请使用源码态运行。

### 2.3 统一返回包络与 7 个冻结工具速查表

全部 7 个工具返回严格 JSON 安全（自动将 `NaN`/`Inf` 转为 `null`）的四字段字典：
- 成功：`{"ok": true, "data": { ... }, "error": null, "warnings": [...]}`
- 失败：`{"ok": false, "data": null, "error": {"code": "ERR_...", "message": "...", "details": {}}, "warnings": []}`

#### A. 离线阶跃数据解析、分析与导出（3 个工具）

| 工具名 | 必填参数 | 常用可选参数与默认值 | 返回 `data` 核心字段 |
| --- | --- | --- | --- |
| `inspect_data_file` | `file_path: str` | `skip_header=True`, `total_samples=None`, `channel_order="ref_then_fdk"` | `series_id`, `default_name`, `header_raw`, `header_declared_samples`, `sample_count_total`, `sample_count_per_channel`, `x_axis`, `ref`, `fdk`, `warnings`, `parser_name` |
| `analyze_step_response` | `file_paths: list[str]` | `skip_header=True`, `total_samples=None`, `channel_order="ref_then_fdk"`, `rise_low_ratio=0.10`, `rise_high_ratio=0.90`, `settling_band_ratio=0.02`, `steady_window_ratio=0.10`, `ref_match_atol=1e-6` | `series`, `merged_refs`, `metrics`, `warnings` |
| `plot_and_export` | `file_paths: list[str]`, `output_path: str` | `format="png"`（或 `"svg"`）, `dpi=300`, `skip_header=True`, `total_samples=None`, `channel_order="ref_then_fdk"`, `display_names=None`, `hidden_series=None`, `x_label="周期"`, `x_unit=""`, `y_label="幅值"`, `y_unit=""`, `title=None` | `output_path`, `format`, `width_px`, `height_px`, `visible_series_ids`, `visible_ref_group_ids` |

#### B. TI CCS / DSS 在线调参（4 个工具，需 `enable_dss_bridge: true`）

| 工具名 | 参数与默认值 | 行为与关键安全约束 | 返回 `data` 核心字段 |
| --- | --- | --- | --- |
| `ccs_status` | 无 | 查询桥接状态与可写白名单。即使 `enable_dss_bridge=false` 也不报错，返回 `enabled: false, connected: false, writable_symbols: []` | `connected`, `mode`, `target_cpu`, `ccxml_path`, `engine_version`, `uptime_ms`, `enabled`, `writable_symbols` |
| `ccs_connect` | `ccxml_path: str \| None = None`, `target_cpu: str \| None = None` | 连接目标核（留空回退 `dss` 配置）；超时取 `connect_timeout_ms` | `connected`, `mode`, `target_cpu`, `ccxml_path`, `engine_version`, `uptime_ms` |
| `ccs_read_symbol` | `symbol: str` | 读取目标中任意合法数值符号（不受写白名单限制） | `symbol`, `value`, `value_type`, `timestamp_iso`（UTC ISO-8601） |
| `ccs_write_symbol` | `symbol: str`, `value: int \| float`, `confirm_write: bool = False` | 仅允许写白名单符号；必须显式 `confirm_write=True`；严禁 `bool`/`NaN`/`Inf`；强制开启 `verify_readback=True` | `symbol`, `previous_value`, `written_value`, `readback_value`, `verified`, `timestamp_iso`（UTC ISO-8601） |

---

## 三、重点二：桌面端三页架构与 IDE 停靠交互指南

### 3.1 窗口标题、三大并列独立页面与状态胶囊

- 主窗口标题固定为 **`OptiScope`**。
- 左侧紧凑图标导航栏（可展开显示中文名）与 `QStackedWidget` 并列承载三大顶层独立页面（支持 `Ctrl+1` / `Ctrl+2` / `Ctrl+3` 与 `Ctrl+Tab` 切换，切页不丢数据、不断开 Bridge）：
  1. **阶跃响应分析页**：完整 IDE 停靠式波形分析工作区；
  2. **CCS / DSS 在线调试页**：无论 `enable_dss_bridge` 默认开或关均可切入查看生效配置路径与开启说明，开启后可连接 Mock 或真机执行安全读写与改参历史追溯；
  3. **MCP 服务与接入页**：展示开关状态、版本 `0.2.0`、7 个冻结工具清单、豆包/Cursor STDIO JSON 一键复制与本机 MCP 自检。
- **底部 28px 紧凑状态栏**：Bridge 与 MCP 状态胶囊均为可点击按钮（支持键盘焦点激活），点击直接跳转至对应独立页面；点击「会话日志」快速唤起日志面板。

### 3.2 阶跃页 IDE 级 5 面板停靠系统

阶跃响应分析页内嵌独立 `StepWorkspaceWindow`，5 个核心功能区全部以 `QDockWidget` 承载：**文件配置**、**曲线列表**、**波形画布**、**指标对比表**、**会话日志**（默认与指标表标签页合并）：

- **统一紧凑标题栏（`DockTitleBar`）**：左侧拖拽柄支持自由拖出悬浮、四边边缘吸附、嵌套拆分与拖至中心合并为标签页；右侧提供全 SVG 图标按钮与快捷键：
  - **折叠/展开**（`Ctrl+Alt+M`）：收起内容区仅保留标题栏；
  - **最大化/还原**（`Ctrl+Alt+Enter` 或双击标题栏）：停靠态临时隐藏同级面板最大化展示并完整还原，悬浮态支持窗口最大化/还原；
  - **浮动/停靠**（`Ctrl+Alt+F`）：在独立悬浮窗与停靠态间切换；
  - **关闭**（`Ctrl+Alt+W`）：仅隐藏面板，不清空数据或样式。
- **视图菜单与布局持久化**：「视图(&V)」菜单提供全部 5 个面板的勾选显隐、「恢复单面板 / 还原先前布局」与「重置默认布局」；使用 `layout v2` 持久化，重启时若检测到版本不兼容、全部隐藏或浮动窗口离屏将自动安全回退默认布局。
- **分辨率与高 DPI 适配**：默认最小窗口 `960×600`，启动按主屏 `availableGeometry()` 自动夹紧，兼顾 `1080p @ 150%` 零重叠；超小可用区（如 `1080p @ 200%`）自动进入受限屏幕降级态并记录非阻断告警。

### 3.3 曲线追加导入、删除与撤销

- **默认追加模式**：拖放 `.dat` / `.txt` 或点击「添加文件」（`Ctrl+O`）默认采用追加模式（`append=True`），调用递增 `series_id` 保留已有曲线、自定义名称、显隐与样式。
- **替换与清空**：点击文件区「更多」菜单或「文件(&F)」菜单可执行「替换全部…」（`append=False`，需确认）或「清空全部」。
- **单条与批量删除**：曲线列表支持行尾垃圾桶按钮单条删除、Ctrl/Shift 多选后点击工具栏删除按钮、按 `Delete` 键以及右键菜单删除；删除后自动重建 `ref` 去重分组与指标对比表，删空全部曲线进入空态不崩溃；单条删除提供 5 秒「撤销删除」恢复原曲线、名称与样式。

### 3.4 曲线全局/单线样式、指标显隐联动与图例三态折叠

- **更清晰的默认线宽**：响应曲线 `fdk` 默认 `2.4 px`（选中临时加粗至 `3.2 px`，不写回导出），参考曲线 `ref` 默认 `2.6 px`。
- **全局与单线样式调节**：
  - 点击工具栏或画布「全局曲线样式」按钮，可按作用域（全部 `fdk` / 全部 `ref` / 当前选中）批量调节线宽、线型（`solid` 实线 / `dash` 虚线 / `dot` 点线 / `dash_dot` 点划线）以及颜色（保留各自颜色 / 设为同一颜色 / 重置默认配色）；
  - 双击曲线列表中的样式摘要列或右键「编辑样式…」可独立修改单条曲线的颜色、线宽与线型，并**所见即所得**同步至画布与 PNG/SVG 导出。
- **指标对比表与曲线显隐同步**：勾选或取消勾选任意 `fdk` 曲线时，指标对比表实时过滤同步显示或隐藏对应行，并自动刷新冻结首列几何。
- **图例三态与折叠导出**：画布图例按钮按 **展开全部 → 折叠仅参考曲线（`ref`）→ 隐藏** 三态循环（折叠态无可见 `ref` 时自动隐藏空图例框）；导出对话框（`Ctrl+Shift+E`）提供「折叠图例（仅参考曲线）」复选框透传 `collapse_legend_to_ref`。

### 3.5 本机时区时间展示

- 底部会话日志与 CCS/DSS 改参历史表格的列头统一为**「时间」**，展示事件发生时的**本机时区 `HH:MM:SS`**，鼠标悬停时间戳单元格显示完整本地 ISO 时间含时区偏移（例如 `2026-12-27 19:30:00 +08:00`），复制日志/历史时亦输出完整本地时间戳。
- 底层 Bridge 与 MCP 协议字段 `timestamp_iso` 继续保持标准 UTC ISO-8601 不变。

---

## 四、TI CCS / DSS 硬件桥接要点与 `.dat` 数据口径

### 4.1 桥接运行机制与写入安全 5 道防线

- **运行引擎**：真机模式直接调用 TI CCS 自带 `dss.bat`（Mozilla Rhino ES5 / JVM）运行 `bridge/dss_server.js`，无需额外安装 Node.js；离线演练可将 `features.bridge_mode` 保持为 `"mock"` 并设 `enable_dss_bridge: true`。
- **5 道写入护栏**：① `enable_dss_bridge` 功能总闸；② `dss.writable_symbols` 白名单与只读隔离；③ 前置类型（拒绝 `bool`/`NaN`/`Inf`）与 `[min_value, max_value]` 区间校验；④ GUI 模态二次确认 / MCP 显式 `confirm_write=True` + 强制 `verify_readback=True`；⑤ 写超时严禁自动重放（须重连并先读取确认后再决策）。
- **真机边界提示**：内置 `bridge/dss_server.js` 的 `connect` 仅执行 `setConfig` → `openSession` → `target.connect()`，不自动加载 `.out` 符号表；如需现场定制，可在 `<安装目录>\bridge\dss_server.js` 或 `dss.server_script_path` 热覆盖。

### 4.2 `.dat` / `.txt` 格式与指标定义

- **格式**：UTF-8（兼容 BOM），每行 1 个有限浮点数；默认忽略首行 TI CCS 6 字段十六进制头；有效总行数 `X` 须为正偶数且每通道 ≥ 2 点（`X >= 4`），按 `channel_order`（`ref_then_fdk` 或 `fdk_then_ref`）切分，同批逐点差 `<= 1e-6` 的 `ref` 自动合并去重。
- **指标口径**（阶跃幅值 $A = r_{\text{final}} - y_0$）：稳态值 $y_{\text{ss}}$ 取末端 10% 样本均值；稳态误差 $e_{\text{ss}} = r_{\text{final}} - y_{\text{ss}}$；超调量自动适配正/负阶跃；上升时间取 $10\% \to 90\%$ 线性插值；调节时间取 $y_{\text{ss}} \pm 2\%|A|$ 稳态带最后一次离带后的下一个采样点。

---

## 五、全量 28 个错误码排障速查表

| # | 分类 | 错误码 | 中文短文案 | 推荐处理方式 |
| ---: | --- | --- | --- | --- |
| 1 | 文件与解析 | `ERR_FILE_NOT_FOUND` | 文件不存在或不可读 | 重新选择；检查路径、权限与 UTF-8 编码 |
| 2 | 文件与解析 | `ERR_FILE_EMPTY` | 文件中没有可用数据 | 检查文件内容或切换“忽略首行”后重导入 |
| 3 | 文件与解析 | `ERR_INVALID_NUMERIC` | 检测到非有限数值 | 检查报错行；首行为 TI 头时开启“忽略首行” |
| 4 | 文件与解析 | `ERR_ODD_SAMPLE_COUNT` | 有效行数必须为偶数 | 修正文件为偶数行或设置合法偶数 X |
| 5 | 文件与解析 | `ERR_SAMPLE_COUNT_MISMATCH` | X 必须为正偶数且不超过有效行数 | 改为自动或输入不超过实际行数的正偶数 |
| 6 | 文件与解析 | `ERR_INVALID_CHANNEL_ORDER` | 通道顺序无效 | 选 `ref → fdk` 或 `fdk → ref` |
| 7 | 文件与解析 | `ERR_UNSUPPORTED_FORMAT` | 不支持此文件格式 | 改选 `.dat`/`.txt` 或已注册解析器 |
| 8 | 分析与导出 | `ERR_INSUFFICIENT_SAMPLES` | 每通道至少需要 2 个点 | 提供至少 4 行有效数据后重导入 |
| 9 | 分析与导出 | `ERR_NO_VISIBLE_CURVES` | 请至少显示一条曲线 | 勾选至少一条 `ref` 或 `fdk` 曲线后重试 |
| 10 | 分析与导出 | `ERR_EXPORT_FAILED` | 导出失败 | 校验 PNG/SVG、正数线宽/DPI、路径与写权限 |
| 11 | CCS/DSS 桥接 | `ERR_BRIDGE_DISABLED` | Bridge 功能未启用 | 查看生效配置路径，外部启用后重启 |
| 12 | CCS/DSS 桥接 | `ERR_BRIDGE_NOT_CONNECTED` | 尚未连接目标 | 先连接目标再执行读写 |
| 13 | CCS/DSS 桥接 | `ERR_BRIDGE_CONNECT_FAILED` | 目标连接失败 | 检查 `dss.bat`、`.ccxml`、仿真器占用与目标核 |
| 14 | CCS/DSS 桥接 | `ERR_BRIDGE_TIMEOUT` | 请求超时 | 检查连接状态后重试；写超时须重连并先读回确认 |
| 15 | CCS/DSS 桥接 | `ERR_BRIDGE_PROCESS_EXITED` | DSS 进程已退出 | 查看日志排查原因，重新连接重启进程 |
| 16 | CCS/DSS 桥接 | `ERR_BRIDGE_PROTOCOL_ERROR` | Bridge 响应协议异常 | 断开重连并复制详情诊断 |
| 17 | 参数安全 | `ERR_SYMBOL_NOT_FOUND` | 未找到目标符号 | 核对变量名与目标 `.out` 符号表加载状态 |
| 18 | 参数安全 | `ERR_TYPE_MISMATCH` | 写入值类型不匹配 | 输入匹配 `int`/`float` 的有限数值（拒绝 `bool`） |
| 19 | 参数安全 | `ERR_VALUE_OUT_OF_RANGE` | 写入值超出安全范围 | 改为 `[min_value, max_value]` 区间内的值 |
| 20 | 参数安全 | `ERR_SYMBOL_READ_ONLY` | 该符号不可写 | 仅写入白名单允许符号，不提供绕过 |
| 21 | MCP 安全 | `ERR_WRITE_CONFIRMATION_REQUIRED` | 写入需要明确确认 | 人工确认后显式传 `confirm_write=True` |
| 22 | 远程更新 | `ERR_UPDATE_INVALID_URL` | 更新地址无效 | 核对 `updater.manifest_url` 须为 HTTPS（或允许本机 Mock HTTP） |
| 23 | 远程更新 | `ERR_UPDATE_CHECK_FAILED` | 检查更新失败 | 检查网络或代理后重试；不影响软件正常使用 |
| 24 | 远程更新 | `ERR_UPDATE_MANIFEST_INVALID` | 更新清单无效 | 核对远端 `latest.json` 格式与字段，稍后重试 |
| 25 | 远程更新 | `ERR_UPDATE_DOWNLOAD_FAILED` | 安装包下载失败 | 检查网络与磁盘空间后重新下载 |
| 26 | 远程更新 | `ERR_UPDATE_HASH_MISMATCH` | SHA-256 校验失败，安装已中止 | 临时文件已删除，请重新下载并核对发布哈希，绝不启动安装器 |
| 27 | 远程更新 | `ERR_UPDATE_CANCELLED` | 下载已取消 | 已清理临时 `.part` 文件，可关闭或重新下载 |
| 28 | 远程更新 | `ERR_UPDATE_LAUNCH_FAILED` | 无法启动安装器 | 重试启动、打开安装包所在位置手动安装或复制详情 |

---

## 六、源码打包与安装包构建参考

在已安装 Python `>= 3.12`、`pip install ".[all,packaging]"` 与 Inno Setup 6（`ISCC.exe`）的 Windows 环境中执行：

```powershell
# 仅构建 --onedir 目录版（输出 dist/OptiScope/）
python packaging/build_exe.py

# 构建 --onedir + Inno Setup 安装包 + latest.json（输出 dist/installer/）
python packaging/build_exe.py --installer
```
