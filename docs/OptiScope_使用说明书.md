# OptiScope v1.1 软件使用说明书（MCP 与 CCS/DSS 桥接重点版）

> **适用版本**：OptiScope v1.1（基线 `WXN-SQ/develop_optiScope_Ethan` @ `791656d`）
> **适用平台**：Windows 10/11 x64（单文件免安装版 `OptiScope.exe`，或 Python `>= 3.12` 源码环境）

---

## 一、快速部署、启动方式与配置优先级

### 1.1 两种运行方式

1. **单文件免安装版（推荐）**：
   - 本地构建产物位置：`dist/OptiScope.exe`（约 101.21 MB）。
   - 无需安装 Python 或任何第三方库，可单独复制到桌面或任意目录使用。
   - 首次冷启动需解压运行时至系统临时目录，耗时数秒属正常现象；未签名程序首次运行可能触发 Windows Defender SmartScreen 提示，放行即可。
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
| 启动桌面 GUI | `OptiScope.exe` 或 `python main.py` | 默认进入蓝白桌面端；未知参数透传给 Qt |
| 指定配置文件启动桌面 | `OptiScope.exe --config D:\my\app_config.yaml` | 显式配置最高优先级 |
| 桌面模式自检 | `OptiScope.exe --smoke-test` | 校验窗口/主题/图标加载后直接退出（返回 `0`） |
| 启动 MCP（`stdio`） | `OptiScope.exe --mcp --transport stdio` | 供 AI 客户端/IDE 管道拉起（推荐） |
| 启动 MCP（HTTP） | `OptiScope.exe --mcp --transport streamable-http` | 启动无界面 HTTP MCP 服务（也支持 `--transport sse`） |
| MCP 模式自检 | `OptiScope.exe --mcp --smoke-test` | 校验 7 个工具注册完整后直接退出（返回 `0`） |
| 源码独立 MCP 入口 | `python -m agent.mcp_server [--transport ...] [--config ...]` | 与 `python main.py --mcp` 等价 |

> **参数约束**：`--transport` 只能与 `--mcp` 组合使用；`--mcp` 模式不接受未知参数（非法用法返回退出码 `2`，运行异常返回 `1`）。

### 1.3 配置文件查找优先级（无需重新打包即可改配置）

`app_config.yaml` 必须包含 4 个顶层节：`features`、`step_analysis_defaults`、`dss`、`ui`（没有独立的 `mcp` 顶层节，`writable_symbols` 嵌套在 `dss` 下）。系统**不读取环境变量覆盖配置路径**，加载优先级如下：

1. **最高优先级**：命令行显式 `--config <路径>`（若文件不存在直接抛出 `FileNotFoundError`，不会回退）。
2. **单文件 `OptiScope.exe` 冻结态**（忽略当前工作目录 `cwd`，按序取首个存在的文件）：
   1. `<OptiScope.exe 所在目录>\configs\app_config.yaml`
   2. `<OptiScope.exe 所在目录>\app_config.yaml`
   3. EXE 打包内置默认配置（默认 `enable_dss_bridge: false`、`enable_mcp_server: true`、`bridge_mode: "mock"`）
3. **源码态**：固定读取 `<仓库根目录>\configs\app_config.yaml`。

---

## 二、重点一：MCP 服务接入与使用指南

OptiScope 内置基于 **FastMCP** 的 MCP Server（服务名 `OptiScope`），支持 AI Agent 直接完成 **阶跃波形解析 → 指标计算 → 出版级绘图导出** 以及 **TI CCS/DSS 在线读写调参**。

### 2.1 前置开关与自检

- 确认 `app_config.yaml` 中 `features.enable_mcp_server: true`（默认已开启；若设为 `false`，启动时向 `stderr` 打印禁用提示并退出码 `0`）。
- 接入 AI 客户端前，建议先执行一次快速自检：

```powershell
OptiScope.exe --mcp --smoke-test
```

