# OptiScope v0.2 桌面 UI 增量设计规范

> 状态：阶段 1A 实现规范，供 Liam 以 PySide6 + pyqtgraph 直接实现。
>
> 事实源：`docs/architecture/contract_v0.2.md`（FROZEN v0.2.0）、`docs/requirements/REQ-20261226-002.md`、`docs/design/ui_spec_v1.0.md` 与 `configs/app_config.yaml`。本文只规定 UI、QSS 示例和组件映射，不改变接口、配置或协议。
>
> 记号：**[沿用]** 表示继续采用 v1.0 规范；**[变更]** 表示 v0.2 增量；**[实机待验证]** 表示实现后必须在 Windows / PySide6 实机确认，不能把设计推断写成已验收结论。

## 1. 范围、原则与契约冲突

- **[变更]** 窗口标题固定且仅为 `OptiScope`；不得追加破折号、副标题、版本号、文件名或连接状态。版本只在“关于 OptiScope”与 MCP 页面显示。
- **[变更]** 外层 `MainWindow` 是三页应用壳；阶跃响应分析、CCS / DSS 在线调试、MCP 服务与接入是并列顶层页面，不再把 Bridge / MCP 控件塞进阶跃页。
- **[变更]** 阶跃页内嵌独立 `StepWorkspaceWindow(QMainWindow)`，五个功能区全部改为 `QDockWidget`，不再使用 v1.0 主区 `QSplitter` 作为顶层编排。
- **[沿用]** PySide6 + pyqtgraph 负责交互界面，matplotlib Agg 负责 PNG/SVG 导出；双蓝白浅/深主题、12 通道色板、数字精度、指标定义和 DSS 安全护栏沿用 v1.0。
- **[变更]** 基础字号统一 `12px`；输入与按钮高 `24–26px`；表格行高 `24px`；移除 Dock 内容区外层冗余 `QGroupBox`。
- **[沿用]** 关键状态必须由图标或形状 + 文字共同表达，颜色只作辅助；禁用控件 Tooltip 必须说明启用条件。
- **[实机待验证]** Qt 原生窗口边框、系统字体、任务栏尺寸、屏幕阅读器、Dock 吸附命中区、200% 缩放、真实 TI CCS/DSP、豆包/Cursor 接入、更新下载安装、任务栏图标均需阶段 2/3 实机验证。

### 1.1 已识别的冻结约束冲突（不得由 UI 私自改契约）

冻结契约同时要求最小窗口 `960×600` 逻辑 px，并要求启动窗口按主屏 `QScreen.availableGeometry()` 夹紧。以 `1920×1080 @ 200%` 为例，整屏仅 `960×540` 逻辑 px；扣除任务栏后可用高度还会低于 `540`，因此无法同时满足“高度至少 600”和“外框完全处于可用区”。本文不修改任一冻结值。

实现降级顺序：

1. 正常环境保持 `minimumSize = 960×600`。
2. 启动时先读取 `availableGeometry()`；不得再手工扣任务栏。
3. 若可用宽或高小于冻结最小值，进入“受限屏幕降级态”：窗口外框夹紧到可用区，导航保持 44 px 窄栏，五 Dock 允许折叠、标签合并和滚动，波形获得最后剩余空间；记录一次非阻断 warning。
4. 该降级态只能保证关键路径可达，不能宣称满足 `960×600` 正常布局验收；阶段 3 须单列“200% 且 availableGeometry 高度 < 600”的受限验收结果。
5. 若 Qt / Windows 最小尺寸机制阻止夹紧，应保持契约最小尺寸并明确记录可能被任务栏遮挡；由 Arthur 决定后续契约取舍，Liam 不得暗改最小尺寸。

## 2. 12 项实机反馈逐项对应

| # | 原反馈要点 | 本规范落点 | 可观察验收 |
| ---: | --- | --- | --- |
| 1 | Bridge / MCP 按钮无效且应与阶跃页并列 | §3 三页 `QStackedWidget`；§3.4 状态胶囊跳转 | 三个导航项和 Bridge / MCP 胶囊均能切页，焦点落到目标页标题 |
| 2 | 豆包 STDIO MCP `CONNECT_FAILED` | §9 MCP 页、标准参数、两份复制模板、自检状态 | 页面显示 v0.2.0、7 工具、`--mcp --transport stdio`；自检有可复制结果；真正握手性能由阶段 2/3 验证 |
| 3 | 分辨率适配不佳 | §5 DPI/可用区换算；§6 Dock 收纳 | 1280×720、1920×1080 与 100/125/150/200% 矩阵无不可达关键操作；受限态单列 |
| 4 | 删除标题后缀 | §1 | 原生标题栏只显示 `OptiScope` |
| 5 | 线太细且不能改线宽/线型/颜色 | §8 | fdk 2.4 / 选中 3.2 / ref 2.6；全局和单线样式实时同步画布与导出 |
| 6 | 拖入覆盖、没有删除 | §7.1–§7.2 | 拖放/添加默认追加；行按钮、多选、Delete、右键均可删；重建 ref 和指标 |
| 7 | 控件与下方界面重叠 | §5 高度预算；§6 最小值与滚动 | 所有布局由 Qt layout / Dock 管理，不用绝对坐标；无重叠 |
| 8 | 功能框需 IDE 式最大化/最小化/关闭/悬浮/吸附 | §6 Dock 系统 | 五 Dock 均可折叠、最大化/还原、浮动/停靠、关闭、嵌套、标签化与恢复 |
| 9 | 指标表应过滤隐藏曲线 | §7.4 | `_NumericSortProxy.filterAcceptsRow()` 仅接受可见 fdk，切换后刷新冻结首列 |
| 10 | 控件过大、边框冗余、应图标化 | §4、§6.4、§13 | 12 px、24–26 px 控件、24 px 行高、1 px 边框、SVG 图标 + 中文 Tooltip |
| 11 | 图例折叠后只显示 ref | §8.3 | 展开 / 折叠（仅 ref）/隐藏三态；导出折叠选项与当前态联动 |
| 12 | UTC 时间不准确 | §10.4 | UI 使用本机时区 `HH:MM:SS`；悬停完整本地 ISO 偏移；协议 UTC 不变 |

## 3. 应用壳、组件树与页面切换

### 3.1 组件树

