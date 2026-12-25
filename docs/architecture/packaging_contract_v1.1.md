# OptiScope v1.1 Windows 单文件合一打包架构与接口契约（FROZEN v1.1）

> **契约状态**：`FROZEN v1.1`（2026-12-25 经主人拍板确认生效）
> **基线仓库与分支**：`OptiScope` / `WXN-SQ/develop_optiScope_Ethan`（基于已推送提交 `ce11a7f`）
> **与 v1.0 契约关系**：100% 向后兼容 `docs/architecture/contract_v1.0.md` 的全部对外函数签名、数据模型、错误码、JSON Lines 协议、MCP 7 Tool 契约及 `tests/integration/test_architecture_guards.py` 模块隔离红线；仅新增冻结态（PyInstaller `--onefile`）资源路径解析语义、单文件合一入口（桌面 GUI + `--mcp`）、可选 `--smoke-test` 自检参数及构建配置与规范。
> **变更纪律**：本契约冻结后为 v1.1 打包交付唯一事实源；任何执行 Bot 不得私自变更模块边界、函数签名、参数语义或文件所有权。遇冲突须先反馈软件架构主管Arthur 评估并升级版本号后方可变更。

---

## 一、已拍板核心决策与基线

1. **形态与功能范围**：**单文件合一 `OptiScope.exe`**（PyInstaller `--onefile`，`console=False` 无黑色控制台窗，内嵌官方多尺寸图标 `assets/icons/optiscope_icon.ico`）；
   - 直接双击或无 `--mcp` 参数启动：进入桌面 GUI；
   - 带 `--mcp [--transport stdio|sse|streamable-http] [--config <path>]` 参数启动：进入无头 FastMCP 服务。
2. **交付与发布方式**：验收通过后在**本地产出 `dist/OptiScope.exe`**（严禁提交进 Git 历史），并将全部打包适配与构建源码推送至 `WXN-SQ/develop_optiScope_Ethan`（**不发 GitHub Release**）。
3. **兼容基线**：
   - 目标平台：**Windows 10/11 64 位（x64）** 无 Python 环境；
   - 运行与构建环境：**Python `>= 3.12`**（对齐 `pyproject.toml`）；
   - 图标母版：`assets/icons/optiscope_icon.ico`（6 尺寸 `16/32/48/64/128/256px`）与 `assets/icons/optiscope_icon.png`（SHA256 前 8 位 `0182CE22`）；
   - 默认无硬件体验：内嵌默认 `configs/app_config.yaml`（`enable_dss_bridge: false`、`bridge_mode: "mock"`），脱离源码树双击即用，并支持通过 `--config <path>` 或同目录外置 `configs/app_config.yaml` / `app_config.yaml` 覆盖默认配置。

---

## 二、冻结合一入口与冻结态路径解析契约

### 1. `core/config.py`（签名不变，数据引擎工程师Owen 独占）
```python
def load_app_config(config_path: str | Path | None = None) -> dict[str, Any]: ...
```
- 解析优先级：
  1. 显式传入 `config_path`（如 CLI `--config <path>`）→ 直接读取该路径；
  2. 冻结态（`getattr(sys, "frozen", False)` 为真）→ 设 `exe_dir = Path(sys.executable).resolve().parent`、`meipass = Path(getattr(sys, "_MEIPASS", exe_dir))`，按序取首个存在的文件：
     - `exe_dir / "configs" / "app_config.yaml"`
     - `exe_dir / "app_config.yaml"`
     - `meipass / "configs" / "app_config.yaml"`（内嵌兜底）
  3. 非冻结源码态 → 保持既有 `Path(__file__).resolve().parents[1] / "configs" / "app_config.yaml"`。
- **依赖红线**：仅允许新增标准库 `sys`，严守 `core/` 纯层依赖约束。

### 2. `bridge/dss_client.py`（签名不变，工具链专员Victor 独占）
```python
class DSSClientBridge(BaseTargetBridge):
    def __init__(
        self,
        dss_bat_path: str = "",
        server_script_path: str | Path | None = None,
        ...
    ) -> None: ...
```
- 解析规则：
  1. 显式传入 `server_script_path` → 保持原值；
  2. `server_script_path is None` 且冻结态（`getattr(sys, "frozen", False)` 为真）→ 优先 `exe_dir / "bridge" / "dss_server.js"`，若不存在则兜底 `meipass / "bridge" / "dss_server.js"`；
  3. 非冻结源码态 → 保持 `Path(__file__).with_name("dss_server.js")`。
