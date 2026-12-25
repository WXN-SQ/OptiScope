# OptiScope v1.0 架构设计与接口契约（FROZEN v1.0）

> **契约状态**：`FROZEN v1.0`（2026-12-25 经主人确认「按标准冻结」生效）
> **基线仓库与分支**：`OptiScope` / `WXN-SQ/develop_optiScope_Ethan`
> **变更纪律**：本契约冻结后为全团队唯一事实源；任何执行 Bot 不得私自变更模块边界、函数签名、字段名、JSON 协议、MCP 参数或错误码。如遇冲突必须先反馈软件架构主管Arthur 评估并升级版本号（`v1.1`）后方可变更。

---

## 一、已拍板冻结的核心基线决策

1. **阶跃响应指标默认计算口径（全部支持 `StepMetricsConfig` 配置覆盖）**：
   - 上升时间 $t_r$：默认 `10% → 90%`（相对阶跃幅值，支持线性插值）；
   - 调节时间 $t_s$：默认 `±2%` 稳态误差带（最后一次离开误差带后的横轴周期位置）；
   - 稳态值 $y_{\text{ss}}$：默认取末端 `10%` 样本均值（至少 1 点）；稳态误差 $e_{\text{ss}} = \text{ref}_{\text{final}} - y_{\text{ss}}$；
   - 超调量 $\sigma\%$：分母取阶跃幅值 $|\text{ref}_{\text{final}} - y_0|$，支持正向/负向阶跃；阶跃幅值 $\le 10^{-12}$ 时返回 `None` 并附可读 `warning`；
   - 相同 `ref` 合并容差：默认 `atol = 1e-6`（长度一致且逐点差值 $\le 10^{-6}$ 即合并为同一条参考线）；
   - 有效行数 `X`：未显式指定时读取全部有效行并校验正偶数；若首行符合 TI CCS 6 段头格式则解析第 5 字段十六进制长度（如 `7d0 -> 2000`），与实际有效行数不一致时返回非阻断 `warning`；
   - 默认图例名：去扩展名文件名（同批同名冲突时自动追加 `#2`、`#3` 区分）。
2. **UI 技术栈与窗口基线**：
   - 桌面框架：**`PySide6 + pyqtgraph`**（交互波形、缩放/平移/十字光标）+ **`matplotlib (Agg)`**（无头高清 PNG/SVG 导出，UI 与 MCP 共用）；
   - 窗口基线：目标分辨率 `1920×1080`、最小窗口 `1280×720`、启用 Qt 高 DPI 缩放、桌面键鼠优先、单屏推荐对比曲线上限 `12` 条；
   - 视觉风格：Apple 极简高洁层级 + 蓝白主题（主操作蓝 `#0753A2`、深色标题 `#092C62`、选中背景 `#DEF5FB`、主画布 `#FFFFFF`、辅助面板 `#F5F7FA`），唯一图标母版 `assets/icons/optiscope_icon.png`（SHA256 前 8 位 `0182CE22`）。
3. **运行环境与无硬件闭环策略**：
   - 目标运行时：**Python `>= 3.12`**（依赖见 `pyproject.toml`）；
   - 硬件联调：无真实 TI CCS/DSP 硬件时，统一通过 `bridge/mock_dss.py` 跑通全链路自动化验收；真实 `bridge/dss_server.js` 严格按 TI DSS (Rhino) 标准 API 与本契约 JSON Lines 协议实现并通过协议单测。
4. **样例夹具策略**：
   - 在主人补充真实 `Kp~0.5_Ki~0.1_Kd~0.08.dat` 原件前，先由 QA 依据需求单特征（首行 `1651 9 4030d84 0 7d0 5` + 1000 点 `ref=46286.0` + 1000 点 `fdk` 从 `39112.0` 响应至 `46286.0` 附近）合成标准仿真夹具并构造多组变体样本。

---

## 二、目录结构、模块依赖与并行文件所有权