预期输出：`OptiScope MCP smoke-test OK (tools=7)`。

### 2.2 AI 客户端 / IDE 接入配置示例

#### 方式 A：`stdio` 管道模式（推荐，适用于 Claude Desktop / Cursor / Codex / Orca 等 MCP 宿主）

以单文件 `OptiScope.exe` + 外置配置为例，在宿主 MCP 配置文件（如 `mcpServers` JSON）中添加（按本机实际路径调整）：

```json
{
  "mcpServers": {
    "optiscope": {
      "command": "C:\\path\\to\\OptiScope.exe",
      "args": [
        "--mcp",
        "--transport",
        "stdio",
        "--config",
        "D:\\optiscope_work\\app_config.yaml"
      ]
    }
  }
}
```

若使用源码环境，将 `command` 改为 Python 3.12 解释器路径，`args` 改为 `["C:\\path\\to\\OptiScope\\main.py", "--mcp", "--transport", "stdio", "--config", "D:\\optiscope_work\\app_config.yaml"]`。

- **生命周期优点**：`stdio` 模式下，当 AI 宿主关闭 `stdin` 管道时，OptiScope MCP 会感知 EOF 优雅退出，并自动执行 `service.close()` 断开底层 DSS 桥接、回收子进程。

#### 方式 B：`streamable-http` / `sse` 网络监听模式

```powershell
OptiScope.exe --mcp --transport streamable-http --config D:\optiscope_work\app_config.yaml
```

- **监听地址与端口说明**：`app_config.yaml` 和 CLI 均不提供 `host`/`port`/`path` 开关，监听地址与端口由 FastMCP 运行时默认值及 FastMCP 支持的环境变量控制。
- **Windows 无控制台进程关停注意**：`OptiScope.exe` 以无控制台窗口（`console=False`）打包，在 `streamable-http`/`sse` 模式下会常驻后台且无法通过终端 `Ctrl+C` 停止；关停时请使用任务管理器或 `taskkill /T /F /PID <pid>` 结束进程。若需在终端按 `Ctrl+C` 交互式调试 HTTP 模式，请改用源码态 `python main.py --mcp --transport streamable-http`。

### 2.3 统一返回包络与并发保护

- 全部 7 个工具均返回严格 JSON 安全（自动将 `NaN`/`Inf` 转为 `null`）的四字段字典：
  - 成功：`{"ok": true, "data": { ... }, "error": null, "warnings": [...]}`
  - 失败：`{"ok": false, "data": null, "error": {"code": "ERR_...", "message": "...", "details": {}}, "warnings": []}`
- 服务端内部使用可重入锁（`threading.RLock`）将所有桥接调用（`ccs_connect` / `ccs_status` / `ccs_read_symbol` / `ccs_write_symbol` / `close`）严格串行化，防止多请求并发读写错帧。

### 2.4 全部 7 个 MCP 工具速查表

#### A. 离线阶跃数据解析、分析与导出（3 个工具，不依赖 CCS 桥接）

| 工具名 | 必填参数 | 常用可选参数与默认值 | 返回 `data` 核心字段 |
| --- | --- | --- | --- |
| `inspect_data_file` | `file_path: str` | `skip_header=True`, `total_samples=None`, `channel_order="ref_then_fdk"` | `series_id`, `default_name`, `header_raw`, `header_declared_samples`, `sample_count_total`, `sample_count_per_channel`, `x_axis`, `ref`, `fdk`, `warnings`, `parser_name` |
| `analyze_step_response` | `file_paths: list[str]` | `skip_header=True`, `total_samples=None`, `channel_order="ref_then_fdk"`, `rise_low_ratio=0.10`, `rise_high_ratio=0.90`, `settling_band_ratio=0.02`, `steady_window_ratio=0.10`, `ref_match_atol=1e-6` | `series`, `merged_refs`（同批相同 `ref` 自动去重分组）, `metrics`（含 `initial_value`/`ref_final`/`steady_state_value`/`steady_state_error`/`peak_value`/`peak_time`/`overshoot_percent`/`rise_time`/`settling_time`）, `warnings` |
| `plot_and_export` | `file_paths: list[str]`, `output_path: str` | `format="png"`（或 `"svg"`）, `dpi=300`, `skip_header=True`, `total_samples=None`, `channel_order="ref_then_fdk"`, `display_names=None`, `hidden_series=None`, `x_label="周期"`, `x_unit=""`, `y_label="幅值"`, `y_unit=""`, `title=None` | `output_path`, `format`, `width_px`, `height_px`（默认 `10×6 in`，300 dpi 下 `3000×1800 px`）, `visible_series_ids`, `visible_ref_group_ids` |