```text
MainWindow(QMainWindow, title="OptiScope")
├─ MainMenuBar(QMenuBar, 24h)
│  ├─ 文件(&F) / 视图(&V) / 工具(&T) / 帮助(&H)
│  └─ 帮助: 检查更新… / 关于 OptiScope…
├─ AppShell(QWidget + QHBoxLayout, margins=0, spacing=0)
│  ├─ CompactNavigation(QFrame, 44w collapsed / 164w expanded)
│  │  ├─ StepNavButton(QToolButton)
│  │  ├─ DSSNavButton(QToolButton)
│  │  ├─ MCPNavButton(QToolButton)
│  │  └─ ThemeButton / ExpandButton
│  └─ PageStack(QStackedWidget)
│     ├─ StepPage(QWidget)
│     │  └─ StepWorkspaceWindow(QMainWindow)
│     │     ├─ zero-size CentralPlaceholder(QWidget)
│     │     ├─ StepToolBar(QToolBar)
│     │     └─ 5 × QDockWidget（文件配置/曲线列表/波形画布/指标对比表/会话日志）
│     ├─ DSSPage(QWidget)
│     │  └─ DSSControlPanel(QWidget)
│     └─ MCPPage(QWidget)
│        └─ MCPControlPanel(QWidget)
└─ StatusLogBar(QStatusBar-compatible QWidget, 28h)
   ├─ BridgeStatusPill(QToolButton; bridge_label compatibility)
   ├─ MCPStatusPill(QToolButton; mcp_label compatibility)
   ├─ LatestMessage(QLabel)
   └─ TaskStatus / ExpandLog(QToolButton)
```

兼容性：`window.dss_panel` 指向 DSS 页内唯一 `DSSControlPanel` 实例；`window.status_log_bar` 保留；`bridge_label` / `mcp_label` 可改为 `QToolButton` 子类或代理，但必须保留 `.text()` 与现有属性访问，并新增点击信号。`StepWorkspaceWindow` 只保存自己的 Dock state，不能污染外层三页索引。

### 3.2 紧凑导航

- 默认窄栏宽 `44`，图标按钮 `36×36`，上下间距 `4`；展开宽 `164`，显示中文名称。窄栏 Tooltip 分别为“阶跃响应分析（Ctrl+1）”“CCS / DSS 在线调试（Ctrl+2）”“MCP 服务与接入（Ctrl+3）”。
- 当前页使用 `selection` 背景、左侧 3 px `action-primary` 指示条及 `aria/accessibleName` 文本，不能只改颜色。
- `Ctrl+1/2/3` 切页；`Ctrl+Tab` / `Ctrl+Shift+Tab` 按 1→2→3 循环。切页不销毁页面、不清空导入数据、不断开 Bridge、不停止外部 MCP 进程。
- DSS 配置关闭时页面仍可进入，展示“功能关闭”、生效配置路径和启用说明；连接、读写控件禁用。不得恢复 v1.0 的“整个 DSS 面板不创建”行为，因为 v0.2 冻结契约明确要求页面可查看状态。

### 3.3 页面进入焦点与禁用状态

| 页面 | 首次进入焦点 | 重新进入焦点 | 主要禁用逻辑 |
| --- | --- | --- | --- |
| 阶跃响应分析 | “添加文件” | 恢复本页上次焦点；对象已关闭则到添加文件 | 未解析时曲线/导出/指标动作禁用；Dock 恢复动作始终可用 |
| CCS / DSS | 页面标题后的“连接”或“查看配置” | 恢复上次安全控件；不得自动聚焦“写入” | 功能关闭或断开时读写禁用；写入须有效值、白名单、已连接及二次确认 |
| MCP | “复制豆包 JSON” | 恢复上次焦点 | 配置禁用时自检仍可展示禁用结果；复制模板始终可用 |

切页后通过 `setFocus(Qt.OtherFocusReason)` 把焦点放到目标位置，屏幕阅读器先读页面标题与一句状态摘要。错误对话框关闭后焦点回到触发按钮或错误字段；不得跳回导航栏。

### 3.4 Bridge / MCP 状态胶囊

- Bridge 胶囊文本示例：“Bridge：已断开（MOCK）”“Bridge：功能关闭”“Bridge：已连接（DSS）”；点击总是切到 `DSSPage`。
- MCP 胶囊文本示例：“MCP：已启用”“MCP：配置关闭”“MCP：自检通过”；只有实际运行态被确认才显示“运行中”；点击总是切到 `MCPPage`。
- 状态胶囊为可聚焦 `QToolButton`，`Enter/Space` 激活；高度 `24`，圆角 `12`；状态图标 + 文字并用。Tooltip 含“点击前往…”。
- 切页失败不可静默：状态栏显示 danger 消息并把焦点留在胶囊；正常切页只更新页面，不弹 toast。

## 4. 视觉令牌与紧凑尺寸

### 4.1 主题（沿用既有令牌）

| Token | 浅色 | 深色 | 用法 |
| --- | --- | --- | --- |
| `action-primary` | `#0753A2` | `#1F6FEB` | 主操作、焦点环、选中导航 |
| `title-strong` | `#092C62` | `#E6EDF3` | 页面与 Dock 标题 |
| `selection` | `#DEF5FB` | `#173B57` | 选中行/按钮 |
| `workspace` | `#FFFFFF` | `#101820` | 波形、表格、编辑区 |
| `panel` | `#F5F7FA` | `#18232E` | 辅助区、折叠标题 |
| `text-primary` | `#172B4D` | `#E6EDF3` | 正文、数值 |
| `text-secondary` | `#52606D` | `#B7C3D0` | 注释、单位 |
| `border` | `#D8DEE8` | `#33404D` | 1 px 分隔 |
| `success` | `#18794E` | `#3FB950` | 成功 |
| `warning` | `#9A6700` | `#E3B341` | 非阻断警告 |
| `danger` | `#B42318` | `#FF7B72` | 失败/高危确认 |
| `disabled-text` | `#9CA3AF` | `#697887` | 禁用文字 |

默认浅色 `optiscope_light_blue`；深色等价可切换。主题切换不改变数据、Dock 状态、显隐、线型、导出参数或当前页面。v1.0 的对比度记录继续作为设计依据，但仍需实机完整可访问性审计。

### 4.2 密度、边框与滚动

- 基础字体：`12px`；页面标题 `18px/26px semibold`，Dock 标题 `12px/20px semibold`，辅助文字 `11px/16px`。
- 4 px 间距基线：紧凑内边距 `4`，控件间距 `4`，字段行距 `6`，面板内边距 `8`，分区间距 `12`。
- 输入、组合框、普通按钮 `24px`；主按钮可 `26px`；图标按钮 `24×24`，SVG 图形 `16×16`。禁止恢复固定 `44px` 高按钮。
- 表头与数据行 `24px`；状态栏 `28px`；菜单栏目标 `24px`；Dock 标题栏 `26px`；工具栏 `30px`。
- 输入/按钮圆角 `4px`，卡片/提示条 `6px`；边框 `1px`。Dock 内不再套装饰性 `QGroupBox`，需要语义分区时用无边框 `QWidget + QLabel` 标题或 1 px 分隔线。
- 内容不足时显示空态；内容过多时只让内容视图滚动，不让标题栏、主操作和错误恢复动作滚出不可达区域。

