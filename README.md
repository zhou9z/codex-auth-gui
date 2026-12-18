# Codex Auth GUI

> 个人自用项目 · 由 **DeepSeek-V4.1-Flash-1214** 制作

基于 [Loongphy/codex-auth](https://github.com/Loongphy/codex-auth) 的 Windows 桌面图形管理工具，通过图形界面管理本机 `codex-auth` 的账号与额度、启动/重启官方 Codex 客户端，并为 Codex 工作区提供本地备份保护。

本项目为个人自用工具，按本人使用需求开发，不保证通用性、完整性与持续维护，按“现状”提供。

- 原项目：<https://github.com/Loongphy/codex-auth>
- JSON 接口文档：<https://github.com/Loongphy/codex-auth/blob/main/docs/json-api.md>
- 本仓库地址：<https://github.com/zhou9z/codex-auth-gui>
- 开发提示词：[docs/PROMPT.md](docs/PROMPT.md)
- 当前适配版本：`codex-auth 0.4.1`（`schema_version = 1`）

---

## 一、快速开始

### 方式 A：直接运行打包好的 EXE（推荐）

如果本地已有 `dist/CodexAuthGUI.exe`，双击即可启动，无需安装 Python。  
从 GitHub 克隆源码时，`dist/` 不纳入 Git，请运行 `build.bat` 自行打包（或从仓库 Releases 下载已构建的 EXE）。

### 方式 B：一键脚本（源码运行）

1. 双击 `install.bat`（安装依赖，首次需要联网）。
2. 双击 `run.bat` 启动图形界面。

> `run.bat` 在未检测到 `.venv` 时会自动调用安装脚本。

### 方式 C：手动命令

```powershell
# 1. 安装依赖
.\scripts\install.ps1

# 2. 启动（无控制台窗口）
.\scripts\run.ps1
# 或
.\.venv\Scripts\python.exe run.py

# 3. 打包 EXE
.\scripts\build.ps1
```

### 运行前提

| 组件 | 说明 |
| --- | --- |
| Windows 10 / 11 | 支持高 DPI 与系统缩放 |
| Python 3.10+ | 仅源码运行/打包时需要；EXE 自带运行环境 |
| `codex-auth` | 必须已安装：`npm install -g @loongphy/codex-auth`（程序会自动探测 npm 全局目录与 PATH） |
| `codex` CLI | 推荐安装：`npm install -g @openai/codex`；用于“添加账号”登录流程与读取登录状态 |
| `curl` | 使用默认“API 刷新”模式时由 `codex-auth` 调用；没有 curl 时程序会自动回退到本地数据并提示 |
| 官方 Codex 客户端 | 可选；检测到 `OpenAI.Codex` MSIX 应用后支持一键启动/重启 |

---

## 二、功能特性

### 1. 账号管理

- 显示所有已保存账号（昵称、邮箱、订阅类型），高亮当前正在使用的账号。
- 添加新账号：调用 `codex-auth login` 或 `codex-auth login --device-auth`，实时显示登录输出与登录链接/设备码。
- 一键切换账号：调用 `codex-auth switch <account_key> --json --no-restart-daemon`。
- 切回上一个账号：调用 `codex-auth - --json --no-restart-daemon`。
- 修改/清除昵称：调用 `codex-auth alias set/clear`。
- 移除账号：必须勾选确认项后才会执行，调用 `codex-auth remove <account_key> --json`。

### 2. 额度监控

- 5 小时剩余额度、每周剩余额度进度条。
- 额度颜色规则：剩余 ≥ 50% 绿色（充足），20%–50% 橙色（较低），< 20% 红色（即将用尽）；未知/过期数据为灰色。
- 显示恢复时间与实时倒计时、订阅到期时间、登录状态、数据最后刷新时间。
- 显示每个账号的**可用重置额度（reset credit）数量**与最早到期时间；总数来自 `list --json` 的 `reset_credits` / `reset_credit`，缺失时显示“未知”，不编造数据。
- **手动使用重置额度**：点击“使用重置”后弹出确认框，展示可用数量、最早到期卡片与风险说明，必须勾选确认项后才会调用 `codex-auth reset <account_key> --json`，消耗最早过期的 1 张重置额度卡。不提供任何自动重置、定时消耗或自动轮换功能。
- 数据缺失或刷新失败时显示“未知”，不编造任何数值；快照超过 `resets_at` 后标记为“已到重置时间（数据待刷新）”。
- 手动刷新 + 可配置的低频自动刷新（1/5/15/30/60 分钟）。
- 两种刷新方式可选：
  - **API 刷新（默认）**：沿用 `codex-auth list --json` 的默认行为，由其向 OpenAI 读取最新用量。
  - **仅本地数据**：使用 `codex-auth list --json --skip-api`，不发起网络请求，可能滞后。

### 3. Codex 客户端联动

- 自动探测官方 `OpenAI.Codex`（MSIX 应用）的安装位置与运行状态（每 5 秒轮询）。
- 一键启动客户端（通过 `shell:AppsFolder\<PackageFamilyName>!App`）。
- 账号切换成功或新账号登录后，弹窗提示需要重启客户端，并明确提醒**先保存正在进行的任务**；由用户选择“立即重启客户端 / 稍后手动重启”。
- 重启前检查客户端是否运行，关闭后重新启动，失败时显示明确错误。
- 切换账号使用 `--no-restart-daemon`，只做非破坏性的凭证重载，绝不重启可能中断会话的守护进程。
- 不启用 `codex-auth app` 实验性热切换功能；不实现自动账号轮换或规避平台限制的功能。

### 4. 工作区保护（备份 / 恢复）

- 本地备份 Codex 工作区（默认 `~/.codex`，尊重 `CODEX_HOME`）：
  - 历史会话：`sessions/`、`archived_sessions/`
  - 会话索引：`session_index.jsonl`、`sqlite/*.db`
  - 工作区配置：`config.toml`、`AGENTS.md`
  - 状态数据库：`state_*.sqlite`、`thread_history_*.sqlite`、`goals_*.sqlite`、`memories_*.sqlite`、`turn_metadata_*.sqlite`
- SQLite 数据库使用 SQLite 在线备份 API 生成一致性快照，支持正在被客户端占用的 WAL 数据库。
- **默认排除登录凭证与其他敏感数据**：`auth.json*`、`accounts/`、`registry.json`、`.sandbox-secrets/`、`.sandbox*`、`*.lock`、`*.guard`、`cache/`、`plugins/` 等。
- 若 `config.toml` / `AGENTS.md` 中检测到疑似密钥/令牌字段，对应类别**默认不勾选**并显示警告；只有用户显式勾选才会纳入备份。
- 备份包含 `manifest.json`（每个文件的大小、SHA-256、类别、SQLite 完整性检查结果等）。
- 支持查看备份时间、大小、路径；支持**完整性校验**（缺失/大小不一致/SHA-256/SQLite `quick_check`/清单外多余文件）。
- 恢复必须经过**预览与显式确认**：展示新增/覆盖/跳过明细，要求勾选风险确认；若 Codex 客户端正在运行则禁止恢复。
- 恢复前自动为当前工作区创建一份“恢复前安全备份”；恢复时只覆盖/补齐备份中列出的文件，不删除工作区中多出来的历史文件；同时清理被恢复 SQLite 数据库对应的旧 `-wal`/`-shm`。
- 恢复时会再次拒绝任何受保护路径、路径穿越或未知类别，登录凭证永远不在备份与恢复范围内。
- 界面明确提示**账号隔离机制**：Codex 按登录账号隔离显示历史对话，切换账号不会删除原有数据，本工具不修改会话归属或历史对话。

### 5. 系统托盘

- 关闭窗口可最小化到系统托盘（可在设置中关闭）。
- 托盘提示实时显示当前账号与 5 小时/每周剩余额度。
- 托盘菜单：查看额度（各账号概览）、打开主界面、启动 Codex 客户端、立即刷新数据、退出。
- 可选开机自启动（写入当前用户 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`）。
- 可选额度恢复通知：检测到 5 小时/每周额度重置恢复时弹出系统通知。

### 6. 界面

- 左侧导航：总览、账号管理、工作区备份、设置、关于。
- 默认深色主题，支持浅色主题与跟随系统；黑、深灰、白为主配色，卡片式布局、细边框、适度圆角。
- 默认窗口约 1000 × 680，可自由缩放；支持高 DPI。
- 简体中文界面。

---

## 三、项目目录结构

```
CodexAuthGUI/
├── app/
│   ├── __init__.py            # 版本与应用名
│   ├── __main__.py            # python -m app 入口
│   ├── main.py                # 应用入口（QApplication、主题、托盘、控制器）
│   ├── controller.py          # 状态管理、串行任务调度、业务编排
│   ├── paths.py               # 资源与数据路径
│   ├── core/                  # 核心逻辑（不依赖 Qt）
│   │   ├── cli.py             # codex-auth 探测与调用、JSON 接口解析
│   │   ├── errors.py          # 异常与中文错误码映射
│   │   ├── models.py          # JSON 数据模型与格式化
│   │   ├── service.py         # 账号服务层（API 失败回退本地）
│   │   ├── codex_client.py    # 官方 Codex 客户端探测/启动/重启
│   │   ├── backup.py          # 工作区备份、校验、恢复预览与执行
│   │   ├── settings.py        # 设置持久化与开机自启动
│   │   ├── redaction.py       # 日志敏感信息脱敏
│   │   └── logging_setup.py   # 滚动日志（自动脱敏）
│   ├── resources/             # 图标与 SVG 资源
│   └── ui/
│       ├── theme.py           # 深浅主题配色与全局 QSS
│       ├── icons.py           # 内联 SVG 图标与主题色绑定
│       ├── widgets.py         # 卡片、徽章、进度条、开关、流式布局等
│       ├── dialogs.py         # 重命名/移除确认/切换成功/登录/恢复预览/进度对话框
│       ├── main_window.py     # 主窗口与全局信号协调
│       ├── tray.py            # 系统托盘
│       └── pages/
│           ├── overview.py    # 总览
│           ├── accounts.py    # 账号管理
│           ├── backup.py      # 工作区备份
│           ├── settings_page.py # 设置
│           └── about.py       # 关于
├── scripts/
│   ├── install.ps1            # 依赖安装脚本
│   ├── run.ps1                # 一键启动脚本
│   ├── build.ps1              # 一键打包脚本
│   └── make_icon.py           # 生成 logo.ico / logo.png
├── tests/                     # pytest 自动化测试（全部模拟数据）
├── docs/
│   └── PROMPT.md              # 驱动本项目开发的原始提示词
├── install.bat / run.bat / build.bat
├── run.py                     # 源码启动入口
├── requirements.txt / requirements-dev.txt
├── dist/CodexAuthGUI.exe      # 本地打包产物（不纳入 Git，可由 build.bat 生成）
├── LICENSE                    # Unlicense（公有领域）
└── README.md
```

---

## 四、与原项目的命令/接口对应

程序只调用本机已安装的 `codex-auth`，不重复实现任何认证逻辑、不读取/保存/上传 Token：

| 功能 | 实际调用 |
| --- | --- |
| 探测与版本 | `codex-auth --version` |
| 账号与用量列表 | `codex-auth list --json` 或 `codex-auth list --json --skip-api` |
| 切换账号 | `codex-auth switch <account_key> --json --no-restart-daemon` |
| 切回上一个账号 | `codex-auth - --json --no-restart-daemon` |
| 移除账号 | `codex-auth remove <account_key> --json` |
| 修改昵称 | `codex-auth alias set <account_key> <alias>` / `codex-auth alias clear <account_key>` |
| 使用重置额度 | `codex-auth reset <account_key> --json`（仅手动点击并二次确认后调用，消耗最早过期的 1 张重置卡） |
| 添加账号 | `codex-auth login` / `codex-auth login --device-auth`（流式显示输出） |
| 登录状态 | `codex login status`（只解析文字结果，失败显示“未知”） |
| 启动/重启客户端 | 通过 MSIX `shell:AppsFolder\...!App` 启动官方客户端；不修改客户端文件 |

- 所有 CLI 请求通过 `QThreadPool(maxThreadCount=1)` 串行执行，避免并发修改认证状态。
- 子进程均带超时；超时/退出码/JSON 错误码/版本不兼容均转换为中文提示并写入脱敏日志。
- `codex-auth` 列表接口返回的 `schema_version` 必须为 `1`；未知字段会被忽略，未知枚举使用兜底展示。

---

## 五、测试

全部测试使用 `tests/fake_codex_auth.py` 模拟 CLI 与临时目录中的模拟工作区，**不会使用真实账号凭证，也不会修改真实工作区**：

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
```

当前覆盖（80 项）：

- JSON 契约解析、额度等级、格式化、登录状态、额度恢复检测
- 重置额度：可用数量/最早到期解析、`reset_credits` 缺失时显示未知、`reset --json` 结果解析、`already_redeemed` 与错误码映射
- CLI 探测、超时、版本不兼容、错误码、切换/切回/移除/昵称/手动重置
- 服务层 API → 本地回退
- 备份：敏感路径过滤、密钥扫描、默认排除、SQLite WAL 快照、完整性校验、篡改检测
- 恢复：预览统计、确认前安全检查、受保护路径与路径穿越拦截、恢复前安全备份、额外文件不删除、WAL/SHM 清理
- 设置持久化与开机自启动命令
- 界面冒烟：总览/账号/备份/设置/关于页面渲染、主题切换、设置联动、登录流程（模拟 CLI QProcess）、任务串行化
- 手动重置界面流程：可用数量展示、按钮禁用状态、二次确认对话框、重置成功后刷新、失败错误提示、不修改激活账号

---

## 六、数据目录与日志

| 内容 | 默认位置 |
| --- | --- |
| 设置 | `%LOCALAPPDATA%\CodexAuthGUI\settings.json` |
| 日志（自动脱敏，1MB × 4 滚动） | `%LOCALAPPDATA%\CodexAuthGUI\logs\app.log` |
| 默认备份目录 | `%LOCALAPPDATA%\CodexAuthGUI\backups`（可在设置/备份页更改） |

可通过环境变量 `CODEX_AUTH_GUI_HOME` 覆盖应用数据目录，`CODEX_HOME` 指定 Codex 工作区目录。

日志格式化器会自动脱敏 JWT、`sk-*` 密钥、Bearer Token、`token/access_token/...` 键值以及邮箱（`ha***@example.com`）。

---

## 七、安全说明与已知限制

- 所有账号操作通过已验证的 `codex-auth` 命令完成；本程序不直接读取、展示、上传或记录账号 Token，不自行实现登录凭证存储机制。
- 不使用第三方代理或遥测服务；除 `codex-auth` 自身默认的用量 API 刷新外无任何对外网络请求。
- 用量显示依赖 `codex-auth` 返回的数据；网络失败或数据缺失时保留上次缓存并显示“未知/过期”，不编造数值。
- 备份仅保存在本机；若你显式勾选包含疑似密钥的“工作区配置”，备份中会原样包含这些配置，请妥善保管备份目录。
- 恢复工作区数据库前必须先退出 Codex 客户端；程序会检测并阻止在客户端运行时恢复。
- 不启用实验性热切换（`codex-auth app`），切换/登录后需要重启 Codex 客户端生效。
- 使用重置额度（`codex-auth reset`）是唯一会修改服务端状态的调用：必须手动点击并在确认框中勾选确认，程序不会自动消耗、定时消耗或自动轮换。原项目声明该请求可能被 OpenAI 检测并带来账号或条款风险，是否使用由你自行判断。
- 本项目为个人自用的第三方图形界面工具，与 OpenAI 及 Loongphy 无官方关联，按“现状”提供，使用风险自负。

---

## 八、常见问题

**1. 提示“未找到 codex-auth”**  
在 PowerShell 执行 `npm install -g @loongphy/codex-auth`，然后点击“重新检测”。

**2. 提示“版本不兼容”**  
升级后重试：`npm install -g @loongphy/codex-auth`（需要支持 `--json` 接口的版本，当前验证版本 0.4.1）。

**3. 用量显示“登录可能已过期（HTTP 401）”**  
在终端执行 `codex-auth login` 重新登录对应账号，或重新添加账号；程序会继续显示缓存数据并标注刷新失败。

**4. 切换账号后原有对话不见了**  
这是 Codex 的账号隔离机制，历史对话按账号隔离显示，原数据并未删除；切换回原账号即可查看。程序不会修改或删除历史数据。

**5. 恢复前需要做什么**  
先完全退出 Codex 客户端（包括系统托盘进程），在恢复预览页确认变更并勾选确认项。恢复前程序会自动创建安全备份。

**6. 使用重置额度需要注意什么**  
程序只显示 `codex-auth list --json` 返回的可用重置额度数量；数量为 0 或“未知”时按钮不可用。点击“使用重置”后需在确认框中勾选“我确认消耗 1 次重置额度（不可撤销）”才会调用 `codex-auth reset <account_key> --json`，默认消耗最早过期的 1 张卡。该操作会修改服务端状态、通常不可撤销，请确认确实需要后再操作。

**7. 卸载**  
关闭程序（托盘菜单“退出”），删除 `CodexAuthGUI.exe` 或项目目录；如开启过开机自启动，请在设置中关闭，或删除注册表项 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\CodexAuthGUI`。可按需删除 `%LOCALAPPDATA%\CodexAuthGUI` 下的设置、日志与备份。

---

## 九、开源协议与制作信息

- **项目定位**：个人自用项目，不提供技术支持或兼容性承诺
- **制作模型**：DeepSeek-V4.1-Flash-1214
- **开发提示词**：[docs/PROMPT.md](docs/PROMPT.md)
- **开源协议**：Unlicense（公有领域），详见 [LICENSE](LICENSE)
- **致谢**：感谢 [Loongphy/codex-auth](https://github.com/Loongphy/codex-auth) 提供的命令行工具与 JSON 接口文档。
- 本项目为个人自用的第三方图形界面工具，与 OpenAI 及 Loongphy 无官方关联。