- `display_names` 键支持按 `series_id`、原始路径或默认文件名匹配；`hidden_series` 支持隐藏 `fdk` 曲线或 `ref` 组（按 `ref_group_id` / `label`）。

#### B. TI CCS / DSS 在线调参（4 个工具，需 `enable_dss_bridge: true`）

| 工具名 | 参数与默认值 | 行为与关键安全约束 | 返回 `data` 核心字段 |
| --- | --- | --- | --- |
| `ccs_status` | 无 | 查询桥接状态与可写白名单。**即使 `enable_dss_bridge=false` 也不报错**，返回 `enabled: false, connected: false, writable_symbols: []` | `connected`, `mode` (`"mock"\|"dss"`), `target_cpu`, `ccxml_path`, `engine_version`, `uptime_ms`, `enabled`, `writable_symbols` |
| `ccs_connect` | `ccxml_path: str \| None = None`, `target_cpu: str \| None = None` | 连接目标核（参数留空时回退读取 `dss.ccxml_path` / `dss.target_cpu`）；超时取 `dss.connect_timeout_ms`（默认 15000 ms） | `connected`, `mode`, `target_cpu`, `ccxml_path`, `engine_version`, `uptime_ms` |
| `ccs_read_symbol` | `symbol: str` | 读取目标中**任意合法数值符号**（不受 `writable_symbols` 白名单限制）；超时取 `dss.timeout_ms`（默认 5000 ms） | `symbol`, `value`, `value_type` (`"int"\|"float"`), `timestamp_iso` |
| `ccs_write_symbol` | `symbol: str`, `value: int \| float`, `confirm_write: bool = False` | **仅允许写入白名单符号**；必须显式传 `confirm_write: true`（否则 `ERR_WRITE_CONFIRMATION_REQUIRED`）；严禁 `bool`/`NaN`/`Inf` 强转（返回 `ERR_TYPE_MISMATCH`）；强制开启读回校验 `verify_readback=True` | `symbol`, `previous_value`, `written_value`, `readback_value`, `verified`, `timestamp_iso` |

### 2.5 AI 闭环调参推荐调用流程

1. **检查能力**：调用 `ccs_status()`，确认 `enabled: true`、`mode`（`mock` 或 `dss`）以及允许修改的 `writable_symbols` 范围。
2. **建立连接**：调用 `ccs_connect()`（或显式传入 `ccxml_path`、`target_cpu`）。
3. **读取基准**：调用 `ccs_read_symbol(symbol="g_Kp")` 获取当前控制参数。
4. **二次确认写入**：由人工确认参数建议值后，调用：

```json
{
  "symbol": "g_Kp",
  "value": 1.25,
  "confirm_write": true
}
```

核对返回结果中 `verified: true` 与 `readback_value == 1.25`。

5. **离线波形复核**：在 CCS 中触发新一次阶跃响应并导出 `.dat` 后，调用 `analyze_step_response(file_paths=[旧文件, 新文件])` 对比超调量与调节时间变化，最后调用 `plot_and_export(...)` 生成对比图。

---

## 三、重点二：TI CCS / DSS 硬件桥接使用指南

### 3.1 底层运行机制（务必知悉）