## 5. DPI、逻辑尺寸与真实可用区预算

### 5.1 唯一换算口径

Qt 布局一律使用逻辑 px。近似换算：`逻辑尺寸 = 物理像素 / devicePixelRatio`。真实可用区必须直接读取目标屏幕的 `QScreen.availableGeometry()`；该值已经排除 Windows 任务栏、停靠栏等保留区，**不得再次扣任务栏**。`QScreen.geometry()` 是整屏逻辑区，物理分辨率来自系统显示设置，两者不能混写。

启动外框：`target = availableGeometry` 内按期望尺寸居中并夹紧。窗口装饰（标题栏和原生边框）是否计入 Qt `geometry()` 由平台插件决定，因此实现时以 `frameGeometry()` 对 availableGeometry 作最终校验，不能硬编码装饰高度来移动窗口。

### 5.2 尺寸矩阵（计算值，不代替现场 availableGeometry）

下表“全屏逻辑”仅由物理分辨率除缩放得到；“示例可用”假设底部任务栏占 `48` 逻辑 px，用于预算演示。实现必须使用实测 `availableGeometry()`。

| 物理屏幕 | 缩放 | 全屏逻辑 | 示例任务栏物理高 | 示例 Qt 可用逻辑区 | 正常 `960×600` 布局 |
| --- | ---: | ---: | ---: | ---: | --- |
| 1280×720 | 100% | 1280×720 | 48 | 1280×672 | 可用，宽余 320、高余 72 |
| 1280×720 | 125% | 1024×576 | 60 | 1024×528 | 高度不足，受限态 |
| 1280×720 | 150% | 853×480 | 72 | 853×432 | 宽高均不足，受限态 |
| 1280×720 | 200% | 640×360 | 96 | 640×312 | 不满足桌面最小验收 |
| 1920×1080 | 100% | 1920×1080 | 48 | 1920×1032 | 可用 |
| 1920×1080 | 125% | 1536×864 | 60 | 1536×816 | 可用 |
| 1920×1080 | 150% | 1280×720 | 72 | **1280×672** | 可用，重点验收 |
| 1920×1080 | 200% | 960×540 | 96 | 960×492 | 高度不足，契约冲突/受限态 |

任务栏自动隐藏、双排任务栏、顶部/侧边任务栏、多屏不同 DPI 会改变 availableGeometry；不得用上表示例值替代 API 返回值。

### 5.3 `1080p @ 150%`、可用高 672 的逐行预算

物理链路：`1080 physical / 1.5 = 720 logical full height`；示例任务栏 `72 physical / 1.5 = 48 logical`；`720 - 48 = 672 logical available height`。Qt `availableGeometry().height()` 此时已是 `672`，禁止再次减 `48`。

外框与客户区预算（Windows 主题差异由实测修正）：

| 行 | 高度（逻辑 px） | 累计 | 说明 |
| --- | ---: | ---: | --- |
| `availableGeometry` 外框上限 | 672 | 672 | 已排除任务栏 |
| 原生标题栏 + 上下边框预留 | 40 | 40 | 设计预算值；以 `frameGeometry - geometry` 实测，不写死业务布局 |
| Qt 客户区 | 632 | 672 | `672 - 40` |
| `QMenuBar` | 24 | 64 | 单行；菜单项不换行 |
| 底部 `StatusLogBar` | 28 | 92 | 胶囊与最近消息单行 |
| 页面栈可用区 | 580 | 672 | 左导航与页面栈并排，不额外占高 |
| `StepToolBar` | 30 | 122 | 仅阶跃页占用 |
| 五 Dock 编排区 | **550** | **672** | 标题栏包含在各 Dock 内；内容按 §6 收纳 |

阶跃默认布局在 550 高 Dock 区内：上部波形目标 `330`，下部指标/日志标签组目标 `220`；左侧文件/曲线与上、下部同高共享，不额外相加。每个 Dock 的 `26px` 标题栏计入自身高度。若原生装饰实测超过 40，优先压缩波形/下部比例、折叠日志，不缩短 24 px 数据行或让控件重叠。

### 5.4 验收限制

- 1280×720 与 1920×1080 物理屏幕分别在 100/125/150/200% 检查；记录 `geometry()`、`availableGeometry()`、DPR、`frameGeometry()` 和截图。
- 正常验收条件是 availableGeometry 至少 `960×600`；更小者只验收受限态的可达性、滚动与恢复，不验收所有 Dock 同时展开。
- 任何方向任务栏都只能由 availableGeometry 扣一次；多屏移动后重新计算目标屏幕，不沿用主屏数值。

## 6. `StepWorkspaceWindow` IDE Dock 系统

### 6.1 Dock 配置与默认布局

启用：`AllowNestedDocks | AllowTabbedDocks | AnimatedDocks | GroupedDragging`。中央控件为零尺寸隐藏占位，所有有效内容均在 Dock 中。

| Dock objectName | 中文标题 | 默认区域/关系 | 内容最小值 | 收纳行为 |
| --- | --- | --- | ---: | --- |
| `fileConfigDock` | 文件配置 | 左上 | 220×150 | 高度不足先滚动高级字段；主“添加文件”固定可见 |
| `curveListDock` | 曲线列表 | 左下，与文件配置纵向嵌套 | 220×150 | 树视图滚动；批量工具栏不换行，次要项进菜单 |
| `waveformDock` | 波形画布 | 右上、最后收缩 | 360×220 | 保留轴与绘图区；次要工具进溢出菜单 |
| `metricsDock` | 指标对比表 | 右下 | 360×120 | 双向滚动、冻结首列；不压缩 24px 行高 |
| `sessionLogDock` | 会话日志 | 默认与指标表标签合并 | 360×96 | 默认未激活标签；可折叠至标题栏 |

正常 `1280×720` 默认：左列宽约 240，右列占余宽；左列文件:曲线约 42:58；右列波形:下部约 65:35；指标与日志为标签组。`1920×1080` 可把日志拆到全宽底部。`960×600` 优先保留波形，日志与指标标签合并，文件/曲线可按当前任务折叠。尺寸是初始权重，不是刚性 fixed size。

### 6.2 `DockTitleBar` 统一列

标题栏顺序：拖拽柄（6w）→ SVG 图标（16）→ 标题（伸展）→ 折叠 → 最大化/还原 → 浮动/停靠 → 关闭。按钮均 `22×22`，命中区不得小于 `22×22`。

