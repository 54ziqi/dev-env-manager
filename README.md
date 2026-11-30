# 开发环境管理器 (DevBox)

> Windows 多版本开发环境管理器 —— 图形化下载、安装、切换 **Java / Node.js / Python / PHP / Maven / MySQL / Redis / Neo4j**，并为 MySQL / Redis / Neo4j 提供多实例服务化管理。

- **开发者**：子柒
- **许可证**：[MIT](./LICENSE)
- **平台**：Windows 10 / 11（x64）
- **版本**：2.0.1
- **技术栈**：Python 3（业务层仅标准库）+ PySide6（Qt 界面）· PyInstaller · NSIS · Authenticode 签名

🇬🇧 English version: [README.en.md](./README.en.md)

---

## 📥 下载

前往 [`release/`](./release/) 目录下载，**每个版本一个文件夹**（文件夹名即版本号，内含安装包与免安装版）：

- **安装包**：`release/<版本>/DevBox-Setup-<版本>.exe`（双击安装，可选目录）
- **免安装版**：`release/<版本>/DevBox-<版本>.zip`（解压后双击 `DevBox.exe` 直接运行）

版本历史见 [release/CHANGELOG.md](./release/CHANGELOG.md)。产物均已 Authenticode 签名（发布者 CN=子柒）。

## ✨ 主要特性

- **多版本共存与秒级切换**：每个版本独立安装在数据目录，通过 `shim` 转发脚本 + `shim.cfg` 实现全局命令透明代理；切换版本只改写配置，无需重装或改 PATH。
- **国内镜像优先下载**：多源候选（国内镜像在前、官方源兜底），支持断点续传、自动重试，下载后对压缩包做「合法性 + 关键文件」双重校验，防止装错包/损坏包。
- **MySQL 服务化管理**：按版本创建独立实例（独立端口 / 服务名 / 数据目录 / 配置目录），支持初始化实例、安装/启动/停止/卸载服务、修改与重置 root 密码、创建用户，并可从错误日志提取并一键复制初始临时密码；服务页「管理版本」下拉框独立选择实例，进入页面自动关联运行中的版本。
- **Redis 服务化管理**：按版本独立实例，支持安装/启停/卸载服务、设置内存上限（`maxmemory`）与访问密码（`requirepass`）；社区 6.x+ 构建以 `sc create` 注册服务（`RedisService.exe -c <conf>`），同样支持管理版本下拉与运行中版本自动关联。
- **Neo4j 服务化 + JVM 依赖管理**：按版本独立实例（独立 Bolt/HTTP 端口与 `NEO4J_CONF` 目录），支持初始化预设初始密码、安装/启停/卸载服务、修改密码、按官方流程重置密码、创建/查看数据库、打开浏览器；显式校验 Neo4j 版本与当前 JDK 的官方对应关系，并把 `JAVA_HOME` 注入服务进程，更换 JDK 后可「同步 JDK 到服务」。
- **全链路停旧启新**：设为当前 / 下拉快速切换 / 双击行 / 下载安装完成，任何版本切换路径都会先停止旧版本服务并清理残留进程，再启动新版本，避免端口与实例冲突。
- **彻底卸载 + 残留清理**：卸载版本时清理 Windows 服务、残留进程、安装目录、实例配置、下载缓存、激活标记与失效的用户环境变量（`*_HOME`），并在卸载前展示将被清理的残留清单。
- **运行时管理员权限**：启动即通过 UAC 申请管理员权限（清单 `requireAdministrator` + 运行时自提权双保障），确保服务安装/启停与系统 PATH 写入可用。
- **不占用 C 盘**：所有下载、解压版本、配置、日志统一存放在 `D:\环境管理\data`。
- **中文图形界面**：基于 PySide6（Qt Widgets），浅色 / 深色主题、自定义窗口图标、整行选中高亮（无点状焦点框）、密码可见切换等 UX 细节。

## 🗣️ 语言构成

仓库代码以 **Python 3** 为绝对主体（业务层仅用标准库、界面基于 PySide6），安装器由 **NSIS** 编写，版本切换 shim 由 **Batch / PowerShell** 脚本实现；文档为中英双语 Markdown。

| 语言 | 用途 | 占比（GitHub Linguist） |
|------|------|:--:|
| Python | 核心业务层（`app/`）、GUI（`app/ui/`）、构建脚本 | ~97.7% |
| NSIS | Windows 安装向导（`installer/DevBox.nsi`） | ~2.0% |
| Batchfile / PowerShell | shim 转发脚本（`shim_templates/`） | ~0.2% |