- **运行引擎**：OptiScope 的真机桥接直接调用 **TI Code Composer Studio (CCS) 自带的 `dss.bat`（Mozilla Rhino ES5 / JVM 引擎）** 运行 `bridge/dss_server.js`，**不需要安装外部 Node.js**。
- **通信协议**：Python 端（`DSSClientBridge`）懒启动常驻子进程 `[<dss.bat>, <dss_server.js>]`，通过 UTF-8 `stdin`/`stdout` 单行 **JSON Lines（`protocol_version: "1.0"`）** 通信，并在连接前发送 `ping` 握手、读写间隔超过 `min(timeout_ms, 5000)` ms 时自动发 `ping` 心跳探测。
- **实际实现的 7 条底层指令**：`ping`、`connect`、`status`、`read`、`write`、`disconnect`、`shutdown`。**不包含**在线数组抓取（`capture_array`）指令——波形分析仍通过导入 CCS 导出的 `.dat`/`.txt` 文件完成。

### 3.2 第一步：无硬件 Mock 演练（强烈建议先跑通）

在未连接实物板卡前，可先用内置 `MockDSSBridge` 演练完整桌面端 + MCP 调参流程：

1. 在 `OptiScope.exe` 同目录下新建 `app_config.yaml`（可从仓库 `configs/app_config.yaml` 复制），将 `features.enable_dss_bridge` 改为 `true`，保持 `features.bridge_mode: "mock"`。
2. 重启桌面端（右侧将出现 **TI CCS / DSS 在线调参** 面板，显示 `MOCK` 徽章）或重启 MCP Server。
3. 内置默认模拟目标为 `MockDSP_C28xx`，预置符号与初值：`g_Kp = 0.5`、`g_Ki = 0.1`、`g_Kd = 0.08`（若你在 `writable_symbols` 新增自定义符号，Mock 会自动初始化为 `0` 或 `0.0`），全套白名单、上下限、类型、二次确认与读回校验与真机完全一致。

### 3.3 第二步：配置真实 TI CCS / DSP 桥接

复制仓库 `configs/app_config.yaml` 到 `OptiScope.exe` 同目录（或 `configs/app_config.yaml` 子目录，或通过 `--config` 指定），重点修改 `features` 与 `dss` 两节：

```yaml
features:
  enable_dss_bridge: true        # 开启 CCS/DSS 桥接
  enable_mcp_server: true        # 如需同时供 AI MCP 调用保持 true
  bridge_mode: "dss"             # 切换为真机 TI DSS 模式（离线演练用 "mock"）

step_analysis_defaults:
  skip_header: true
  total_samples: null
  channel_order: "ref_then_fdk"
  rise_low_ratio: 0.10
  rise_high_ratio: 0.90
  settling_band_ratio: 0.02
  steady_window_ratio: 0.10
  ref_match_atol: 1.0e-6
  x_label: "周期"
  x_unit: ""
  y_label: "幅值"
  y_unit: ""

dss:
  # 必填：指向本机 TI CCS 安装目录中的 dss.bat（建议用正斜杠或双反斜杠）
  dss_bat_path: "C:/ti/ccs1281/ccs/ccs_base/scripting/bin/dss.bat"
  # 默认目标配置文件 .ccxml（也可在 GUI 或 MCP ccs_connect 时动态传入覆盖）
  ccxml_path: "D:/ccs_workspace/my_target.ccxml"
  # 目标 CPU 名称（如 C28xx_CPU1；留空则自动用 ".*" 匹配首个默认核）
  target_cpu: "C28xx_CPU1"
  timeout_ms: 5000               # 单次 ping/status/read/write/disconnect 超时（ms，须 > 0）
  connect_timeout_ms: 15000      # connect 建链超时（ms，须 > 0）
  # 可写参数白名单：只有在此列出且 writable: true 的符号才允许写入
  writable_symbols:
    g_Kp:
      value_type: "float"        # 仅支持 "int" 或 "float"
      min_value: 0.0
      max_value: 100.0
      writable: true
      unit: ""
      description: "比例增益"
    g_Ki:
      value_type: "float"
      min_value: 0.0
      max_value: 100.0
      writable: true
      unit: ""
      description: "积分增益"
    g_Kd:
      value_type: "float"
      min_value: 0.0
      max_value: 100.0
      writable: true
      unit: ""
      description: "微分增益"

ui:
  theme: "optiscope_light_blue"
  icon_png_path: "assets/icons/optiscope_icon.png"
  icon_ico_path: "assets/icons/optiscope_icon.ico"
  target_resolution: [1920, 1080]
  min_window_size: [1280, 720]
  max_recommended_curves: 12
```