```text
OptiScope/
├── pyproject.toml                           # [阶段0 架构冻结] Python >=3.12 依赖与 pytest/ruff 配置
├── main.py                                  # [阶段2 Liam] 桌面应用启动入口
├── assets/icons/
│   ├── optiscope_icon.png                   # [阶段0 架构冻结] 官方 2000x2000 透明 PNG 母版
│   └── optiscope_icon.ico                   # [阶段2 Liam] 多尺寸 Windows 图标（16/32/48/64/128/256px）
├── configs/
│   └── app_config.yaml                      # [阶段0 架构冻结] 外置功能开关、解析/指标默认值与 DSS 安全护栏
├── docs/
│   ├── architecture/contract_v1.0.md        # [阶段0 架构冻结] 本冻结契约
│   ├── design/ui_spec_v1.0.md               # [阶段0 Maya] UI/UX 视觉与交互规范
│   └── templates/optiscope_requirement_template.md
├── core/                                    # [阶段1 Owen 独占] 纯引擎层，零 UI/DSS/MCP 依赖
│   ├── __init__.py
│   ├── errors.py                            # ErrorCode 枚举与 OptiScopeError
│   ├── models.py                            # 冻结版数据模型
│   ├── config.py                            # 加载并校验 configs/app_config.yaml
│   ├── registry.py                          # 插件注册表：@register_parser / @register_analyzer
│   ├── engine.py                            # core_engine 稳定门面函数
│   ├── parsers/
│   │   ├── __init__.py
│   │   ├── base.py
│   │   └── ti_step_dat_parser.py
│   ├── analyzers/
│   │   ├── __init__.py
│   │   ├── base.py
│   │   └── step_metrics.py
│   └── plotters/
│       ├── __init__.py
│       └── step_plotter.py                  # matplotlib(Agg) 无头 PNG/SVG 导出
├── bridge/                                  # [硬件桥接层] 零 core/ui/agent 依赖，便于与 core 完全并行
│   ├── __init__.py                          # [阶段1 Victor 独占]
│   ├── base_bridge.py                       # [阶段1 Victor 独占] BridgeError/错误码常量/模型/BaseTargetBridge/安全护栏
│   ├── dss_client.py                        # [阶段1 Victor 独占] Python 常驻子进程管理与 JSON Lines 客户端
│   ├── dss_server.js                        # [阶段1 Victor 独占] TI DSS (Rhino/JavaScript) 守护脚本
│   ├── factory.py                           # [阶段1 Victor 独占] 按配置创建 mock/dss（对 mock_dss 延迟导入）
│   └── mock_dss.py                          # [阶段1 Rachel 独占] 无硬件 Mock 模拟器（与 BaseTargetBridge 完全同构）
├── agent/                                   # [阶段2 Liam 独占]
│   ├── __init__.py
│   └── mcp_server.py                        # fastmcp 服务（暴露 7 个标准 Tool）
├── ui/                                      # [阶段2 Liam 独占] 严禁写解析/算法逻辑
│   ├── __init__.py
│   ├── theme.py                             # 对齐 ui_spec_v1.0.md 的蓝白极简 Token 与 QSS
│   ├── main_window.py                       # 仅装配 widgets、加载图标与绑定信号
│   └── widgets/
│       ├── __init__.py
│       ├── file_config_panel.py
│       ├── curve_list_panel.py
│       ├── waveform_canvas.py
│       ├── metrics_table_panel.py
│       ├── dss_control_panel.py
│       └── status_log_bar.py
└── tests/                                   # [阶段1 & 阶段3 Rachel 独占]
    ├── fixtures/                            # 标准阶跃 .dat 合成夹具与异常样本生成器
    ├── unit/                                # core 契约单测
    ├── bridge/                              # JSON Lines 协议、mock_dss 与安全护栏测试
    └── integration/                         # MCP Tool 端到端测试与 UI 关键信号/状态验收测试
```

### 模块依赖红线（Code Review 强制验收）
1. `core/` 仅依赖 Python 标准库、`numpy`、`matplotlib`、`PyYAML`；**严禁**导入 `PySide6`、`pyqtgraph`、`fastmcp`、`bridge`、`ui`、`agent`。
2. `bridge/` 仅依赖 Python 标准库（及可选 `PyYAML`）；**严禁**导入 `core`、`ui`、`agent`、`matplotlib`、`PySide6`、`fastmcp`，确保与 `core/` 零耦合完全并行开发。
3. `agent/mcp_server.py` 仅调用 `core/engine.py` 与 `bridge/factory.py`，**严禁**导入 `ui/`。
4. `ui/` 仅调用 `core/engine.py` 与 `bridge/factory.py`，**严禁**在 Widget 中编写数据解析、阶跃算法或直接操作 `dss_server.js`。
5. 各执行 Bot **严禁**修改自己文件所有权范围以外的文件（`pyproject.toml`、`configs/app_config.yaml`、`docs/architecture/contract_v1.0.md` 均由架构主管冻结维护）。

---

## 三、统一错误码契约（全模块字符串常量完全一致）

`core/errors.py`（`OptiScopeError`）与 `bridge/base_bridge.py`（`BridgeError`）以及 `agent/mcp_server.py`、`bridge/dss_server.js` 必须使用以下精确错误码字符串，并支持 `to_dict() -> {"code": str, "message": str, "details": dict, "recoverable": bool}`：