- **依赖红线**：仅使用标准库 `sys` 与 `Path`，**严禁**导入 `core/`、`ui/`、`agent/` 等非允许层。

### 3. `ui/theme.py`（签名不变，集成开发工程师Liam 独占）
```python
def resolve_icon_paths(
    config: Mapping[str, Any] | None = None,
    base_dir: Path | None = None,
) -> tuple[Path, Path]: ...
```
- 解析规则：
  1. `base_dir is not None` 或非冻结态 → 保持既有相对/绝对路径解析行为不变；
  2. `base_dir is None` 且冻结态（`getattr(sys, "frozen", False)` 为真）→ 对相对路径逐项检查：若 `exe_dir / rel` 存在则取之，否则回退 `meipass / rel`（绝对路径保持不变）。
- **依赖红线**：仅允许新增标准库 `sys`。

### 4. `main.py`（向后兼容增量，集成开发工程师Liam 独占）
保持既有 `WINDOWS_APP_USER_MODEL_ID`、`set_windows_app_user_model_id`、`build_application`、`main` 对外兼容，**强制遵守延迟导入**：
- **严禁在模块顶层无条件导入 `PySide6`、`ui.*` 或 `agent.*`**（确保 `--mcp` 模式不加载 Qt 图形栈，桌面模式不加载 FastMCP 栈，且不触发架构守卫问题）。
- **桌面模式设置**：在导入 `ui.main_window` 前设置 `os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")`。
- **CLI 参数与分流**：
  - 默认（无 `--mcp`）：启动桌面 GUI；支持 `--config <path>`、Qt 透传参数及可选 `--smoke-test`（完成配置加载、`build_application`、校验窗口可用与 `windowIcon` 非空后，不进入 `app.exec()` 直接输出简短自检信息并返回退出码 `0`；失败返回非 `0`）。
  - `--mcp`：进入 MCP 模式；支持 `--config <path>`、`--transport {stdio,sse,streamable-http}` 及可选 `--smoke-test`（完成配置加载并通过 `agent.mcp_server.create_mcp_server(config=config)` 验证 7 个标准 Tool 注册与资源关闭后直接返回退出码 `0`；失败返回非 `0`）。
- **Windows `console=False` 流保护**：
  - 在 `--mcp` 模式下，若 `sys.stderr is None` 则重定向至 `os.devnull`，防止 `uvicorn`/`logging` 报 `NoneType.isatty/write` 错误；
  - 若 `transport != "stdio"` 且 `sys.stdout is None`，同理兜底至 `os.devnull`；
  - 当父进程以管道注入 `stdin`/`stdout`（非 `None`）时保持原流不变，以支持 `stdio` JSON-RPC 通信。

---

## 三、PyInstaller 构建规范与仓库卫生

1. **`.gitignore`（阶段 0 架构基线）**：
   - 在 `*.spec` 后追加 `!packaging/optiscope.spec`；
   - 继续忽略 `build/`、`dist/` 及 `*.exe` 等二进制产物，严禁进入 Git 提交历史。
2. **`pyproject.toml`（阶段 0 架构基线）**：
   - 在 `[project.optional-dependencies]` 新增：`packaging = ["pyinstaller>=6.10"]`。
3. **`packaging/optiscope.spec`（集成开发工程师Liam 独占）**：
   - 产物形态：`--onefile` 单文件 `EXE`，`name="OptiScope"`，输出 `dist/OptiScope.exe`；
   - 窗口模式：`console=False`（双击无黑框）；
   - 图标：`icon="assets/icons/optiscope_icon.ico"`；
   - `datas`（保持与源码树一致的相对路径，并收集包元数据）：
     - `configs/app_config.yaml` → `configs`
     - `assets/icons/optiscope_icon.ico` → `assets/icons`
     - `assets/icons/optiscope_icon.png` → `assets/icons`
     - `bridge/dss_server.js` → `bridge`
     - `copy_metadata` 收集 `fastmcp` / `mcp` 所需 distribution metadata（及实际运行时缺失报错指向的必要元数据）；
   - `hiddenimports`：显式覆盖 `bridge.mock_dss`、`bridge.dss_client`、`core.parsers.ti_step_dat_parser`、`core.analyzers.step_metrics`、`agent.mcp_server`，以及 `pyqtgraph`（`PySide6` 绑定）、`fastmcp`、`uvicorn`、`starlette` 动态导入；
   - `excludes`：排除 `pytest`、`ruff`、`PyQt5`、`PyQt6`、`PySide2`、`tkinter`；**不得**排除 `fastmcp`、`mcp`。