| 操作 | 中文 Tooltip（必须原样含快捷键） | SVG 语义名 | 聚焦 Dock 快捷键 | 行为 |
| --- | --- | --- | --- | --- |
| 折叠/展开 | `折叠/展开面板（Ctrl+Alt+M）` | `dock-collapse.svg` / `dock-expand.svg` | `Ctrl+Alt+M` | 只隐藏内容，保留标题栏；再次执行恢复原尺寸 |
| 最大化/还原 | `最大化/还原面板（Ctrl+Alt+Enter）` | `dock-maximize.svg` / `dock-restore.svg` | `Ctrl+Alt+Enter` | 停靠态缓存布局并隐藏同级 Dock；浮动态调用 `showMaximized()` / `showNormal()` |
| 浮动/停靠 | `浮动/停靠面板（Ctrl+Alt+F）` | `dock-float.svg` / `dock-dock.svg` | `Ctrl+Alt+F` | 切换 `setFloating`；停靠回最近 area/tab/split 位置 |
| 关闭 | `关闭面板（Ctrl+Alt+W）` | `dock-close.svg` | `Ctrl+Alt+W` | 调用 toggle action 隐藏，不销毁内容或数据 |

SVG 使用 `currentColor` 或主题生成的调色版本；禁止用 Unicode 字符代替发布图标。标题截断时 Tooltip 展示完整标题；按钮 accessibleName 与 Tooltip 中文功能一致。

### 6.3 拖拽、吸附、嵌套与标签合并

- 从标题栏空白处拖拽；显示 Qt 停靠预览。允许四边吸附、同区域嵌套拆分、拖到另一个 Dock 中心合并为标签。
- 标签合并后标签顺序保持最近用户顺序；激活标签获得焦点，关闭只隐藏该 Dock；最后一个标签关闭后区域释放。
- `GroupedDragging` 仅在 Qt / 平台支持时启用；标签组拖动时整体浮动。**[实机待验证]** Windows 不同 Qt 版本对组拖动和原生阴影的行为。
- 禁止把 Dock 拖到外屏不可达位置。恢复持久化布局后，若浮动框与所有 availableGeometry 均不相交，则停靠回默认 area。

### 6.4 状态可逆性、对焦和布局回退

- 每次折叠记录上次展开尺寸；展开恢复并把焦点送回内容中上次聚焦控件。若该控件已删除，焦点到内容首个可用控件。
- 停靠态最大化前缓存 `saveState(layoutVersion=2)`、Dock 可见性、标签关系和焦点对象；还原后先 `restoreState`，再恢复可见性与焦点。浮动态最大化不改停靠布局缓存。
- 关闭不销毁模型；通过“视图”菜单恢复后，焦点落到 Dock 标题或上次内容控件，并滚入可见。
- `QSettings` 键使用新版本，例如 `ui/layout/v2/step_workspace_state` 与 `ui/layout/v2/step_workspace_geometry`，禁止读取 v1.0 splitter blob 当 Dock state。
- 恢复失败条件：版本不匹配、`restoreState()` 返回 false、Dock objectName 缺失、结果全隐藏、主要 Dock 不可见或几何完全离屏。任一命中即回退默认布局，并在会话日志记录 warning；不得崩溃。
- 视图菜单按顺序提供五个 `toggleViewAction()`、分隔线、“恢复单面板”子菜单、“重置默认布局”。“恢复单面板”只显示选定 Dock、隐藏其余 Dock，但先缓存当前布局，菜单同时出现“还原先前布局”。“重置默认布局”需确认，执行后仍不清数据/样式/日志。
- 面板快捷显示：`Ctrl+Shift+1..5` 对应文件配置、曲线列表、波形、指标、日志。若已可见则聚焦，不把它意外关闭。

## 7. 阶跃页五 Dock 内容规范

### 7.1 文件配置 Dock

- 顶行：“添加文件”（默认追加）、溢出菜单（“替换全部… / 清空全部”）。拖放区接受 `.dat/.txt`，拖放默认追加；默认调用语义 `append=True`。只有显式“替换全部…”使用 `append=False`，执行前说明将替换现有曲线并确认。
- 拖放多文件一次追加；重复路径需提示“重新导入并替换该 series / 跳过”，不得静默制造重复项。
- “忽略首行”默认开；X 默认自动；通道顺序只允许 `ref → fdk` / `fdk → ref`。高级解析项可折叠，折叠不改值。
- 加载中禁用同一批重复提交但保留旧成功结果；取消只取消当前 UI 等待。成功/警告/失败消息按 §11 落点，不用模态框打断普通成功。

### 7.2 曲线列表 Dock：增删与选择

- `QTreeView + item model`，每行不堆 QWidget。列：显隐、色线样本、名称、线宽/线型摘要、状态、单条删除图标；ref 组与 fdk 分层。
- 删除入口必须等价：行尾垃圾桶、选中一条或多条后工具栏“删除”、`Delete`、右键“删除所选曲线”。单条无未保存风险可直接删并提供 5 秒“撤销”；批量删除显示数量确认。`Shift/Ctrl` 多选遵循 Windows 习惯。
- 删除后调用冻结的 `rebuild_step_bundle` 语义：保留剩余 `series_id`、重算 ref 分组和 metrics、同步画布/图例/指标；删空后进入空态。撤销恢复原 series、显示名、样式、显隐与列表位置，然后再次重建。
- “清空全部”始终确认；清空不改解析配置和布局。删除动作焦点落到相邻行；删空后焦点回“添加文件”。
- `Space` 切换显隐；`F2` 重命名；`Enter` 提交；`Esc` 取消。第 13 条 fdk 起默认隐藏并显示非阻断提示，不丢数据。

### 7.3 波形画布 Dock

- 工具栏：框选缩放、平移、重置、十字光标、网格、图例三态、全局样式、快速导出、更多。全部为 24 px SVG 图标按钮，Tooltip 为中文功能名 + 快捷键。
- 沿用 v1.0 ViewBox 规则：滚轮以指针缩放，中键或 `Space+左键` 平移，双击重置；`Esc` 隐藏十字光标。重置只改视口。
- 导出期间只禁用相同目标导出，缩放浏览仍可用。PNG/SVG 继续走 Agg，不能截图 pyqtgraph。
- 空态“拖入 .dat/.txt 或选择文件”；无可见曲线态“至少显示一条 ref 或 fdk 曲线”；两态均提供可聚焦恢复动作。

### 7.4 指标对比表 Dock

- 列、定义、单位、精度、`None`/`0` 区分完全沿用 v1.0。
- `_NumericSortProxy.filterAcceptsRow()` 必须严格只接受“当前未隐藏的 fdk”行；ref 不进入指标行。显隐变化后 `invalidateFilter()`，刷新冻结首列 geometry，保留仍存在行的选择与排序。
- 没有可见 fdk 时显示“当前没有可比较的可见响应曲线”，不是陈旧指标；重新勾选后即时恢复。
- `Ctrl+C` 复制选择；表头 Tooltip 展示定义；表格横向滚动时冻结首列，行高固定 24。

