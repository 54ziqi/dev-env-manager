# 版本发布 / Releases

本目录存放 DevBox 的**可分发产物**，文件名带版本号，便于下载与后续升级管理。

## 下载与使用

每个版本一个文件夹，安装包与免安装版放在同一目录下（目录名即版本号）：

| 类型 | 文件 | 说明 |
|------|------|------|
| 安装包 | `release/<版本>/DevBox-Setup-<版本>.exe` | NSIS 安装程序，双击安装，可选安装目录，创建快捷方式与卸载入口 |
| 免安装版 | `release/<版本>/DevBox-<版本>.zip` | 解压后**双击 `DevBox.exe` 直接运行**（绿色便携版） |

例如 `release/1.0.2/` 下同时包含 `DevBox-Setup-1.0.2.exe` 与 `DevBox-1.0.2.zip`。

> 两者均已 Authenticode 签名（发布者 CN=子柒）。首次运行会请求管理员权限（服务/PATH 操作所需）。

## 版本管理约定

- 产物统一归档到 `release/<semver>/`，同一版本目录内**同时**包含安装包与免安装版。
- 归档由 `build.py` 的 `step_publish` 自动完成；版本号单一来源为 `app/ui/constants.py` 的 `APP_VERSION`，
  并由构建脚本注入 NSIS（`/DAPP_VERSION`），不需要再手动改 `.nsi`。
- 每次升级：改 `APP_VERSION` → 在下方追加版本条目 → 运行 `python build.py`（自动写入 `release/<新版本>/`）。
- 版本号同时体现在：应用「关于」对话框、安装向导欢迎页与文件属性（`VIProductVersion`）、`release/<版本>/` 目录名。

---

## v2.0.1 (2026-11-14)

**修复**：Neo4j 在中文安装路径下无法安装/启动服务的问题。

- **根因**：Neo4j 官方 Windows 启动器（Bootloader 与 PowerShell 模块）在处理非 ASCII
  安装路径时，会把路径转义成 `\uXXXX` 字面量再使用，导致「Config file does not exist」
  「Couldn't find prunsrv file」「Neo4j service is not installed」等假性文件缺失错误。
  实测 Java 本身处理中文路径完全正常（最小用例验证），缺陷位于 Neo4j 的参数重组环节；
  `bin\tools\prunsrv-amd64.exe` 实际存在。
- **修复（ASCII 路径桥接）**：凡传给 Neo4j 的路径——环境变量 `NEO4J_HOME`/`NEO4J_CONF`、
  命令行（bat 所在目录、工作目录）以及写入 `neo4j.conf` 的 `server.directories.*`——
  一律先映射到 `runtime_dir` 的 ASCII 目录联接（junction，建在
  `%ProgramData%\DevBox\neo4j-<摘要>`，无需管理员权限）；bridge 建立失败时回退真实路径。
  Python 自身的文件读写（写 conf、扫描、卸载清理）仍使用真实路径。
- 端到端验证：真实环境（`D:\环境管理\data`）下安装服务 → 启动 → 状态「运行中」→
  HTTP 7474 返回 200、Bolt 7687 就绪。
- 测试：`tests/test_neo4j.py` 新增 `AsciiBridgeTestCase`（7 例：检测/跳过/环境变量桥接/
  conf 路径桥接/命令桥接/回退/失效重建），共 43 例全 OK。
- 已知限制：日志与界面上显示的 Neo4j 数据目录将以桥接路径
  （`C:\ProgramData\DevBox\neo4j-<摘要>\...`）呈现，实际数据仍落盘在原 runtime 目录。

---

## v2.0.0 (2026-11-14)

**重大版本**：新增 Neo4j 支持（第八种环境）、环境依赖建模、多实例服务管理，并重做安装向导界面。
产物：`release/2.0.0/DevBox-Setup-2.0.0.exe`（安装版）与
`release/2.0.0/DevBox-2.0.0.zip`（免安装版），均已 Authenticode 签名。