> 运行时零第三方依赖（仅 PySide6 为界面库）；构建依赖 PyInstaller。二进制安装包不入库，见各版本 Release 附件。

## 🧰 支持的环境

| 环境 | 说明 | 服务化管理 |
|------|------|:--:|
| Java | Eclipse Temurin (Adoptium) | — |
| Node.js | nodejs.org 官方发行 | — |
| Python | Windows 嵌入式发行版 | — |
| PHP | Windows NTS 版 | — |
| Maven | Apache 官方归档 | — |
| MySQL | 社区版 winx64 zip | ✅ 多实例服务 + 初始化 + 密码管理 |
| Redis | 官方版本号 + Windows 构建（tporadowski / MicrosoftArchive / redis-windows） | ✅ 多实例服务 + 内存 + 密码 |
| Neo4j | 官方 Windows zip（社区版 / 企业版，**需外部 JDK**） | ✅ 多实例服务 + JVM 依赖校验 + 初始密码/改密/重置 + 建库 |

## 🧩 Neo4j 专项说明

Neo4j 是项目里第一个**显式声明环境依赖**的工具：它是 Java 应用，Windows zip 发行包不含 JVM，服务器进程与 Windows 服务必须先有兼容的 JDK/JRE。

### 1. JVM 版本对应关系