4. **`packaging/build_exe.py`（集成开发工程师Liam 独占）**：
   - 一键构建脚本：校验 Python `>= 3.12`、`PyInstaller` 可用、`assets/icons/optiscope_icon.ico` 与 `packaging/optiscope.spec` 存在；
   - 执行 `sys.executable -m PyInstaller --clean --noconfirm packaging/optiscope.spec`；
   - 校验输出 `dist/OptiScope.exe` 存在并打印绝对路径、文件大小（MB）与 SHA256。

---

## 四、分阶段任务拆解与非重叠文件所有权

| 阶段 | 执行角色 | 独占文件所有权 | 核心任务与验收标准 |
| --- | --- | --- | --- |
| 阶段 0 | 架构基线 worker | `docs/architecture/packaging_contract_v1.1.md`、`pyproject.toml`、`.gitignore` | 落库本冻结契约，登记 `packaging` 依赖与 `!packaging/optiscope.spec` 放行规则；只读探测本机 Python/PyInstaller 环境 |
| 阶段 1 | 数据引擎工程师Owen | `core/config.py` | 按第二节实现冻结态配置路径优先级解析（仅标准库 `sys`） |
| 阶段 1 | 工具链专员Victor | `bridge/dss_client.py` | 按第二节实现冻结态 `dss_server.js` 路径解析（仅标准库 `sys` 与 `Path`） |
| 阶段 1 | 集成开发工程师Liam | `ui/theme.py`、`main.py`、`packaging/optiscope.spec`、`packaging/build_exe.py` | 实现冻结态图标路径解析、`main.py` 合一延迟导入分流与 `--smoke-test`、Windows 无控制台流保护及 PyInstaller 一键单文件构建脚本 |
| 阶段 2 | QA工程师Rachel | `tests/unit/test_frozen_resource_paths.py` | 补齐冻结态路径与 `main.py` 分流单测；实机执行构建产出 `dist/OptiScope.exe`；将单文件复制到脱离源码树的隔离临时目录实测：① 桌面 `--smoke-test`、② `--mcp --smoke-test`、③ 真实 `OptiScope.exe --mcp` 协议通信（验证 `stdio` 管道与 `streamable-http`）、④ 旁路 `app_config.yaml` 与 `--config` 覆盖、⑤ 图标加载与无硬件导出；回归全仓 `pytest`、`ruff`、`test_architecture_guards.py`、`node --check` 与 `git status` 洁净检查 |
| 阶段 3 | 架构主管复核与交付 | — | 评审并合回 `WXN-SQ/develop_optiScope_Ethan`，确认工作区干净且 `dist/OptiScope.exe` 留在本地并校验 SHA256，推送打包源码至远端 `WXN-SQ/develop_optiScope_Ethan`（不发 GitHub Release） |

---

## 五、风险与验收红线

1. **严禁越界修改**：各执行 Bot 仅修改自身独占文件；`core/`、`bridge/`、`ui/`、`agent/` 模块依赖红线及 21 项错误码映射必须保持 `test_architecture_guards.py` 全绿。
2. **严禁产物入库**：`dist/`、`build/`、`*.exe` 严禁进入 Git 提交历史。
3. **体积与冷启动边界**：合一单文件 `--onefile` 启动需解压 `PySide6 + numpy + matplotlib + fastmcp` 依赖至临时目录，冷启动通常需数秒，属预期特性。
4. **Windows SmartScreen 与无硬件边界**：未代码签名 `.exe` 首次双击可能触发 Defender 提示；无真实 TI CCS/DSP 硬件时真机 DSS 模式仅做路径定位与协议回归，不宣称真机联调通过。