| 域 | 精确错误码字符串 | 触发条件 |
| --- | --- | --- |
| Core 解析 | `ERR_FILE_NOT_FOUND` | 输入文件不存在或不可读 |
| Core 解析 | `ERR_FILE_EMPTY` | 文件为空或跳过首行后无有效数据 |
| Core 解析 | `ERR_INVALID_NUMERIC` | 存在无法解析为有限浮点数的内容（如关闭首行忽略后首行非数字） |
| Core 解析 | `ERR_ODD_SAMPLE_COUNT` | 有效数据总行数为奇数，无法均分为 `ref` 与 `fdk` |
| Core 解析 | `ERR_SAMPLE_COUNT_MISMATCH` | 显式指定的 `total_samples (X)` 非正偶数，或超过实际有效行数 |
| Core 解析 | `ERR_INVALID_CHANNEL_ORDER` | `channel_order` 非 `"ref_then_fdk"` / `"fdk_then_ref"` |
| Core 解析 | `ERR_UNSUPPORTED_FORMAT` | 文件扩展名或指定解析器未在注册表注册 |
| Core 分析/绘图 | `ERR_INSUFFICIENT_SAMPLES` | 单通道有效点数 `< 2` |
| Core 分析/绘图 | `ERR_NO_VISIBLE_CURVES` | 导出图片时没有任何可见 `ref` 或 `fdk` 曲线 |
| Core 分析/绘图 | `ERR_EXPORT_FAILED` | 输出格式非 `png`/`svg` 或写入失败 |
| Bridge 桥接 | `ERR_BRIDGE_DISABLED` | `configs/app_config.yaml` 中 `features.enable_dss_bridge=false` |
| Bridge 桥接 | `ERR_BRIDGE_NOT_CONNECTED` | 未连接目标板即执行 `read`/`write` |
| Bridge 桥接 | `ERR_BRIDGE_CONNECT_FAILED` | DSS 进程启动失败、`.ccxml` 无效或目标核连接失败 |
| Bridge 桥接 | `ERR_BRIDGE_TIMEOUT` | 请求超过 `timeout_ms` 未收到匹配响应 |
| Bridge 桥接 | `ERR_BRIDGE_PROCESS_EXITED` | 常驻 `dss_server.js` 进程意外退出 |
| Bridge 桥接 | `ERR_BRIDGE_PROTOCOL_ERROR` | JSON 帧非法、缺必需字段或响应 `id` 不匹配 |
| Bridge 桥接 | `ERR_SYMBOL_NOT_FOUND` | 目标符号不存在 |
| Bridge 桥接 | `ERR_TYPE_MISMATCH` | 写入值非有限数值（`bool`/`str`/`NaN`/`Inf`）或与符号类型不兼容 |
| Bridge 桥接 | `ERR_VALUE_OUT_OF_RANGE` | 写入值超出 `[min_value, max_value]` 安全上下限 |
| Bridge 桥接 | `ERR_SYMBOL_READ_ONLY` | 目标符号不在可写白名单中或标记为只读 |
| MCP 安全 | `ERR_WRITE_CONFIRMATION_REQUIRED` | MCP 调用 `ccs_write_symbol` 未显式传 `confirm_write=True` |

---

## 四、`core_engine` 冻结接口契约（`core/`）

### 1. 数据模型（`core/models.py`）