- **新增 `app/deps.py`**：首次在业务层显式建模「工具版本 → 所需 JDK 主版本」。依据
  [Neo4j Operations Manual / System requirements](https://neo4j.com/docs/operations-manual/current/installation/requirements/)
  Table 7：3.x→8、4.x→11、5.x→17（5.14/5.26 LTS 另支持 21）、2025.01→21、2025.10+→21/25。
  提供依赖校验与 `JAVA_HOME` / `PATH` 注入——shim 的全局注入只覆盖转发脚本，
  直接调用 `bin\neo4j.bat` 必须由服务层注入。
- **新增 `app/neo4jsvc.py` + 「Neo4j 服务」页签**：版本独立实例（Bolt/HTTP 端口、
  `NEO4J_CONF` 目录）、安装/启停/重启/卸载服务、按官方分代命令（4.x
  `install-service` vs 5.x+ `windows-service install`）、「同步 JDK 到服务」
  （`windows-service update`）、切换版本停旧卸旧启新、卸载残留清理。
- **初始化与密码**：默认用户固定 `neo4j`；首次启动前预设初始密码（4.x
  `set-initial-password`，5.3+ `dbms set-initial-password`）；已知旧密码用
  `ALTER CURRENT USER SET PASSWORD FROM ... TO ...`；忘记密码按官方
  Password and user recovery 流程临时禁用认证、仅 localhost，并用 `finally`
  保证还原 `neo4j.conf`。密码通过环境变量与 stdin 传递，不进命令行与日志。
- **建库版本差异**：社区版按官方「exactly one standard database」拒绝
  `CREATE DATABASE` 并给出说明，企业版才执行 `CREATE DATABASE ... IF NOT EXISTS WAIT`。
- **下载兜底**：`dist.neo4j.org` 对中国大陆返回 CloudFront 403，官方无国内镜像；
  支持「设置 → Neo4j 下载源」自定义根地址，并在下载失败时提示手动下载 + 导入 zip。
- **测试**：新增 `tests/test_neo4j.py`（27 个用例），修正 `tests/test_ui.py` 中
  页签数量硬编码断言，改为按 `TAB_TITLES` 长度校验。全量 `171 tests OK`。
- **安装向导界面重做**：
  - 修复欢迎页 / 目录页 / 完成页的 `\r\n` 被**字面显示**——NSIS 字符串换行必须写
    `$\r$\n`，旧脚本沿用了 C 风格转义，界面上直接出现 `\r\n` 字符。
  - 新增品牌位图 `installer/wizard.bmp`（164×314，欢迎页 / 完成页）与
    `installer/header.bmp`（150×57，页头），替换 NSIS 默认的 `win.bmp` / `nsis.bmp`；
    由新增的 `installer/make_bitmaps.py` 可重复生成。
  - 文案同步到 8 种环境与 Neo4j JDK 依赖提示；新增目录页「数据目录独立、重装不清除」
    说明、卸载确认页「不删除已下载环境」说明；自定义窗口标题与底部品牌文字。
  - `.onInit` 检测主程序是否正在运行，提示文件占用风险（默认退出，允许自行继续）。
  - 新增 `tools/verify_installer_ui.py`：真实运行安装向导，逐页截图 + 采集控件文本，
    并校验注册表、快捷方式、随包文档与版本一致性（支持 `--no-install` 只查界面）。
- **Neo4j 下载被地域封锁的可用解法（代码层）**：
  - 新增「设置 → 下载代理」：填入可访问外网的 HTTP 代理（如 `http://127.0.0.1:7890`），
    `app/downloader.py` 通过 `set_proxy` 经 `urllib` 的 `ProxyHandler` 转发所有下载，
    绕开 CloudFront 地区封锁；留空则尊重系统 `HTTP_PROXY`/`HTTPS_PROXY` 环境变量。
  - 修复 `guess_version_from_name`：导入本地 zip 时能正确从
    `neo4j-community-5.26.33-windows.zip` 提取 `5.26.33-community` 这类干净版本号
    （此前会把整个文件名主体当版本，导致 Neo4j 的 JDK 依赖校验与服务命令分代失效）。

---

## v1.0.2 (2026-11-14)

服务页交互重构与 Redis 服务注册修复。

- **修复 Redis「服务名无效」(NET HELPMSG 2185)**：社区 6.x+ 构建的 `RedisService.exe`
  仅是服务运行包装器，不认 `install/--service-name` 子命令，旧实现导致服务从未注册成功。
  改为官方注册方式 `sc create <名> binpath="RedisService.exe -c <conf>" start= auto`，
  卸载走 `sc delete`；真机验证 7.4.5 安装→启动→运行中→PONG 全链路通过。
- **未安装服务的友好提示**：MySQL/Redis 启动/停止在服务未安装时不再抛 2185 原始错误，
  改为「服务 X 尚未安装，请先点击『安装服务』」。
- **服务页「管理版本」下拉框**：MySQL/Redis 服务页不再依赖左侧列表选中行，
  进入页签自动关联**运行中**的版本（无运行中则回退当前版本），下拉手动切换仅改变管理实例。
- **全链路停旧启新**：下载安装完成自动设为当前时同样触发「停旧服务+清残留+启新」，
  补齐此前缺失的切换路径。
- **列表选中视觉统一**：单击选中整行浅蓝背景、去掉单元格点状焦点框；
  当前版本行保持浅绿加粗且不被选中色覆盖；刷新后保留选中行。
- **密码对话框修复与优化**：「显示」勾选移到输入框右侧垂直居中（修复嵌套布局错位）；
  对话框宽度按最长标签自适应，长中文标签不再被裁剪。
- **其他体验优化**：下拉框补上三角箭头；切换工具后服务页不再残留旧指引文案。

兼容性：配置格式（`box.json`）、数据目录、shim 机制不变；已安装的移植版 Redis 实例无需重装。

---

## v1.0.1 (2026-11-14)

Redis 版本源与 Windows 新版构建支持。

- **Redis 版本列表接入官方版本号**：解析 `download.redis.io/releases/` 索引页确认官方稳定版本，
  并映射到社区为同版本号发布的 Windows 构建；列表按版本从新到旧排序，最新版本（8.x）在最前。
- **支持 Redis 6.x / 7.x / 8.x**：新增 `redis-windows` 社区 msys2 构建（优先带服务包装器的包），
  解压后 `redis-server.exe` 直接位于版本根目录，3.x/4.x/5.x 移植版继续保留。
- **Redis 服务化适配新构建**：6.x+ 走包内 `RedisService.exe install/uninstall` + `net start/stop`，
  3.x/4.x/5.x 继续走 `--service-install` 等原生参数；`redis.conf` 编码随构建类型自动选择
  （移植版 GBK / 社区构建 UTF-8），避免中文路径乱码导致启动失败。
- **GitHub 加速镜像更新**：`mirror.ghproxy.com` / `ghproxy.com` 已不可用，改为
  `ghfast.top` / `gh-proxy.com` / `ghproxy.net`，官方直链兜底。
- **源码压缩包拦截提示**：导入/解压 `.tar.gz` 等 Linux 源码包时给出明确中文提示
  （原提示为“压缩包损坏”），并支持按文件魔数识别改了后缀的源码包。

兼容性：配置格式（`box.json`）、数据目录、shim 机制不变，已安装的 3.x/4.x/5.x 实例无需重装。

---

## v1.0.0 (2026-10-13)

首个发布版本。

- 多版本环境管理与切换：Java / Node.js / Python / PHP / Maven / MySQL / Redis（shim 透明代理）。
- 国内镜像优先下载 + 断点续传 + 压缩包双重校验。
- MySQL 服务化：多实例、初始化、安装/启停/卸载服务、修改/重置 root 密码、创建用户、查看并复制临时密码。
- Redis 服务化：多实例、安装/启停/卸载服务、内存上限(maxmemory)、访问密码(requirepass)。
- 版本卸载与残留清理：服务 / 进程 / 目录 / 实例配置 / 缓存 / 激活标记 / 失效环境变量(*_HOME) / 空工具目录。
- 运行时 UAC 管理员提权；数据统一存放于 `D:\环境管理\data`，不占用 C 盘。
- 中文图形界面，浅色/深色主题，密码可见切换，「关于」展示版本与 MIT 许可。

许可证：MIT © 2026 子柒