### 7.5 会话日志 Dock

- 列：时间、级别、来源、动作、结果/错误码；默认按时间升序追加。时间口径见 §10.4。
- 记录导入、解析、追加/替换、删除/撤销、重命名、显隐、样式、图例、导出、布局回退、DSS 连接/读写、MCP 自检和更新。
- 可复制、按级别过滤、清空；清空只影响当前 UI 会话日志并需确认，不改变底层协议日志。

## 8. 曲线样式与图例

### 8.1 默认值与合法值

- **[变更]** fdk 默认线宽 `2.4`；选中时仅屏幕临时强调为 `3.2`；ref 默认 `2.6`。选中强调不得写回用户样式或导出。
- 合法线型值严格为 `solid`、`dash`、`dot`、`dash_dot`；UI 中文分别显示“实线、虚线、点线、点划线”。不得发明第五种协议值。
- 12 通道浅/深色值与 v1.0 §3.4 完全沿用；ref 使用独立 REF 菱形样本。颜色、线型和文字标签三重编码。

### 8.2 全局批量与单曲线编辑

- 全局样式弹出非模态面板：作用域（全部 fdk / 全部 ref / 当前选择）、线宽、线型、颜色操作。颜色提供“保留各自颜色”“设为同一颜色”“重置默认配色”三种明确动作；不得用一个色块含糊覆盖所有线。
- 单线入口：行内色块、双击样式摘要、右键“编辑样式…”。对话框含颜色选择器、线宽有限正数输入、四种线型预览、“恢复该曲线默认”。
- 优先级：临时选中强调（仅屏幕） > 单曲线显式覆盖 > 最近一次作用于该曲线的全局批量值 > 类型默认值。全局“重置默认配色”清除颜色覆盖；“全部设线宽/线型”更新每条曲线相应覆盖。
- 每次有效变更立即刷新画布、列表样本、图例和后续 PNG/SVG 导出；取消对话框不改状态。非法/非有限/`<=0` 线宽在字段下提示并禁用“应用”，核心仍以 `ERR_EXPORT_FAILED` 兜底。

### 8.3 图例三态与导出联动

图例按钮是三态枚举，不是两个互相冲突的复选框：

1. `expanded`：显示全部可见 ref 与 fdk 图例。
2. `collapsed_ref_only`：仅显示可见 ref 图例，保留所有图元 `item.name()`。
3. `hidden`：不显示图例框。

点击按 `expanded → collapsed_ref_only → hidden → expanded` 循环；按钮图标和 Tooltip 必须随态变化。重建 `LegendItem` 时不增删曲线图元。无可见 ref 且处于折叠态时不画空图例框，并显示非阻断说明。

导出对话框：主“显示图例”复选框控制 `show_legend`；其下“折叠图例（仅参考曲线）”控制 `collapse_legend_to_ref`。当屏幕为展开/折叠/隐藏时，首次打开分别预填（开/关）、（开/开）、（关/禁用）；用户在对话框改动只影响本次/保存的导出设置，不反向修改屏幕图例。取消不保存。快速导出使用上次有效导出设置。

## 9. MCP 服务与接入页

### 9.1 页面结构与状态

顶部显示：`MCP 服务与接入`、配置状态（启用/关闭）、服务版本 `0.2.0`、运行状态（未确认/自检中/自检通过/自检失败）。配置启用不等于进程“运行中”。

中部三块：

1. “本机 STDIO 接入”：检测/显示 `OptiScope.exe` 路径，可选配置路径；只读命令预览固定为 `OptiScope.exe --mcp --transport stdio [--config PATH]`。
2. “客户端配置”：`复制豆包 JSON`、`复制 Cursor JSON` 两个按钮；成功后按钮短暂显示“已复制”，状态栏记录，不弹模态框。
3. “工具与自检”：7 工具表与“运行本机 MCP 自检”；自检执行契约命令 `OptiScope.exe --mcp --smoke-test`，显示开始/结束、退出码、工具数、版本检查、matplotlib 未加载检查与可复制 stderr/stdout 摘要。UI 不自行伪造通过。

### 9.2 7 个冻结工具（名称及顺序不得改）

| # | Tool | 页面分类 | 一句话说明 |
| ---: | --- | --- | --- |
| 1 | `inspect_data_file` | 阶跃数据 | 检查单个数据文件与解析元信息 |
| 2 | `analyze_step_response` | 阶跃数据 | 批量分析阶跃响应与指标 |
| 3 | `plot_and_export` | 阶跃数据 | 通过 Agg 导出 PNG/SVG |
| 4 | `ccs_connect` | CCS / DSS | 连接配置或指定目标 |
| 5 | `ccs_status` | CCS / DSS | 查询连接与可写白名单 |
| 6 | `ccs_read_symbol` | CCS / DSS | 读取合法数值符号 |
| 7 | `ccs_write_symbol` | CCS / DSS | 经显式确认写白名单符号并读回验证 |

工具详情可展开显示冻结签名；所有 Tool 返回统一包络 `ok/data/error/warnings`。页面不得新增、重命名或假装存在其他工具。

### 9.3 一键复制模板

路径使用当前检测到的绝对 EXE 路径并进行 JSON 反斜杠转义；未检测到时保留 `C:\\OptiScope\\OptiScope.exe` 并在复制前显示 warning。配置路径仅在用户选定时追加 `--config` 两项。

豆包 STDIO JSON：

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

Cursor STDIO JSON：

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

两个模板当前结构相同，但保留独立按钮和 Tooltip，方便以后仅在契约允许时分别演进。旁边明确提示：豆包图形化表单若逐项录入，命令为 EXE 路径，参数依次是 `--mcp`、`--transport`、`stdio`；不要把 `--stdio` 当标准写法。兼容别名属于 CLI 兼容，不作为页面主引导。

### 9.4 自检消息落点

- 进行中：按钮 spinner + 页内状态条；禁止重复自检，复制配置仍可用。
- 通过：页内 success 条“本机 MCP 自检通过（7 tools，v0.2.0）”，状态胶囊改为“自检通过”，日志留痕。
- 失败：页内 danger 条显示退出码与短文案，展开区保留原始详情；动作“复制诊断”“重新自检”“打开配置所在位置”。不得把自检失败等同于服务永久不可用。

## 10. CCS / DSS、帮助、更新与时间

### 10.1 CCS / DSS 页