```python
ChannelOrder = Literal["ref_then_fdk", "fdk_then_ref"]
ExportFormat = Literal["png", "svg"]

@dataclass(frozen=True)
class StepParseConfig:
    skip_header: bool = True
    total_samples: int | None = None
    channel_order: ChannelOrder = "ref_then_fdk"
    parser_name: str = "ti_step_dat"

@dataclass(frozen=True)
class StepMetricsConfig:
    rise_low_ratio: float = 0.10
    rise_high_ratio: float = 0.90
    settling_band_ratio: float = 0.02
    steady_window_ratio: float = 0.10
    ref_match_atol: float = 1e-6

@dataclass(frozen=True)
class AxisConfig:
    x_label: str = "周期"
    x_unit: str = ""
    y_label: str = "幅值"
    y_unit: str = ""

@dataclass(frozen=True)
class ParsedStepData:
    series_id: str
    file_path: str
    default_name: str
    header_raw: str | None
    header_declared_samples: int | None
    sample_count_total: int
    sample_count_per_channel: int
    x_axis: list[float]
    ref: list[float]
    fdk: list[float]
    warnings: list[str]

@dataclass(frozen=True)
class MergedRefGroup:
    ref_group_id: str
    label: str
    values: list[float]
    x_axis: list[float]
    member_series_ids: list[str]

@dataclass(frozen=True)
class StepMetricsResult:
    series_id: str
    display_name: str
    initial_value: float
    ref_final: float
    steady_state_value: float
    steady_state_error: float
    peak_value: float
    peak_time: float
    overshoot_percent: float | None
    rise_time: float | None
    settling_time: float | None
    warnings: list[str]

@dataclass(frozen=True)
class StepAnalysisBundle:
    series: list[ParsedStepData]
    merged_refs: list[MergedRefGroup]
    metrics: list[StepMetricsResult]
    parse_config: StepParseConfig
    metrics_config: StepMetricsConfig
    warnings: list[str]

@dataclass(frozen=True)
class PlotExportConfig:
    output_path: str
    format: ExportFormat = "png"
    dpi: int = 300
    width_in: float = 10.0
    height_in: float = 6.0
    title: str | None = None
    axis: AxisConfig = field(default_factory=AxisConfig)
    show_grid: bool = True
    show_legend: bool = True

@dataclass(frozen=True)
class PlotExportResult:
    output_path: str
    format: ExportFormat
    width_px: int
    height_px: int
    visible_series_ids: list[str]
    visible_ref_group_ids: list[str]
```

### 2. 注册表与抽象基类（`core/registry.py`, `core/parsers/base.py`, `core/analyzers/base.py`）

```python
class BaseParser(ABC):
    name: str
    extensions: tuple[str, ...]
    @abstractmethod
    def parse(self, file_path: str, config: StepParseConfig, series_id: str) -> ParsedStepData: ...

class BaseAnalyzer(ABC):
    name: str
    @abstractmethod
    def analyze(self, data: ParsedStepData, config: StepMetricsConfig, display_name: str | None = None) -> StepMetricsResult: ...

def register_parser(name: str) -> Callable[[type[BaseParser]], type[BaseParser]]: ...
def register_analyzer(name: str) -> Callable[[type[BaseAnalyzer]], type[BaseAnalyzer]]: ...
def get_parser(name: str) -> BaseParser: ...
def get_analyzer(name: str) -> BaseAnalyzer: ...
def list_parsers() -> list[str]: ...
def list_analyzers() -> list[str]: ...
```

### 3. `core_engine` 门面函数签名（`core/engine.py`）

```python
def inspect_data_file(
    file_path: str,
    parse_config: StepParseConfig | None = None,
) -> dict[str, Any]: ...

def parse_step_file(
    file_path: str,
    parse_config: StepParseConfig | None = None,
    series_id: str | None = None,
) -> ParsedStepData: ...

def deduplicate_refs(
    series_list: Sequence[ParsedStepData],
    atol: float = 1e-6,
) -> list[MergedRefGroup]: ...

def compute_step_metrics(
    data: ParsedStepData,
    metrics_config: StepMetricsConfig | None = None,
    display_name: str | None = None,
) -> StepMetricsResult: ...

def analyze_step_files(
    file_paths: Sequence[str],
    parse_config: StepParseConfig | None = None,
    metrics_config: StepMetricsConfig | None = None,
    display_names: Mapping[str, str] | None = None,
) -> StepAnalysisBundle: ...

def export_step_plot(
    bundle: StepAnalysisBundle,
    export_config: PlotExportConfig,
    visibility_map: Mapping[str, bool] | None = None,
    ref_visibility_map: Mapping[str, bool] | None = None,
    display_names: Mapping[str, str] | None = None,
    color_map: Mapping[str, str] | None = None,
) -> PlotExportResult: ...
```

### 4. 配置加载函数签名（`core/config.py`）
```python
def load_app_config(config_path: str | Path | None = None) -> dict[str, Any]: ...
```

---

## 五、硬件桥接与 Python ↔ `dss_server.js` JSON 协议契约（`bridge/`）

### 1. `bridge/base_bridge.py` 冻结签名