- **高级可选键**（`dss` 节下按需使用）：
  - `server_script_path`：显式指定自定义的 `dss_server.js` 路径。
  - 冻结态热覆盖优先级：`dss.server_script_path` > `<OptiScope.exe 同级>\bridge\dss_server.js` > EXE 内置脚本。

### 3.4 写入安全 5 道防线

1. **功能总闸**：`enable_dss_bridge: false` 时禁止任何连接/读/写（`ERR_BRIDGE_DISABLED`）。
2. **白名单与只读隔离**：`read` 可读取目标中任意合法数值符号（支持结构体成员名如 `ctrl.kp`）；`write` 仅放行 `dss.writable_symbols` 中登记且 `writable: true` 的符号，其余直接拦截为 `ERR_SYMBOL_READ_ONLY`。
3. **前置类型与区间校验**：写入指令发往 DSS 进程前，客户端先拦截 `bool`、非有限数（`NaN`/`Inf`）、向 `int` 符号写小数（`ERR_TYPE_MISMATCH`）以及越界值（`[min_value, max_value]` 闭区间，超限报 `ERR_VALUE_OUT_OF_RANGE`）。
4. **人工二次确认 + 自动读回校验**：GUI 点击写入强制弹出模态二次确认框；MCP 强制要求 `confirm_write=True`。双方均固定开启 `verify_readback=True`，写入完成后自动重新求值并比对目标值。
5. **写超时严禁自动重放**：若 `write` 触发 `ERR_BRIDGE_TIMEOUT` 或进程意外退出，客户端会立即终止子进程并在错误详情标记 `outcome_unknown: true`（`recoverable=False`），**绝不自动重试写操作**；恢复时须先重新连接并**先读取**当前符号值确认是否生效，再决定是否重新写入。

### 3.5 真机实板联调重要边界与注意事项（务必阅读）

1. **不自动加载 `.out` 符号表**：当前 v1.1 `bridge/dss_server.js` 的 `connect` 仅执行 `setConfig(ccxmlPath)` → `openSession(targetCpu 或 ".*")` → `target.connect()`，**不包含** `loadProgram(...)` 或 `symbol.load(...)`。若独立 `dss.bat` 启动的新 `DebugServer.1` 会话在真实目标上尚未加载符号上下文，读写可能返回 `ERR_SYMBOL_NOT_FOUND`。现场适配时无需重新打包 EXE，只需在 `OptiScope.exe` 同级放置定制的 `bridge\dss_server.js`（或配置 `dss.server_script_path`）即可热覆盖。
2. **仿真器独占**：独立运行的 `dss.bat` 会占用物理 JTAG 仿真器连接，请避免与另一个独立打开的 TI CCS GUI 同时争抢同一仿真器；关闭 OptiScope 桌面窗口或退出 MCP `stdio` 会话时会自动断开目标连接。
3. **实机验证状态说明**：目前离线解析/分析/导出、Mock 模拟、MCP 7 工具及隔离单文件 `OptiScope.exe` 均已完成自动化与实机验收；真实 TI CCS + 物理仿真器 + DSP 开发板实板联调需在目标硬件现场完成首次联调确认。

---

## 四、桌面端快速操作与 `.dat` 数据格式

### 4.1 六大面板与常用快捷键