- 顶部状态条：功能开关、模式 `MOCK/DSS`、连接态、目标 CPU、配置文件路径；功能关闭时提供“查看生效配置路径”，但 UI 不直接改配置。
- 连接区、符号表、调参历史分区使用无冗余 QGroupBox 的卡片/分隔线。断开态只启用连接；连接中禁用重复连接与读写；连接后启用读取及合规写入。
- 写入二次确认必须列模式、目标 CPU、符号、旧值、请求值、上下限和读回验证；主动作“确认写入”。取消后焦点回新值字段且不发送请求。
- `window.dss_panel` 始终指向此实例；状态胶囊点击进入此页。

### 10.2 帮助菜单与关于

- `帮助(&H) > 检查更新…`：快捷键可设 `Ctrl+Shift+U`；始终可进入，配置关闭时展示原因与手动刷新能力（是否真正检查由冻结 updater 配置决定）。
- `帮助(&H) > 关于 OptiScope…`：显示应用名 `OptiScope`、版本 `0.2.0`、运行时图标、版权/仓库信息及“复制版本信息”；窗口标题仍为“关于 OptiScope”，不改变主窗口标题。

### 10.3 更新流程 UI

1. 启动静默检查：仅发现新版时弹非破坏性新版对话框；无更新不弹窗，只记日志。
2. 新版对话框：当前版本、新版本、发布时间、更新日志；动作“稍后”“下载并安装”。不得自动下载或安装。
3. 下载：确定进度时显示百分比、已下载/总字节；未知总量用忙碌进度。提供“取消”，取消后删除 `.part` 的事实由核心结果确认，UI 显示“已取消”。
4. 校验：进度文案“正在校验 SHA-256…”，暂停安装按钮。成功后才启用“安装并重启”。
5. 校验失败：danger 对话框，说明安装未启动、临时文件已按核心结果处理；提供“重新下载”“复制详情”“关闭”。
6. 断网/超时：非破坏性页内或对话框提示“无法检查更新”，提供重试；不得阻塞启动、不得退出应用。
7. 拉起失败：保留已验证安装器路径，提供“重试启动”“打开所在位置”“复制详情”。

关闭更新对话框不取消已明确开始的下载；若用户按“取消”才触发取消检查。应用退出时若下载中，明确询问取消退出或继续留在应用。

### 10.4 本机时区显示

- 底部日志与 DSS 调参历史列头统一为“时间”，可见值使用事件发生时本机时区 `HH:MM:SS`。
- 同一时间戳单元格/标签悬停显示完整本地 ISO 含偏移，例如 `2026-12-27 14:15:00 +08:00`；复制完整行也带该完整时间。
- 夏令时/时区变化按事件时间各自保存偏移，不用当前偏移重算旧记录。
- 底层 Bridge / MCP `timestamp_iso` 保持冻结的 UTC ISO-8601；UI 只做展示转换，不改协议字段。

## 11. 状态、禁用与消息落点

### 11.1 通用状态矩阵

| 状态 | 页面内表现 | 可用动作 | 禁用/保护 | 消息落点 |
| --- | --- | --- | --- | --- |
| 空态 | 图标 + 引导文案 | 添加/拖放、解析配置 | 曲线、指标、导出 | 对应 Dock 中央 |
| 加载/分析中 | spinner + 文件/进度 | 浏览旧结果、取消等待 | 同批重复提交 | 文件 Dock + 状态栏 + 日志 |
| 成功/带警告 | success/warning + 数量 | 全部合法数据操作 | 无 | 状态栏短消息；warning 可展开；日志长期保留 |
| 失败 | danger + code + 短文案 | 修正、重试、复制详情 | 依赖失败结果动作 | 最近相关字段/Dock；状态栏摘要；日志原始详情 |
| 无可见曲线 | 明确空态 | 勾选曲线 | 导出 | 波形 + 曲线列表 |
| 导出中 | spinner + 目标 | 浏览/缩放 | 同目标重复导出 | 波形工具栏 + 状态栏 + 日志 |
| Bridge 关闭/断开 | 灰图标 + 文字 | 查看配置/连接 | 读写 | DSS 页 + 胶囊 + 日志 |
| Bridge 连接中 | spinner | 安全取消（若实现） | 重复连接/读写 | DSS 页 + 胶囊 |
| Bridge 已连接 | success + 模式/CPU | 断开、读、合规写 | 不合规写 | DSS 页 + 胶囊 |
| MCP 自检中 | spinner | 复制配置 | 重复自检 | MCP 页 + 胶囊 |
| 更新下载/校验 | 进度 + 阶段文字 | 取消下载/复制详情 | 重复下载、校验前安装 | 更新对话框 + 状态栏 + 日志 |

### 11.2 消息层级

1. 字段级可恢复错误：字段下行内文案，焦点留原处。
2. Dock / 页面任务结果：相关区顶部提示条；不会遮住操作。
3. 全局短反馈：底部状态栏，成功约 4 秒消退，warning/error 保留到用户处理或下一相关结果。
4. 会话审计：日志保留原始 `code/message/details/recoverable`，短文案不得覆盖详情。
5. 仅破坏性/高危/必须决策使用模态对话框：替换/清空、批量删除确认、DSS 写入、覆盖导出、安装重启、退出并取消下载。

Toast 不承载唯一错误信息。任何被禁用动作必须有 Tooltip 或相邻说明，不能让用户猜测。

## 12. 键盘、焦点与可访问性

- 全局：`Ctrl+1/2/3` 切页，`Ctrl+O` 添加文件，`Ctrl+Shift+E` 自定义导出，`Ctrl+,` 图表/应用设置，`F1` 帮助，`Ctrl+Shift+U` 检查更新。
- Dock：`Ctrl+Shift+1..5` 显示并聚焦五 Dock；`Ctrl+Alt+M/Enter/F/W` 对聚焦 Dock 执行标题栏动作。快捷键只在阶跃页生效，避免与文本编辑冲突。
- 列表/表格：方向键导航，`Space` 显隐，`F2` 重命名，`Delete` 删除，`Shift/Ctrl` 多选，`Ctrl+C` 复制；右键键/`Shift+F10` 打开上下文菜单。
- `Tab` 顺序：导航（当前项）→ 页面标题动作 → 页面内容从左上到右下 → 状态胶囊 → 状态详情。Dock 标签组先经过标签，再进入活动内容；隐藏/折叠内容不进入 Tab 链。
- 焦点环 2 px `action-primary`，外留 1 px；错误字段同时保留焦点环与 danger 边框。切主题后焦点仍可见。
- 拖拽不是唯一途径：所有 Dock 行为、文件添加、删除、样式和图例均有键盘/菜单等价入口。
- 图标按钮必须设置中文 `accessibleName`、Tooltip 和状态；三态按钮把当前态与下一动作都读出，例如“图例：已折叠，仅参考曲线；激活后隐藏”。

## 13. Qt 组件映射与 QSS 示例

### 13.1 组件映射