```python
class BridgeError(Exception):
    code: str
    message: str
    details: dict[str, Any]
    recoverable: bool
    def to_dict(self) -> dict[str, Any]: ...

@dataclass(frozen=True)
class SymbolLimitSpec:
    symbol: str
    value_type: Literal["int", "float"]
    min_value: float | None = None
    max_value: float | None = None
    writable: bool = True
    unit: str = ""
    description: str = ""

@dataclass(frozen=True)
class BridgeStatus:
    connected: bool
    mode: Literal["dss", "mock"]
    target_cpu: str | None = None
    ccxml_path: str | None = None
    engine_version: str | None = None
    uptime_ms: int = 0

@dataclass(frozen=True)
class SymbolReadResult:
    symbol: str
    value: int | float
    value_type: Literal["int", "float"]
    timestamp_iso: str

@dataclass(frozen=True)
class SymbolWriteResult:
    symbol: str
    previous_value: int | float
    written_value: int | float
    readback_value: int | float | None
    verified: bool
    timestamp_iso: str

class BaseTargetBridge(ABC):
    @abstractmethod
    def connect(self, ccxml_path: str | None = None, target_cpu: str | None = None, timeout_ms: int = 15000) -> BridgeStatus: ...
    @abstractmethod
    def disconnect(self) -> BridgeStatus: ...
    @abstractmethod
    def status(self) -> BridgeStatus: ...
    @abstractmethod
    def read_symbol(self, symbol: str, timeout_ms: int = 5000) -> SymbolReadResult: ...
    @abstractmethod
    def write_symbol(self, symbol: str, value: int | float, verify_readback: bool = True, timeout_ms: int = 5000) -> SymbolWriteResult: ...
    @abstractmethod
    def list_writable_symbols(self) -> list[SymbolLimitSpec]: ...

def validate_write_guard(
    symbol: str,
    value: Any,
    symbol_specs: Mapping[str, SymbolLimitSpec],
) -> int | float: ...
```

### 2. 工厂函数签名（`bridge/factory.py`）
```python
def create_bridge(config: Mapping[str, Any]) -> BaseTargetBridge: ...
```
- 当 `config["features"]["enable_dss_bridge"]` 为 `False` 时，禁止执行连接/读写（按调用时机抛出 `BridgeError("ERR_BRIDGE_DISABLED", ...)` 或返回受限包装，UI 隐藏/禁用调参面板）；
- 当 `bridge_mode == "mock"` 时延迟导入 `bridge.mock_dss.MockDSSBridge` 并实例化；当 `bridge_mode == "dss"` 时实例化 `bridge.dss_client.DSSClientBridge`。

### 3. Python ↔ `dss_server.js` JSON Lines 协议（UTF-8 over `stdin`/`stdout`）
- 单行 JSON + `\n` 分隔；`dss_server.js` 仅向 `stdout` 输出合法协议 JSON 行，所有诊断日志写 `stderr`。
- Request：`{"protocol_version": "1.0", "id": "<uuid>", "cmd": "ping|connect|status|read|write|disconnect|shutdown", "params": {...}}`
- Response 成功：`{"protocol_version": "1.0", "id": "<uuid>", "ok": true, "data": {...}, "error": null}`
- Response 失败：`{"protocol_version": "1.0", "id": "<uuid>", "ok": false, "data": null, "error": {"code": "ERR_...", "message": "...", "details": {...}}}`
- `read` 成功 `data`：`{"symbol": str, "value": number, "value_type": "int"|"float"}`
- `write` 成功 `data`：`{"symbol": str, "previous_value": number, "written_value": number, "readback_value": number|null, "verified": bool}`

---

## 六、MCP Tool 冻结契约（`agent/mcp_server.py`，基于 `fastmcp`）

所有 7 个 Tool 均返回统一字典包络：`{"ok": bool, "data": dict | None, "error": {"code": str, "message": str, "details": dict} | None, "warnings": list[str]}`。

1. `inspect_data_file(file_path: str, skip_header: bool = True, total_samples: int | None = None, channel_order: str = "ref_then_fdk") -> dict`
2. `analyze_step_response(file_paths: list[str], skip_header: bool = True, total_samples: int | None = None, channel_order: str = "ref_then_fdk", rise_low_ratio: float = 0.10, rise_high_ratio: float = 0.90, settling_band_ratio: float = 0.02, steady_window_ratio: float = 0.10, ref_match_atol: float = 1e-6) -> dict`
3. `plot_and_export(file_paths: list[str], output_path: str, format: str = "png", dpi: int = 300, skip_header: bool = True, total_samples: int | None = None, channel_order: str = "ref_then_fdk", display_names: dict[str, str] | None = None, hidden_series: list[str] | None = None, x_label: str = "周期", x_unit: str = "", y_label: str = "幅值", y_unit: str = "", title: str | None = None) -> dict`
4. `ccs_connect(ccxml_path: str | None = None, target_cpu: str | None = None) -> dict`
5. `ccs_status() -> dict`
6. `ccs_read_symbol(symbol: str) -> dict`
7. `ccs_write_symbol(symbol: str, value: float, confirm_write: bool = False) -> dict`（未传 `confirm_write=True` 时必须返回 `ERR_WRITE_CONFIRMATION_REQUIRED`，严禁写入）