- **布局**：左上 **文件导入与解析配置**、左下 **曲线列表与图例**、中上 **交互波形画布**、中下 **阶跃响应指标对比表**、右侧 **TI CCS / DSS 在线调参**（仅 `enable_dss_bridge: true` 时显示；窗口宽度 `<= 1360px` 时初始自动折叠）、底部 **状态与会话日志栏**。
- **常用快捷键**：
  - `Ctrl+O` 导入 `.dat`/`.txt`（亦支持直接拖放文件至左上拖放区）
  - `Ctrl+E` 导出白底科研出版级 PNG / SVG（默认 `10×6 in`、`300 DPI`，支持 72–1200 DPI）
  - `Ctrl+0` 或画布左键双击：重置视图；按住 `Space` + 拖动：临时平移；`Esc`：关闭十字光标
  - `Ctrl+T`：浅色蓝白（`optiscope_light_blue`）与深色蓝夜（`optiscope_dark_blue`）即时切换
  - `F2` 或慢双击曲线名：内联重命名 `fdk` 图例；`Space`：切换曲线显隐；指标表 `Ctrl+C`：复制 TSV 数据

### 4.2 支持的 `.dat` / `.txt` 格式与指标口径

- **文件结构**：UTF-8（兼容 BOM），每行 1 个有限浮点数；默认开启 `忽略首行`（自动识别 TI CCS 6 字段十六进制首行头如 `1651 9 4030d84 0 7d0 5`，第 5 字段为声明点数；与实际点数不一致仅告警不阻断）。
- **通道切分**：有效总行数 `X` 须为正偶数且每通道至少 2 点（即 `X >= 4`），按 `N = X / 2` 均分为前 `N` 点与后 `N` 点，按 `channel_order`（默认 `ref_then_fdk`）拆分，横轴自动生成 `0, 1, ..., N-1`；同批逐点误差 `<= 1e-6` 的相同 `ref` 自动合并去重。
- **核心指标定义**（记阶跃幅值 $A = r_{\text{final}} - y_0$）：
  - 稳态值 $y_{\text{ss}}$：取末端 10% 采样点均值（至少 1 点）；稳态误差 $e_{\text{ss}} = r_{\text{final}} - y_{\text{ss}}$（保留正负号）。
  - 超调量：自动适配正向/负向阶跃，相对 $|A|$ 计算百分比。
  - 上升时间：响应首次穿越 $10\% \to 90\%$ 阈值的线性插值时间差。
  - 调节时间：以**稳态值 $y_{\text{ss}}$ 为中心**、半宽 $0.02 \times |A|$（默认 $\pm 2\%$）的误差带，取最后一次越出带外的下一个采样时刻（末点仍在带外则返回空并告警）。

---

## 五、全量 21 个错误码排障速查表