| 区域 | Qt / PySide6 组件 | 实现要点 |
| --- | --- | --- |
| 三页壳 | `QMainWindow`, `QFrame`, `QToolButton`, `QStackedWidget` | 页面常驻，切换不销毁；窄栏 44 |
| 阶跃工作区 | 子 `QMainWindow`, `QDockWidget`, `QToolBar`, `QSettings` | layout version 2；零尺寸 central placeholder |
| Dock 标题 | 自定义 `QWidget`, `QLabel`, `QToolButton`, `QSvgRenderer/QIcon` | 标题 + 四动作；统一信号与 Tooltip |
| 文件配置 | `QFrame`, `QFormLayout`, `QToolButton`, `QSpinBox`, `QComboBox` | 不套 QGroupBox；主操作固定，内容滚动 |
| 曲线列表 | `QTreeView`, item model/delegate, `QMenu` | 不为每行堆 QWidget；删除/样式 delegate |
| 波形 | pyqtgraph `GraphicsLayoutWidget/PlotWidget`, `QToolBar` | 三态图例、样式、交互、Agg 导出 |
| 指标 | `QTableView`, `_NumericSortProxy` | 过滤隐藏 fdk；冻结首列 |
| 日志/历史 | `QTableView` / `QListView` + model | 本地时间显示角色与完整 ISO Tooltip 角色 |
| DSS 页 | `QWidget`, `QFormLayout`, `QTableView`, `QDialog` | 安全状态机与二次确认 |
| MCP 页 | `QWidget`, `QTableView`, `QPlainTextEdit`, `QProgressBar` | 7 工具、JSON 复制、自检原始详情 |
| 更新 | `QDialog`, `QProgressBar`, `QDialogButtonBox` | 后台检查；取消、校验和失败恢复 |

### 13.2 QSS 基线示例

以下仅展示视觉状态；业务状态用属性和模型控制。颜色由主题层替换。

```css
QWidget {
    color: #172B4D;
    background: #FFFFFF;
    font-size: 12px;
}
QMenuBar { min-height: 24px; max-height: 24px; border-bottom: 1px solid #D8DEE8; }
QToolBar { min-height: 30px; max-height: 30px; spacing: 2px; border: 0; }
QPushButton, QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    min-height: 24px; max-height: 26px;
    padding: 0 6px; border: 1px solid #D8DEE8; border-radius: 4px;
    background: #FFFFFF;
}
QToolButton { min-width: 24px; min-height: 24px; border: 1px solid transparent; border-radius: 4px; }
QToolButton:hover { background: #DEF5FB; border-color: #D8DEE8; }
QToolButton:checked { color: #092C62; background: #DEF5FB; border-color: #0753A2; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QAbstractItemView:focus { border: 2px solid #0753A2; }
QAbstractItemView::item { min-height: 24px; max-height: 24px; }
QHeaderView::section { min-height: 24px; max-height: 24px; padding: 0 6px; border: 0; border-right: 1px solid #D8DEE8; border-bottom: 1px solid #D8DEE8; }
QDockWidget { border: 1px solid #D8DEE8; titlebar-close-icon: none; titlebar-normal-icon: none; }
QDockWidget::title { padding: 0; }
QWidget[role="dockTitleBar"] { min-height: 26px; max-height: 26px; background: #F5F7FA; border-bottom: 1px solid #D8DEE8; }
QToolButton[role="statusPill"] { min-height: 24px; max-height: 24px; padding: 0 8px; border-radius: 12px; border: 1px solid #D8DEE8; }
QWidget[severity="error"] { border: 1px solid #B42318; }
QWidget:disabled { color: #9CA3AF; background: #F5F7FA; }
```

## 14. 冻结的 28 个 `ERR_*` UI 对应

错误码字符串逐一原样列出。UI 文案不改变协议；日志必须保留原始内容。除下表 28 项外不得发明新的协议错误码；纯 UI 状态用内部枚举或普通文案。

| # | 错误码 | 中文短文案 | 主要落点 | 恢复动作 |
| ---: | --- | --- | --- | --- |
| 1 | `ERR_FILE_NOT_FOUND` | 文件不存在或不可读 | 文件行 + 日志 | 重新选择；检查路径/权限后重导入 |
| 2 | `ERR_FILE_EMPTY` | 文件中没有可用数据 | 文件行 + 拖放区 | 检查文件；切换“忽略首行”后重导入 |
| 3 | `ERR_INVALID_NUMERIC` | 检测到非有限数值 | 文件行 + 配置字段 | 检查内容；必要时开启忽略首行 |
| 4 | `ERR_ODD_SAMPLE_COUNT` | 有效行数必须为偶数 | X 字段 + 文件行 | 修正文件或设置有效偶数 X |
| 5 | `ERR_SAMPLE_COUNT_MISMATCH` | X 必须为正偶数且不超过有效行数 | X 字段行内 | 改为自动或输入合法 X |
| 6 | `ERR_INVALID_CHANNEL_ORDER` | 通道顺序无效 | 通道顺序控件 | 选 `ref → fdk` 或 `fdk → ref` |
| 7 | `ERR_UNSUPPORTED_FORMAT` | 不支持此文件格式 | 拖放区 + 文件行 | 改选 `.dat/.txt` 或已注册解析器 |
| 8 | `ERR_INSUFFICIENT_SAMPLES` | 每通道至少需要 2 个点 | 文件行 + 波形/指标空态 | 提供更多样本后重导入 |
| 9 | `ERR_NO_VISIBLE_CURVES` | 请至少显示一条曲线 | 曲线列表 + 导出区 | 勾选 ref 或 fdk 后重试 |
| 10 | `ERR_EXPORT_FAILED` | 导出失败 | 导出对话框 + 日志 | 校验格式、线宽、路径和权限；保留设置重试 |
| 11 | `ERR_BRIDGE_DISABLED` | Bridge 功能未启用 | DSS 页 + Bridge 胶囊 | 查看生效配置路径；外部启用后重启/重载 |
| 12 | `ERR_BRIDGE_NOT_CONNECTED` | 尚未连接目标 | DSS 动作区 | 先连接再读写 |
| 13 | `ERR_BRIDGE_CONNECT_FAILED` | 目标连接失败 | DSS 连接表单 + 日志 | 检查 DSS、`.ccxml`、目标核后重连 |
| 14 | `ERR_BRIDGE_TIMEOUT` | 请求超时 | 当前 DSS 操作行 + 日志 | 检查连接后重试，必要时重连 |
| 15 | `ERR_BRIDGE_PROCESS_EXITED` | DSS 进程已退出 | DSS 全局错误条 + 胶囊 | 禁用读写并重新连接 |
| 16 | `ERR_BRIDGE_PROTOCOL_ERROR` | Bridge 响应协议异常 | DSS 全局错误条 + 日志 | 断开重连；复制详情诊断 |
| 17 | `ERR_SYMBOL_NOT_FOUND` | 未找到目标符号 | 对应符号行 | 刷新符号/核对目标程序后重试 |
| 18 | `ERR_TYPE_MISMATCH` | 写入值类型不匹配 | 新值字段行内 | 输入匹配 int/float 的有限数值 |
| 19 | `ERR_VALUE_OUT_OF_RANGE` | 写入值超出安全范围 | 新值字段 + 范围提示 | 改为上下限内的值 |
| 20 | `ERR_SYMBOL_READ_ONLY` | 该符号不可写 | 对应符号行 | 取消写入；核对白名单，不提供绕过 |
| 21 | `ERR_WRITE_CONFIRMATION_REQUIRED` | 写入需要明确确认 | 写入确认区 / MCP 日志 | 返回确认流程；显式确认后重新发起 |
| 22 | `ERR_UPDATE_INVALID_URL` | 更新地址无效 | 更新设置摘要 + 更新对话框 | 检查受支持的 HTTPS/本机 Mock URL；复制详情 |
| 23 | `ERR_UPDATE_CHECK_FAILED` | 检查更新失败 | 更新对话框 + 状态栏 + 日志 | 检查网络后重试；不阻塞启动 |
| 24 | `ERR_UPDATE_MANIFEST_INVALID` | 更新清单无效 | 更新对话框 + 日志 | 稍后重试；复制清单诊断，不开始下载 |
| 25 | `ERR_UPDATE_DOWNLOAD_FAILED` | 安装包下载失败 | 下载进度对话框 + 日志 | 检查网络/磁盘后重新下载 |
| 26 | `ERR_UPDATE_HASH_MISMATCH` | SHA-256 校验失败，安装已中止 | 校验结果对话框 + 日志 | 重新下载；复制详情；绝不启动安装器 |
| 27 | `ERR_UPDATE_CANCELLED` | 下载已取消 | 下载对话框 + 状态栏 | 关闭或重新下载；不当作崩溃 |
| 28 | `ERR_UPDATE_LAUNCH_FAILED` | 无法启动安装器 | 更新对话框 + 日志 | 重试启动；打开所在位置；复制详情 |