依据 [Neo4j Operations Manual → System requirements](https://neo4j.com/docs/operations-manual/current/installation/requirements/) 的 Table 7「Neo4j version and JVM requirements」：

| Neo4j 版本 | 官方 JVM 要求 |
|---|---|
| 3.x | Java SE 8 |
| 4.x | Java SE 11 |
| 5.x | Java SE 17（5.14 / 5.26 LTS 另支持 21） |
| 2025.01 | Java SE 21 |
| 2025.10 及以后 | Java SE 21 / 25（Java 25 自 2025.10 起支持） |

官方原文：*"It is required to have a pre-installed, compatible Java Virtual Machine (JVM) to run a Neo4j instance. The minimum requirement is Java Runtime Environment (JRE)."* Windows 支持表列出 OracleJDK / ZuluJDK 21、25；DevBox 默认使用 Eclipse Temurin（同为 OpenJDK 兼容实现），若真机报 JVM 不兼容可换用官方列出的发行版。

**为什么不能只靠 `JAVA_HOME`**：shim 的全局 JDK 注入只在命令经 `shim\*.bat` 转发时生效；服务管理直接调用 `bin\neo4j.bat`，不经过 shim。因此 `app/neo4jsvc.py` 会为每个子进程显式注入 `JAVA_HOME` 与 `<JDK>\bin`。官方还说明服务安装后 Java 路径会固化在服务配置中，所以**更换 JDK 后必须点「同步 JDK 到服务」**（5.x+ 为 `windows-service update`，4.x 为 `update-service`）并重启。

### 2. 初始化、配置密码与重置

- 默认用户固定为 `neo4j`，初始化阶段不可更改。
- **推荐首次启动前预设**：DevBox 的「初始化并设初始密码」会在数据库第一次启动前调用命令；4.x 为 `neo4j-admin set-initial-password <pwd>`，**5.3 起为 `neo4j-admin dbms set-initial-password <pwd>`**（官方标注 *Introduced in 5.3*）。不预设则使用默认密码 `neo4j`，首次登录被强制修改。密码至少 8 位。
- **已知旧密码**：在 `system` 库执行 `ALTER CURRENT USER SET PASSWORD FROM 'old' TO 'new'`（Cypher 通过 stdin 传入，凭据走 `NEO4J_USERNAME` / `NEO4J_PASSWORD` 环境变量，不进命令行与日志）。
- **忘记密码**：按官方 [Password and user recovery](https://neo4j.com/docs/operations-manual/current/authentication-authorization/password-and-user-recovery/) 流程——停机 → 临时 `dbms.security.auth_enabled=false` 且仅允许 localhost → 执行 `ALTER USER neo4j SET PASSWORD '<new>'` → 停机 → **还原配置** → 启动。还原逻辑放在 `finally` 中，任何异常都不会把实例留在无认证状态。

### 3. 建库能力取决于版本

`CREATE DATABASE ... IF NOT EXISTS` 属于**企业版**功能，管理命令需在 `system` 库执行。官方 [Database administration](https://neo4j.com/docs/operations-manual/current/database-administration/) 明确：*"Installations of Community Edition can have exactly **one** standard database"*，另有内置的 `system` 库。因此社区版直接使用默认的 `neo4j` 库即可，DevBox 会对社区版「创建数据库」给出说明而不执行命令；企业版版本号带 `-enterprise` 后缀。

### 4. 下载源与官方命令分代

- 官方直链形如 `https://dist.neo4j.org/neo4j-community-2026.10.2-windows.zip`。实测该域名的 CloudFront **按地区拦截中国大陆（HTTP 403）**，且无可靠国内镜像。可在「设置 → Neo4j 下载源」填写可达的镜像/代理根地址，或到 [Deployment Center](https://neo4j.com/deployment-center/) 手动下载后用「导入本地 zip」。
- Windows 服务命令也分代：4.x 为 `neo4j install-service|uninstall-service|update-service`，5.x 起为 `neo4j windows-service install|uninstall|update`；`start/stop/restart/status/console` 通用。官方 Windows 服务名固定为 `neo4j`，因此同一时间只能有一个版本注册服务，切换版本会自动停旧卸旧、装新启新。

## 🚀 快速开始

### 作为普通用户使用

1. 下载并运行 `DevBox-Setup.exe`，选择安装位置（建议非系统盘，如 `D:\DevBox`）。
2. 首次启动会弹出 UAC 请求管理员权限，请允许。
3. 在左侧选择环境 → 「下载新版本」刷新并下载 → 「已安装版本」中「设为当前」即可。
4. 新开一个命令行窗口，`java -version` / `node -v` / `mvn -v` 等命令即指向所选版本。

### 从源码运行

```bash
# 需要 Python 3.9+ 与 PySide6
pip install -r requirements.txt
python devbox.py
```

> 业务层零第三方依赖（仅标准库）；界面依赖 PySide6，`requirements.txt` 中的 `pyinstaller` 仅用于打包。

## 🛠️ 构建与测试

```bash
pip install -r requirements.txt   # 仅打包需要（PyInstaller）

python build.py --clean           # 完整流水线：PyInstaller 打包 → 签名 → zip → NSIS 安装包 → 签名
python build.py --no-nsis         # 不生成 NSIS 安装包
python build.py --nsis-only       # 仅重新生成安装包（复用已有 dist 产物）

python -m unittest tests.test_devbox   # 业务回归测试
python -m unittest tests.test_neo4j    # Neo4j / JDK 依赖回归测试
python -m unittest tests.test_ui       # UI 交互测试（offscreen，无需显示器）
```

构建产物位于 `dist/`：`DevBox/`（绿色目录版）、`DevBox.zip`、`DevBox-Setup.exe`（已 Authenticode 签名，发布者 CN=子柒）。

## 🖥️ 界面说明

| 标签页 | 功能 |
|--------|------|
| 已安装版本 | 列出该环境已安装版本；单击选中整行浅蓝高亮、当前版本浅绿加粗；「设为当前」/ 下拉快速切换 / 双击切换；导入本地 zip；扫描系统环境；卸载版本（含残留清理） |
| 下载新版本 | 刷新在线版本列表、下载并安装（安装完成自动设为当前并停旧启新） |
| MySQL 服务 | 「管理版本」下拉自动关联运行中实例；初始化实例、安装/启停/卸载服务、修改/重置 root 密码、创建用户、查看临时密码 |
| Redis 服务 | 「管理版本」下拉自动关联运行中实例；安装/启停/卸载服务、设置内存上限、设置访问密码 |
| Neo4j 服务 | 展示所需 JDK / 当前 JDK / 兼容性；初始化设初始密码、安装/启停/重启/卸载服务、同步 JDK 到服务、修改/重置密码、创建/查看数据库、打开浏览器 |
| 设置 | 运行时目录 / Shim 目录、下载源（国内镜像 / 官方）、Neo4j 下载源、下载代理（绕开地域封锁）、界面主题 |

## 🗂️ 数据存储

所有数据默认位于 `D:\环境管理\data`（D 盘不可用时回退到程序所在目录的 `data`）：

```
D:\环境管理\data\
├── box.json          # 配置：已安装/当前版本、目录、镜像偏好、主题
├── runtimes\<tool>\<ver>\   # 各版本安装目录
├── cache\            # 下载缓存 zip
├── shim\             # shim 转发脚本与 shim.cfg
├── mysql\<ver>\      # MySQL 实例配置（my.ini）
├── redis\<ver>\      # Redis 实例配置（redis.conf）
├── neo4j-instances\<ver>\  # Neo4j 实例目录（neo4j.conf / data / logs）
└── logs\
```

## 🔐 权限与安全

- 服务安装/启停、系统 PATH 写入需要管理员权限，程序启动即申请 UAC 提权。
- 密码等敏感信息在日志与界面中做掩码处理，绝不回显明文。
- 卸载来源为「系统」的版本时，仅移除 DevBox 登记，**绝不删除系统安装目录或系统自带服务**。

## 🏗️ 架构（`app/`）

| 模块 | 职责 |
|------|------|
| `config.py` | 配置层：`box.json` 加载/默认合并/原子保存、安装记录读写 |
| `providers.py` | 各环境版本源：列版本、构造下载 URL、镜像、解压后处理 |
| `downloader.py` | 下载与解压：分块下载、断点续传、多源回退、zip 校验、路径遍历防护 |
| `env.py` | 用户级环境变量同步（`JAVA_HOME` 等），失效项清理 |
| `shim.py` | 生成 shim 转发脚本与 `shim.cfg`，维护系统 PATH |
| `systemscan.py` | 只读扫描系统已安装环境 |
| `deps.py` | 环境依赖建模：工具版本 → 允许的 JDK 主版本、校验与 `JAVA_HOME` 注入 |
| `mysqlsvc.py` | MySQL 多实例服务管理（初始化/服务/密码/建用户/切换） |
| `redissvc.py` | Redis 多实例服务管理（服务/内存/密码/切换） |
| `neo4jsvc.py` | Neo4j 多实例服务管理（JVM 校验/初始化/服务/密码/建库/切换） |
| `uninstall.py` | 版本卸载与残留清理 |
| `ui/` | PySide6 图形界面：主窗口 / 六个页面 / 对话框 / 主题令牌 / 线程桥 |
| `devbox.py` | 程序入口：提权、引导、启动界面 |

## ❓ 常见问题

- **命令没切换到新版本？** 请关闭所有已打开的 cmd 窗口后重新打开（PATH 变更需新进程生效）。
- **Neo4j 启动/安装服务被拒绝？** 多为 JDK 不满足：到「Neo4j 服务 → 检查 JDK 依赖」查看该版本要求的 Java 主版本，并在左侧 Java 切换为兼容版本；更换 JDK 后点「同步 JDK 到服务」。
- **Neo4j 下载一直失败 / 403？** 官方 `dist.neo4j.org` 在中国大陆被 CloudFront 按地区拦截。三种绕开方式：① 在「设置 → 下载代理」填写可访问外网的 HTTP 代理（如 `http://127.0.0.1:7890`），本机经代理直连官方源；② 到 Deployment Center 手动下载 Windows zip 后用「导入本地 zip」；③ 在「设置 → Neo4j 下载源」填可达的镜像/代理根地址。
- **Neo4j 社区版不能建库？** 正常：官方规定社区版只能有一个 standard database，直接用默认的 `neo4j` 库；多库需企业版。
- **Neo4j 报「Config file does not exist / Couldn't find prunsrv file」？** Neo4j 官方启动器在**非 ASCII（如中文）安装路径**下会把路径转义成 `\uXXXX` 字面量再用，属其自身缺陷。v2.0.1 起已自动处理：首次对 Neo4j 执行服务操作时在 `%ProgramData%\DevBox\neo4j-<摘要>` 建立 ASCII 目录联接（junction，无需管理员权限），全部传给 Neo4j 的路径（环境变量/命令行/conf 内目录）自动走联接；界面上相关目录显示为联接路径，实际数据仍落盘在原 runtime 目录。
- **服务相关操作失败？** 确认已以管理员身份运行（程序会自动请求提权）。
- **MySQL/Redis 配置里的中文路径乱码？** `my.ini` / `shim.cfg` 按系统 ANSI(GBK) 写入；`redis.conf` 随构建类型选择编码（3.x–5.x 移植版 GBK、6.x+ 社区构建 UTF-8），以匹配原生程序读取路径的方式。
- **Redis 提示「服务名无效」？** 服务尚未安装时请先点「安装服务」；社区 6.x+ 构建通过 `sc create` 注册，若曾以旧版本安装失败请先「卸载服务」再重装。

## 📝 开源许可

本项目基于 [MIT License](./LICENSE) 开源。

© 2026 子柒