| 分类 | 错误码 | 常见原因 | 推荐处理方式 |
| --- | --- | --- | --- |
| 文件与解析 | `ERR_FILE_NOT_FOUND` | 路径不存在、非普通文件、无权限或编码错误 | 核对路径、权限及 UTF-8 编码后重试 |
| 文件与解析 | `ERR_FILE_EMPTY` | 文件为空或跳过首行后无有效数据 | 检查文件内容或尝试关闭“忽略首行” |
| 文件与解析 | `ERR_INVALID_NUMERIC` | 存在非数字文本、`NaN`/`Inf` 或误读入头行 | 检查报错行号；首行为 TI 头时开启“忽略首行” |
| 文件与解析 | `ERR_ODD_SAMPLE_COUNT` | 未指定 `X` 时有效数据行数为奇数 | 修正文件为偶数行，或显式指定合法正偶数 `total_samples` |
| 文件与解析 | `ERR_SAMPLE_COUNT_MISMATCH` | `total_samples` 非正偶数或大于实际有效行数 | 改为自动模式或输入不超过实际行数的正偶数 |
| 文件与解析 | `ERR_INVALID_CHANNEL_ORDER` | `channel_order` 非 `ref_then_fdk`/`fdk_then_ref` | 修正为上述两个合法枚举值之一 |
| 文件与解析 | `ERR_UNSUPPORTED_FORMAT` | 文件扩展名非 `.dat`/`.txt` | 改用 `.dat` 或 `.txt` 格式文件 |
| 分析与导出 | `ERR_INSUFFICIENT_SAMPLES` | 单通道有效点数 `< 2` | 提供至少 4 行有效数据（每通道 ≥ 2 点） |
| 分析与导出 | `ERR_NO_VISIBLE_CURVES` | 导出时全部曲线均被隐藏 | 至少勾选/保留 1 条可见曲线后重试导出 |
| 分析与导出 | `ERR_EXPORT_FAILED` | 格式非 `png`/`svg`、DPI/尺寸非法或目录不可写 | 核对导出格式、正数 DPI 及输出目录写权限 |
| CCS/DSS 桥接 | `ERR_BRIDGE_DISABLED` | `features.enable_dss_bridge` 为 `false` | 修改外部 `app_config.yaml` 设为 `true` 后重启程序 |
| CCS/DSS 桥接 | `ERR_BRIDGE_NOT_CONNECTED` | 未连接目标（或子进程已退出）即读写 | 先调用连接（`ccs_connect` / GUI“连接目标”）再读写 |
| CCS/DSS 桥接 | `ERR_BRIDGE_CONNECT_FAILED` | `dss.bat` / `.ccxml` / 脚本路径无效、仿真器被占用或 CPU 名不匹配 | 核对 `dss_bat_path`、`.ccxml`、关闭冲突 CCS 占用并检查 `target_cpu` |
| CCS/DSS 桥接 | `ERR_BRIDGE_TIMEOUT` | 超过 `timeout_ms` / `connect_timeout_ms` 无响应 | 检查链路/目标核状态；**写超时后须重连并先读回确认，切勿盲目重写** |
| CCS/DSS 桥接 | `ERR_BRIDGE_PROCESS_EXITED` | `dss_server.js` 常驻进程意外退出或管道中断 | 查看日志 `stderr_tail` 排查原因，重新连接重启进程 |
| CCS/DSS 桥接 | `ERR_BRIDGE_PROTOCOL_ERROR` | JSON Lines 帧格式、版本号、ID 或回显异常 | 断开重连，保留日志详情排查自定义 `dss_server.js` 输出 |
| 参数安全 | `ERR_SYMBOL_NOT_FOUND` | 符号名语法非法或目标会话找不到该符号 | 核对变量拼写及目标工程 `.out` 符号表加载状态 |
| 参数安全 | `ERR_TYPE_MISMATCH` | 写入 `bool`/非有限数，或向 `int` 符号写入小数 | 传入符合目标 `int`/`float` 类型的有限数值 |
| 参数安全 | `ERR_VALUE_OUT_OF_RANGE` | 写入值超出 `[min_value, max_value]` | 调整为配置安全区间内的数值 |
| 参数安全 | `ERR_SYMBOL_READ_ONLY` | 符号不在 `dss.writable_symbols` 白名单或 `writable: false` | 仅写入白名单允许的参数；如需新增请先评审修改配置 |
| MCP 安全 | `ERR_WRITE_CONFIRMATION_REQUIRED` | MCP `ccs_write_symbol` 未显式传 `confirm_write=True` | 经人工确认后传 `confirm_write: true` 重新调用 |

---

## 六、源码重新打包命令参考（如需自建 EXE）

在已安装 Python `>= 3.12` 与 `pip install ".[all,packaging]"` 的 Windows 环境中，在仓库根目录执行：

```powershell
python packaging/build_exe.py
```

默认输出至 `dist/OptiScope.exe`（可用 `--distpath` / `--workpath` 指定目录），脚本会自动核对依赖、打包 `packaging/optiscope.spec` 并打印产物路径、体积与 SHA-256。