## 15. 图标与发布接入

- **[变更/冻结]** 运行时 PNG 为 `assets/icons/optiscope_icon.png`，必须 `256×256` 优化 PNG；2000×2000 母版移至 `assets/design/optiscope_icon_master.png` 且不随安装包分发。
- **[变更/冻结]** ICO 为 PNG 压缩 6 帧：`16/32/48/64/128/256`。运行时 PNG + ICO 合计严格 `<153600` 字节；目标 `60–90 KB`。
- QApplication、MainWindow、对话框、Alt+Tab、任务栏和安装器使用同一品牌图标链路；开发态缺 ICO 可回退 PNG，发布验收不可回退。
- 工具栏/Dock 图标为内置 SVG，经 `PySide6.QtSvg` 渲染；浅/深主题均人工检查 16 px 辨识度。本文不生成、不修改图标资产。
- **[实机待验证]** 6 帧是否齐全、压缩格式、总字节、Windows 任务栏缓存、125–200% DPI 下帧选择及 16/32 px 清晰度。

## 16. Liam 实现与阶段 2/3 验收清单

### 16.1 可直接实现项

- [ ] 主标题严格为 `OptiScope`；三并列页面用紧凑导航 + `QStackedWidget`。
- [ ] Bridge/MCP 胶囊可点击、可键盘激活、保留 `.text()` 兼容；`window.dss_panel`、`window.status_log_bar` 保留。
- [ ] 阶跃页五功能区全部为 QDockWidget，标题栏四操作、拖拽吸附、嵌套、标签、视图恢复和 layout v2 回退齐全。
- [ ] 正常最小窗口 `960×600`；使用 availableGeometry 一次性处理任务栏；实现受限屏幕降级和 warning。
- [ ] 基础 12px、24–26px 控件、24px 行高、1px 边框，无 Dock 内冗余 QGroupBox。
- [ ] 拖放/添加默认追加；单条/批量/Delete/右键删除及撤销后同步重建。
- [ ] fdk 2.4、选中 3.2、ref 2.6；四种冻结线型；全局与单线颜色/宽度/线型优先级明确并同步导出。
- [ ] 指标只显示可见 fdk；图例展开/仅 ref/隐藏三态与导出折叠选项联动。
- [ ] MCP 页显示 0.2.0、7 工具、豆包/Cursor JSON、标准 STDIO 参数与真实自检结果。
- [ ] 帮助菜单、关于、新版提示、进度/取消、校验失败、断网和安装器启动失败流程齐全。
- [ ] 底部日志与 DSS 历史使用本机 `HH:MM:SS`，Tooltip 为完整本地 ISO 偏移；协议 UTC 不变。
- [ ] 28 个冻结错误码集合精确一致，无新增协议码。
- [ ] 256×256 PNG 和 6 帧 ICO 接入职责按 §15 实现。

### 16.2 实机待验证清单

- [ ] 1280×720、1920×1080；100/125/150/200%；记录物理尺寸、DPR、geometry、availableGeometry、frameGeometry。
- [ ] 1080p@150% 可用高 672 的逐行预算无任务栏重复扣减、无重叠、关键控件可达。
- [ ] 200% availableGeometry 高度 <600 时按 §1.1 单列受限结果，不误报正常最小布局通过。
- [ ] Dock 折叠/最大化/还原/浮动/停靠/关闭、组拖动、四边吸附、嵌套、标签、离屏回退、焦点恢复。
- [ ] 键盘全路径、焦点环、Tooltip、accessibleName、屏幕阅读器基本朗读和深色主题。
- [ ] 12 条 fdk 持续交互性能、图例重建、指标过滤、Agg PNG/SVG 所见即所得。
- [ ] 豆包与 Cursor STDIO 接入、无 cwd 依赖、自检和 7 tools；性能/纯净 stdout 由阶段 2/3 契约测试判定。
- [ ] Mock 与真实 CCS/DSS 的连接、写入确认、读回和本地时区历史。
- [ ] Mock HTTP 更新：新版、无更新、断网、超时、取消、hash mismatch、启动失败与静默升级重启。
- [ ] PNG/ICO 字节与帧、标题栏/Alt+Tab/任务栏/安装器图标。

本规范是 v0.2 的增量实现依据；未明确变更的视觉、指标、解析、DSS 安全和导出规则继续沿用 `ui_spec_v1.0.md`。遇到本文与冻结契约不一致时，以冻结契约为准并回报 Arthur，不得在 UI 实现中自行扩展协议。
