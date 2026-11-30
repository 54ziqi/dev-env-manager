# 从零打造一个 Windows 多版本开发环境管理器：一次把「装环境、切环境、配环境变量」的痛点一次性解决

> 关键词：多版本管理、shim 透明代理、环境变量、Windows 服务化、Python 标准库、PyInstaller、NSIS
>
> 本文以我开源的 **开发环境管理器（DevBox）** 为例，系统性地讲清楚：如何用一个图形化工具，解决"不同项目 / 历史代码需要不同运行环境、重复安装、来回切换、手动配置环境变量极其麻烦"这一长期困扰开发者的问题。全文含核心思路剖析与关键源码，篇幅较长，建议收藏后分章节阅读。

---

## 目录

1. [问题的本质：为什么"环境管理"这么烦](#c1)
2. [设计目标与总体思路](#c2)
3. [技术选型：为什么是 Python + tkinter + 标准库](#c3)
4. [整体架构与模块划分](#c4)
5. [配置层与数据组织：一切从 box.json 开始](#c5)
6. [版本源与多源下载：镜像优先、断点续传、双重校验](#c6)
7. [核心机制：用 shim 实现"零 PATH 抖动"的版本切换](#c7)
8. [环境变量同步与"失效项"的自动清理](#c8)
9. [MySQL 服务化：多实例、初始化、改密与重置的硬骨头](#c9)
10. [Redis 服务化：内存上限与访问密码](#c10)
11. [彻底卸载：残留扫描与清理的工程化](#c11)
12. [权限、打包与发布：从脚本到可分发安装包](#c12)
13. [测试与质量保障：不联网、不碰注册表的单测策略](#c13)
14. [GUI 交互与体验设计](#c14)
15. [踩坑集锦：那些文档不会告诉你的细节](#c15)
16. [总结与可扩展方向](#c16)

---

<a id="c1"></a>

## 一、问题的本质：为什么"环境管理"这么烦

如果你写了几年代码，几乎一定遇到过下面这些场景：

- 手上有三个项目：A 是老系统，必须跑在 **JDK 8**；B 是新业务，用 **JDK 17**；C 做数据分析，需要 **Python 3.8**，而你自己日常又用 **Python 3.12**。于是你被迫在机器上装了一堆版本。
- 好不容易装好了，`java -version` 到底指向谁？取决于 `PATH` 里先出现哪一个，或者取决于 `JAVA_HOME` 现在指向哪个目录。**切换一次版本，就要去"系统属性 → 环境变量"里手动改 `JAVA_HOME`、改 `PATH`，改完还得重开终端**，有时甚至要注销。
- 更崩溃的是"历史代码"：接手一个三年前的仓库，README 里轻描淡写一句"需要 Node 14"。可你机器上是 Node 20，`npm install` 直接一堆 `gyp` 报错。你要么装 nvm 之类工具，要么再手动装一个 Node 14 并切过去。
- 数据库类环境更麻烦：一个项目要 MySQL 5.7，另一个要 MySQL 8.0；它们不仅要"版本可切换"，还要**作为服务常驻运行**，各自的端口、数据目录、配置文件都不能冲突。Redis 也类似，不同项目想要不同的内存上限、不同的访问密码。
- 装乱了之后想清理，往往删不干净：残留的 Windows 服务、残留的进程、散落在各处的配置目录、失效的环境变量……时间一长，机器越来越"脏"，最后只能重装系统。

把这些痛点抽象一下，其实是四类需求：

1. **安装**：便捷地获得某个环境的某个版本，最好不用去官网点半天下载。
2. **共存**：同一环境的多个版本能同时存在、互不干扰。
3. **切换**：能在多个版本之间"一键切换"，且切换后命令行里立即生效，不必反复手改环境变量。
4. **服务化与清理**：像 MySQL / Redis 这种需要常驻的，要能按版本管理为系统服务；不用时能**干净卸载**，不留残留。

市面工具各有侧重——`nvm`/`pyenv`/`sdkman` 各自只解决一种语言，`scoop`/`chocolatey` 偏安装器，`Docker` 太重且不适合"本机命令行直接调用"的日常开发。而我想要的，是**一个覆盖多语言、带图形界面、能服务化数据库、还能干净卸载的统一工具**。这就是 DevBox 的由来。

---

<a id="c2"></a>

## 二、设计目标与总体思路

DevBox 的定位很明确：**Windows 桌面图形工具，一站式管理多版本开发环境**。它的设计目标可以浓缩成一句话：

> 让"安装、共存、切换、服务化、清理"这五件事，都变成点几下鼠标就能完成、且不污染系统的操作。

为了达成这个目标，我确立了几个贯穿始终的核心思路：

**思路一：每个版本独立目录，切换只改"指向"，不动"本体"。**
所有下载解压出来的版本，都放在数据目录下的 `<runtime>/<tool>/<ver>` 里，彼此完全隔离。所谓"切换当前版本"，并不是去重装、也不是把某个版本的路径硬塞进 `PATH`，而是**改写一份很小的"指向配置"**。这样切换是 O(1) 的、可逆的、无副作用的。

**思路二：用 shim（垫片）做"命令透明代理"，彻底告别反复改 PATH。**
这是整个工具的灵魂。系统 `PATH` 里**只永久放一个固定的 shim 目录**，`java`、`node`、`mvn` 等命令在 shim 目录下都有一个极小的转发脚本（`.bat`）。这些转发脚本在被执行时，会去读同目录下的 `shim.cfg`，根据里面记录的"当前版本目标路径"，把命令转发给真正的 `java.exe`。于是：切换版本 = 改写 `shim.cfg` 一行；所有命令行窗口（哪怕是已经打开的）下次调用 `java` 时都会读到最新指向。用户从此**再也不用碰 `JAVA_HOME`、`PATH` 这些环境变量**。

**思路三：数据库类环境按"多实例服务化"设计。**
MySQL、Redis 不是"切一下版本"就完事的，它们要作为 Windows 服务常驻。DevBox 为每个版本分配**独立端口、独立服务名、独立数据目录、独立配置文件**，从而让多个版本的服务可以和平共存，并支持安装/启动/停止/卸载、初始化、改密、内存/密码设置等一整套操作。

**思路四：一切数据集中在非系统盘，卸载务求干净。**
默认所有东西都放在 `D:\环境管理\data`，严格控制 C 盘占用。卸载一个版本时，会扫描并清理服务、进程、目录、缓存、激活标记、失效环境变量等一切残留，做到"说删就删干净"。

**思路五：零第三方运行依赖，便于打包分发。**
运行期只用 Python 标准库（含 tkinter），这样用 PyInstaller 打出来的包体积小、依赖简单、不易踩到第三方库的兼容坑。

这五条思路，后面每一章都会展开到具体实现。

---

<a id="c3"></a>

## 三、技术选型：为什么是 Python + tkinter + 标准库

做技术选型时，我给自己定了几个约束：**跨不了平台也无所谓（就服务 Windows）、要图形界面、要能调用外部命令（`sc`、`net`、`mysqld`、`redis-server`、`taskkill`、PowerShell）、要能读写注册表、要容易打包成 exe 给同事直接用**。

在这些约束下，我比较了几条路线：

| 方案 | 优点 | 缺点 | 结论 |
|------|------|------|------|
| Electron + Node | 前端生态丰富 | 体积巨大（上百 MB）、要装 Node 工具链、调用系统命令/注册表别扭 | 否 |
| C# WinForms/WPF | 原生、系统集成好 | 需要 .NET 环境与 VS、开发迭代慢、我更熟 Python | 否 |
| Go + Fyne | 单文件、快 | GUI 生态一般、调用注册表/服务需 cgo 或外部命令 | 否 |
| **Python + tkinter** | 标准库自带 GUI、`subprocess`/`winreg`/`ctypes` 齐全、开发快、PyInstaller 成熟 | 界面朴素、需打包成 exe | **是** |

选 Python + tkinter 的关键原因是**"够用且顺手"**：

- **GUI**：tkinter 是标准库，`ttk` 提供主题化控件，足以做出可用的界面；不需要额外装任何 GUI 库。
- **系统调用**：`subprocess` 调用 `sc/net/mysqld/redis-server/taskkill/PowerShell`；`winreg` 读写注册表（PATH、环境变量、卸载项）；`ctypes` 调用 `IsUserAnAdmin`、`ShellExecuteW`、`SendMessageTimeoutW`、`CreateFileW` 等 Win32 API。这些组合起来，几乎能覆盖"环境管理"需要的所有底层操作。
- **打包**：PyInstaller 把脚本连同解释器打成一个 onedir 目录（含 `DevBox.exe`），再用 NSIS 生成安装包，最终用纯 Python 手写 Authenticode 签名。整条链路成熟稳定。

一个值得强调的取舍：**运行期零第三方依赖**。`requirements.txt` 里唯一的 `pyinstaller` 只是"打包工具"，不是"运行依赖"。这意味着从源码 `python devbox.py` 直接就能跑，也意味着打包时不必担心某个 C 扩展在目标机器上缺失。

---

<a id="c4"></a>

## 四、整体架构与模块划分

DevBox 的代码组织遵循"**UI 与业务分离、业务按职责分层**"的原则。`app/` 目录下每个模块职责单一，`gui.py` 只做界面与调度，真正的逻辑都在无 UI 的服务模块里（这样也便于单元测试）。

```
devbox.py            # 入口：运行时提权 → 加载配置 → 首次引导 → 启动 GUI
app/
├── config.py        # 配置层：box.json 加载/默认合并/原子保存、安装记录读写
├── providers.py     # 版本源适配：列版本、构造下载 URL、国内镜像、解压后处理
├── downloader.py    # 下载与解压：分块/断点续传/多源回退、zip 校验、路径遍历防护
├── env.py           # 用户级环境变量同步（JAVA_HOME 等）与失效项清理
├── shim.py          # 生成 shim 转发脚本与 shim.cfg，维护系统 PATH
├── systemscan.py    # 只读扫描系统已安装环境
├── mysqlsvc.py      # MySQL 多实例服务管理（初始化/服务/密码/建用户/切换）
├── redissvc.py      # Redis 多实例服务管理（服务/内存/密码/切换）
├── uninstall.py     # 版本卸载与残留清理
└── gui.py           # tkinter 图形界面
shim_templates/      # 随包分发的 bat 转发脚本模板
installer/DevBox.nsi # NSIS 安装脚本
build.py             # 构建流水线：PyInstaller → 签名 → zip → NSIS → 签名
tests/test_devbox.py # 单元测试（不联网、不碰真实注册表）
```

一次"下载并切换某个版本"的数据流大致是这样：

```
用户在 GUI 点“下载”
   └─ providers.build_urls(ver, mirror)  → 候选 URL 列表（镜像优先）
        └─ downloader.download_any(urls, dest, cb)  → 断点续传下载 + 进度回调
             └─ downloader.validate_zip_package(dest, markers)  → 合法性/关键文件校验
                  └─ downloader.unpack(dest, target_dir)  → 安全解压到 <runtime>/<tool>/<ver>
                       └─ provider.post_install(target_dir)  → 剥离顶层目录等后处理
                            └─ box.add_installed(tool, ver, path, "download")  → 登记
用户点“设为当前”
   └─ box.set_current(tool, ver)  → 写 box.json
        └─ shim.write_shims(box)  → 重写 shim.cfg 与各 bat
        └─ env.sync_homes(box)    → 同步 JAVA_HOME 等用户环境变量
```

可以看到，**"切换"这条链路的终点，其实只是改了一个 `shim.cfg` 文件和几个环境变量**，非常轻量。这正是第二章"思路一/二"的落地。

架构上我刻意让 `mysqlsvc` / `redissvc` / `uninstall` 这些模块**完全不依赖 tkinter**，只依赖标准库和 `providers`，这样它们可以脱离 GUI 单独测试，也方便日后做命令行版本。

---

<a id="c5"></a>

## 五、配置层与数据组织：一切从 box.json 开始

DevBox 的所有状态都持久化在一个 `box.json` 里，配置层由 `config.py` 的 `Box` 类承担。它负责：定位数据目录、加载/合并默认配置、原子保存、以及"已安装版本 / 当前版本"记录的增删查。

### 5.1 数据目录：坚决不碰 C 盘

我把数据根目录定死在非系统盘，D 盘不可用时回退到程序所在目录：

```python
# DevBox 数据根目录：所有下载资源、解压版本、配置文件统一存放在 D 盘，
# 严禁写入 C 盘（严格控制 C 盘占用）。若 D 盘不可用则回退到程序所在目录的 data 子目录。
ROOT_DIR = "D:\\环境管理\\data"

def _default_data_root():
    preferred = Path(ROOT_DIR)
    try:
        preferred.mkdir(parents=True, exist_ok=True)
        return preferred
    except OSError as exc:
        fallback = _app_dir() / "data"
        print("[DevBox] 警告：默认数据目录 %s 不可用(%s)，已回退到 %s"
              % (preferred, exc, fallback))
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback
```

在数据根目录下，派生出几个子目录：`runtimes`（各版本安装目录）、`cache`（下载缓存）、`shim`（转发脚本）、`mysql`/`redis`（数据库实例配置）、`logs`。`Box.__init__` 会一次性确保它们都存在。

### 5.2 默认值合并与"深拷贝"的坑

配置要能"向前兼容"：新增字段时，老的 `box.json` 缺字段也不能崩。做法是"用默认模板合并已加载配置"。这里我踩过一个很隐蔽的坑——**浅合并会共享嵌套可变对象**。

最初的写法是：

```python
self.data = {**DEFAULT, **loaded}   # 危险！
```

`DEFAULT` 里有 `current`、`installed` 这样的**嵌套 dict**。`{**DEFAULT}` 只拷贝了顶层键，`self.data["installed"]` 仍然是 `DEFAULT["installed"]` 的**同一个对象引用**。于是任何一个 `Box` 实例调用 `add_installed` 往 `installed` 里塞记录，都会污染到 `DEFAULT` 模板本身，进而污染之后创建的所有 `Box` 实例——单元测试里表现为"上一个测试装过的版本，凭空出现在下一个测试里"。修复方式是深拷贝默认模板再合并：

```python
# 必须深拷贝：DEFAULT 中的 current/installed 是嵌套 dict，
# 若用 {**DEFAULT, **loaded} 浅合并，多个 Box 实例会共享同一嵌套对象，
# 任一实例的 add_installed 会污染其他实例（及 DEFAULT 模板）。
self.data = copy.deepcopy(DEFAULT)
self.data.update(loaded)
if not isinstance(self.data.get("current"), dict):
    self.data["current"] = {}
if not isinstance(self.data.get("installed"), dict):
    self.data["installed"] = {}
```

这个教训值得单独记一笔：**凡是用"默认模板 + 用户配置"做合并，且模板含可变嵌套结构，一定要深拷贝。**

### 5.3 原子保存

配置文件被频繁读写，若写入过程中崩溃或断电，很容易写出半截 JSON。`save()` 用"写临时文件 + `os.replace` 原子替换"来规避：

```python
def save(self):
    tmp = self.path.parent / (self.path.name + ".tmp")
    text = json.dumps(self.data, ensure_ascii=False, indent=2)
    tmp.write_text(text, encoding="utf-8")
    os.replace(str(tmp), str(self.path))   # 原子替换
```

`Box` 对外暴露的接口很克制：`current(tool)`、`set_current`、`add_installed`、`remove_installed`、`find_installed`、`installed_list`。业务层只通过这些方法读写记录，不直接碰字典结构，保证了数据一致性。

---

<a id="c6"></a>

## 六、版本源与多源下载：镜像优先、断点续传、双重校验

"安装环境"的第一步是拿到官方发行包。不同语言的版本源差异很大：Java 有 Adoptium 的在线 API、Node 有 `index.json`、Python/PHP/Maven/MySQL/Redis 更多是"约定式的 URL 模板 + 静态版本表"。我用一个 `Provider` 基类把这些差异收敛成统一接口。

### 6.1 Provider 抽象

```python
class Provider:
    name = ""            # 工具名，如 "java"
    exe_names = []       # 该环境的可执行文件（用于生成 shim）
    bin_sub = ""         # 可执行文件相对版本根的子目录（如 java 是 "bin"）
    install_markers = [] # 导入本地 zip 时用于校验"是不是对应安装包"的关键文件

    def list_versions(self, query=None): ...   # 返回 [{"ver","url","size"}, ...]
    def build_url(self, ver): ...              # 按版本构造官方下载 URL
    def mirror_urls(self, ver, official=None): ...  # 国内镜像候选
    def bin_path(self, root): ...              # 推导可执行文件所在目录
    def post_install(self, root): ...          # 解压后处理（剥离顶层目录等）
```

其中 `build_urls` 把"镜像优先 + 官方兜底"的排序逻辑收敛到基类：

```python
def build_urls(self, ver, mirror="cn"):
    official = self.build_url(ver)
    mirrors = [u for u in self.mirror_urls(ver, official) if u]
    if _prefer_cn(mirror):
        ordered = mirrors + ([official] if official else [])   # 镜像在前
    else:
        ordered = ([official] if official else []) + mirrors   # 官方在前
    return _dedup_urls(ordered)
```

Node 的镜像就是 npmmirror，Python 是华为云/npmmirror，Maven 是清华/阿里，Java 则把官方 GitHub 直链"改写"为清华 TUNA 的 Adoptium 镜像。这里有个真实的教训：**MySQL 的第三方镜像（tuna/ustc/华为/腾讯）实测全部 404/403，而官方 `dev.mysql.com/get` 对非浏览器 UA 返回 403**——最后我改用 Oracle 官方 CDN `cdn.mysql.com`（它对 `DevBox/1.0` 这种 UA 也放行），并把版本表收敛到确实在架的 8.0.37 / 8.4.0。这告诉我：**镜像可用性随时间漂移，关键源要实测、要留官方兜底。**

### 6.2 断点续传 + 多源回退的下载器

`downloader.download` 以 64KB 分块写盘，支持 `Range` 断点续传、进度回调、失败自动重试（最多 3 次）。核心在于对"服务端不支持续传"和"文件其实已下完"这两种边界的处理：

```python
def _download_once(url, dest, cb):
    resume_from = dest.stat().st_size if dest.exists() and dest.stat().st_size > 0 else 0
    headers = dict(_HEADERS)
    mode = "wb"
    if resume_from > 0:
        headers["Range"] = "bytes=%d-" % resume_from
        mode = "ab"
    request = urllib.request.Request(url, headers=headers)
    try:
        resp = urllib.request.urlopen(request, timeout=_TIMEOUT)
    except urllib.error.HTTPError as exc:
        # 416：本地文件已完整（偏移==总大小），视为下载完成
        if resume_from > 0 and exc.code == 416:
            cb(resume_from, resume_from)
            return dest
        raise
    # ... 分块写入 cb(downloaded, total) ...
```

`download_any` 则在"多源"层面兜底：逐个尝试候选 URL，换源前删掉可能的半成品（避免跨源续传导致文件错乱），全失败则汇总每个源的原因一起报错：

```python
def download_any(urls, dest, cb=None):
    errors = []
    for index, url in enumerate([u for u in urls if u]):
        try:
            return download(url, dest, cb)
        except Exception as exc:
            errors.append("[%d] %s\n     原因：%s" % (index + 1, url, exc))
            _discard_partial(dest)      # 换源前清理半成品
    raise RuntimeError("所有下载源均失败（共 %d 个）：\n%s" % (len(urls), "\n".join(errors)))
```

### 6.3 双重校验 + 路径遍历防护

下载完不能直接解压——万一是"下错包/损坏包/含恶意路径的包"呢？我做了两道校验：`validate_zip_package` 先确认是合法 zip，再检查是否包含该环境的"关键文件"（如 `bin/mysqld.exe`）；`unpack` 在真正解压前，先整体遍历所有成员路径，**拒绝任何绝对路径或含 `..` 的路径遍历**，全部合法才解压：

```python
def _check_member(filename):
    normalized = filename.replace("\\", "/")
    posix = PurePosixPath(normalized)
    if posix.is_absolute() or PureWindowsPath(filename).is_absolute():
        raise ValueError("压缩包包含非法成员（绝对路径）：%s" % filename)
    if len(filename) >= 2 and filename[1:2] == ":":     # 形如 "C:foo"
        raise ValueError("压缩包包含非法成员（含盘符）：%s" % filename)
    if ".." in posix.parts:
        raise ValueError("压缩包包含非法成员（路径遍历）：%s" % filename)
```

这套"合法性 + 关键文件 + 路径安全"的三重防护，让"导入本地 zip"这个功能也能放心地把关：解压前 `validate`、解压后再用 `_installed_has_marker` 复核，任一步失败就 `rmtree` 清理、绝不登记。

---

<a id="c7"></a>

## 七、核心机制：用 shim 实现"零 PATH 抖动"的版本切换

这一章是 DevBox 最有价值、也最值得单独讲的部分——**shim 透明代理**。它解决了"切换版本就要改环境变量"的根本痛点。

### 7.1 为什么不能"直接把版本目录写进 PATH"

最朴素的做法是：切换 Java 到 17，就把 `C:\...\jdk-17\bin` 塞进 `PATH` 最前面。但这有几个致命问题：

1. **每次切换都要改 `PATH`**，改注册表、广播刷新、还得重开终端，体验差且易错。
2. **多版本会互相打架**：`PATH` 里堆了 jdk8、jdk17、jdk21 的 bin，谁在前面谁生效，乱成一锅粥。
3. **系统级已有同名命令抢先命中**：比如机器上本来就装了系统 JDK，`PATH` 里它可能永远排在你前面。

### 7.2 shim 的思路：PATH 里只放一个"代理目录"

我的做法是：`PATH` 里**永久只放一个固定的 shim 目录**（且置于最前）。shim 目录里为每个命令放一个极小的 `.bat` 转发脚本，比如 `java.bat`、`node.bat`、`mvn.bat`。它们不干活，只干一件事：**读同目录的 `shim.cfg`，找到"当前版本目标目录"，再把命令转发给真正的 exe。**

转发脚本模板（节选自随包分发的 `shim.bat.tpl`）：

```bat
@echo off
setlocal
for /f "tokens=2 delims==" %%a in ('findstr /b /i "%(tool)s_bin=" "%%~dp0shim.cfg"') do set T=%%a
if not defined T echo DevBox: %(tool)s 未选择版本，请先在面板中切换。& exit /b 1
set T=%%T:"=%%
rem 同步当前选中的 JDK 到 JAVA_HOME，使 mvn 等依赖 JAVA_HOME 的子进程使用同一版本
for /f "tokens=2 delims==" %%a in ('findstr /b /i "java_home=" "%%~dp0shim.cfg"') do set JH=%%a
if defined JH set "JAVA_HOME=%%JH%%"
if defined JH set "PATH=%%JH%%\bin;%%PATH%%"
if not exist "%%T%%\%(exe)s" echo DevBox: 目标不存在 %%T%%\%(exe)s & exit /b 2
"%%T%%\%(exe)s" %%*
```

注意里面还藏了一个巧思：**`mvn` 依赖 `JAVA_HOME`**。转发脚本在启动任何命令前，都会从 `shim.cfg` 读出"当前选中的 JDK 根目录"，临时注入到本次进程的 `JAVA_HOME` 和 `PATH`。这样 `mvn` 永远跟随你选的那个 JDK，而不需要用户去动全局环境变量。

### 7.3 write_shims：切换版本 = 重写一份小配置

`shim.write_shims(box)` 会遍历所有工具，读取"当前版本"，把每个版本的 `bin` 目录写进 `shim.cfg`（形如 `java_bin=D:\...\jdk-17\bin`、`node_bin=...`），并为每个可执行文件生成对应的转发 bat。生成前会先清掉旧的 `.bat`，避免残留过期 shim：

```python
def write_shims(box):
    shim_dir = Path(box.data["shim_dir"])
    shim_dir.mkdir(parents=True, exist_ok=True)
    # 先清理旧的转发脚本，避免残留过期 shim
    for old in shim_dir.glob("*.bat"):
        old.unlink(missing_ok=True)

    entries, java_home = {}, ""
    for tool in TOOL_ORDER:
        ver = box.current(tool)
        if not ver:
            continue
        rec = box.find_installed(tool, ver)
        if not rec:
            continue
        bin_dir = PROVIDERS[tool].bin_path(rec["path"])
        entries["%s_bin" % tool] = str(bin_dir)
        if tool == "java":
            java_home = str(rec["path"])
        for exe in PROVIDERS[tool].exe_names:
            if not (bin_dir / exe).exists():
                continue
            script = shim_dir / (Path(exe).stem + ".bat")
            text = _render_bat(tool, exe).replace("\r\n", "\n").replace("\n", "\r\n")
            script.write_bytes(text.encode("gbk"))     # 关键：GBK 写入
    # ... 写 shim.cfg（同样 GBK）...
    ensure_shim_in_path(shim_dir)
```

于是"切换 Java 从 17 到 8"这件事，落地成代码就是：`box.set_current("java", "8")` → `write_shims(box)` 把 `shim.cfg` 里 `java_bin=` 那一行改成 JDK 8 的路径。**没有重装、没有改 PATH、没有注销**，而且因为 bat 是"每次执行时动态读 `shim.cfg`"，连**已经打开的终端**下次敲 `java` 都会立即用新版本。这就是"零 PATH 抖动"。

### 7.4 为什么写系统级 PATH，且用 GBK

`ensure_shim_in_path` 会把 shim 目录**前置到系统级 `PATH`**（而非用户级）。原因很硬核：Windows 为进程构造的生效 `PATH = 系统级 PATH + 用户级 PATH`，**系统级在前**。如果只把 shim 放用户级，系统里已有的同名命令（如系统 JDK 的 `java.exe`）仍会先命中，透明代理就失效了。只有把 shim 前置到系统级，才能实现真正的全局代理。写系统 PATH 需要管理员权限，无权限时才退化写用户级并提示。

还有一个中文 Windows 的坑：**bat 与 `shim.cfg` 必须用 GBK 写**。cmd 的活动代码页在简体中文 Windows 是 GBK(936)，`findstr` 读的是原始字节；若用 UTF-8 写含中文的路径（如 `D:\环境管理\...`），cmd 会按 GBK 误解码成乱码，导致"目标不存在"。所以 `write_bytes(text.encode("gbk"))` 是刻意为之。

---

<a id="c8"></a>

## 八、环境变量同步与"失效项"的自动清理

虽然命令行调用靠 shim 就够了，但很多工具（Maven、Gradle、各种 IDE、脚本）是靠 `JAVA_HOME`、`PYTHON_HOME` 这类环境变量来找运行时的。所以 DevBox 还维护一层"当前版本 → 用户级环境变量"的同步，由 `env.py` 负责。

### 8.1 只写用户级，幂等且广播

环境变量映射表很简单：

```python
ENV_MAP = {
    "java": "JAVA_HOME", "node": "NODE_HOME", "python": "PYTHON_HOME",
    "php": "PHP_HOME", "maven": "MAVEN_HOME", "mysql": "MYSQL_HOME",
}
```

写入只针对 `HKEY_CURRENT_USER\Environment`（用户级），通过 `setx` 完成，并且**写前先比较**，值相同就不重复写注册表（幂等）：

```python
def set_env(name, value):
    if _read(name) == value:      # 幂等：值没变就不动注册表
        return
    subprocess.run(["setx", name, value], check=False, capture_output=True,
                   shell=False, creationflags=subprocess.CREATE_NO_WINDOW)
    _broadcast_env_change()       # 广播 WM_SETTINGCHANGE，尽力通知已运行程序刷新
```

`_broadcast_env_change` 用 `SendMessageTimeoutW(HWND_BROADCAST, WM_SETTINGCHANGE, ...)` 通知系统"环境变量变了"，让新开的进程能读到。这里也体现了"GUI 程序调用外部命令要加 `CREATE_NO_WINDOW`"的规范——否则每同步一次就闪一个黑色 cmd 窗口。

### 8.2 关键：卸载后要清理"失效"的环境变量

`sync_homes` 最初只做了"有当前版本就写"，却漏了"没有当前版本就删"。这带来一个隐蔽的 C 盘残留：当你卸载掉某个工具的当前（或唯一）版本后，`JAVA_HOME` 仍然指向那个**已经被删掉的目录**，成为一个悬空的失效变量。

修复后的 `sync_homes` 做双向同步——有当前版本就写；没有当前版本时，**只清理那些"值指向 DevBox 受管 runtime 目录"的失效项，绝不碰用户自己设的 `JAVA_HOME`**：

```python
def sync_homes(box):
    runtime_lower = str(box.data.get("runtime_dir", "")).rstrip("\\/").lower()
    for tool, env_name in ENV_MAP.items():
        ver = box.current(tool)
        rec = box.find_installed(tool, ver) if ver else None
        if ver and rec:
            set_env(env_name, rec["path"])
            continue
        # 无当前版本：仅删除此前由 DevBox 写入（值指向受管 runtime_dir）的失效项
        if _is_devbox_owned(_read(env_name), runtime_lower):
            unset_env(env_name)
```

`_is_devbox_owned` 判断"值是否以受管 runtime 目录开头"，`unset_env` 则用 `winreg.DeleteValue` 删除并广播。这样"归属判断"保证了不误删用户自建变量，而"失效即清理"保证了注册表（在 C 盘）不留悬空项。这也是后面"卸载残留清理"的一部分。

---

<a id="c9"></a>

## 九、MySQL 服务化：多实例、初始化、改密与重置的硬骨头

数据库是 DevBox 里最"重"的一块。`mysqlsvc.py` 完全无 UI，把 MySQL 当作"按版本创建独立 Windows 服务实例"来管理，这一章也是全文技术含量最高、坑最多的部分。

### 9.1 多实例隔离：端口、服务名、数据目录、配置目录

为了让多个 MySQL 版本共存且互不打架，我给每个版本分配了**四个独立维度**：

```python
def service_name(ver):
    return "MySQL80_" + str(ver).replace(".", "_")     # 如 MySQL80_8_0_37

def instance_port(box, ver):
    # 把已安装版本排序，端口 = 3306 + 下标；同样列表必得同样端口（稳定可重复）
    vers = sorted(str(r.get("ver", "")) for r in box.installed_list("mysql"))
    index = vers.index(str(ver)) if str(ver) in vers else len(vers)
    return 3306 + index

def instance_dir(box, ver):
    return Path(box.data["runtime_dir"]) / "mysql" / str(ver)   # 独立配置目录
```

每个实例的 `my.ini` 由 `write_my_ini` 生成，写入独立的 `basedir/datadir/port/log-error`。**这里有一个中文 Windows 的关键坑：`my.ini` 必须用 GBK 写**。mysqld 在中文 Windows 上按系统 ANSI 代码页(936/GBK)读取选项文件；若用 UTF-8，含中文的 `basedir/datadir`（如 `D:\环境管理\...`）会被误解码成乱码，导致初始化报"Can't create directory / 数据目录不可用"：

```python
ini.write_text(content, encoding="gbk")   # 与 mysqld 按 ANSI 读选项文件一致
```

### 9.2 初始化实例并提取临时密码

`mysqld --initialize` 会在错误日志里生成一个 root 临时密码。DevBox 初始化后用正则把它抠出来，供 GUI 展示与首次登录：

```python
_TEMP_PWD_RE = re.compile(r"temporary password is generated[^:]*:\s*(\S+)", re.IGNORECASE)

def initialize(box, ver, log_cb=None):
    if not is_datadir_empty(box, ver):
        raise RuntimeError("数据目录非空，跳过初始化")
    ini = write_my_ini(box, ver)
    cmd = [str(_bin_dir(box, ver) / "mysqld.exe"), "--defaults-file=%s" % str(ini), "--initialize"]
    ok, output = _run(cmd, cwd=_bin_dir(box, ver), timeout=_TIMEOUT_INIT, log_cb=log_cb)
    password = _read_temp_password(_version_root(box, ver) / "data" / "error.log")
    return {"ok": bool(ok), "password": password, "message": ...}
```

服务安装/启动/停止/卸载分别用 `mysqld --install/--remove` 与 `net start/stop`、`sc delete` 组合，并对"已在运行""服务不存在"等情况做了容错判断。

### 9.3 改密与建用户：为什么客户端不能传中文 `--defaults-file`

改密/建用户是通过 `mysql.exe` 客户端连上去执行 SQL 的。最初我用 `mysql.exe --defaults-file=<my.ini>` 让它读端口——结果在**含中文的安装路径**下，客户端解析这个路径型参数时会因命令行编码出错而报 `Failed to open required defaults file`（诡异的是 `mysqld` 服务端读同一个文件却没问题，客户端与服务端对非 ASCII 参数处理不一致）。

解法是**绕开 defaults-file，用显式参数连接**：

```python
def _run_sql(box, ver, sql, user, password, log_cb=None):
    port = instance_port(box, ver)
    args = [str(_bin_dir(box, ver) / "mysql.exe"),
            "--no-defaults", "-h", "127.0.0.1", "-P", str(port), "-u", user]
    if password:
        args.append("-p" + str(password))
    args += ["-e", sql]        # --no-defaults 必须为首个参数；端口与 my.ini 一致
    ...
```

`--no-defaults` + 显式 `-h/-P` 彻底消除了中文路径问题。日志里对密码做掩码，绝不回显明文。

### 9.4 重置密码的"硬骨头"：ibdata1 must be writable

这是整个项目最棘手、也最能体现"工程化调试"的问题。重置 root 密码（用户忘了旧密码）的标准做法是：停服务 → 起一个带 `--init-file` 的临时 mysqld 执行 `ALTER USER` → 重启服务。但真机上一直报：

```
[ERROR] [MY-012271] [InnoDB] The innodb_system data file 'ibdata1' must be writable
[ERROR] [MY-010334] [Server] Failed to initialize DD Storage Engine
[ERROR] [MY-010119] [Server] Aborting
```

**根因**：InnoDB 对 `ibdata1` 持排它/字节范围锁。只要常驻服务的 mysqld 没有真正退出（或被服务恢复策略自动重启），你起的**第二个临时 mysqld** 就打不开数据文件。我一开始的补救是"杀进程 + 用 `CreateFileW` 探测文件锁 + 等待"，但这个闸门赢不了竞态——字节范围锁 `CreateFileW(dwShareMode=0)` 根本探测不到，而且存在"停—重启"的时间窗。

**正确的解法是：根本不跑第二个实例。** 让常驻服务自己加载 `init-file`，全程只有一个 mysqld 打开数据目录，从架构上消灭"两个实例争用 ibdata1"：

```python
def reset_root_password(box, ver, new_pwd, log_cb=None):
    name = service_name(ver)
    has_service = _service_exists(name)
    init_sql = _version_root(box, ver) / "data" / "_devbox_reset.sql"
    init_sql.write_text("ALTER USER 'root'@'localhost' IDENTIFIED BY '%s';\n"
                        % _sql_escape(new_pwd), encoding="utf-8")
    # 1) 彻底停止服务并确认无残留 mysqld、数据目录锁释放
    if not _ensure_stopped(box, ver, name, log_cb):
        return {"ok": False, "message": "数据目录仍被占用（ibdata1 无法写入）..."}
    if has_service:
        # 2A) 让常驻服务加载 init-file 改密（单实例，杜绝 ibdata1 争用）
        write_my_ini(box, ver, init_file=init_sql)
        start_service(box, ver, log_cb); _wait_service_running(name, timeout=40)
        applied = _verify_password(box, ver, new_pwd, timeout=30)
        # 3A) 去掉 init-file 并重启，避免每次开机重跑 ALTER USER
        _ensure_stopped(box, ver, name, log_cb); write_my_ini(box, ver)
        start_service(box, ver, log_cb); _wait_service_running(name, timeout=30)
    else:
        applied = _apply_via_temp_instance(box, ver, mysqld, init_sql, new_pwd, log_cb)
    final_ok = applied or _verify_password(box, ver, new_pwd, timeout=15)
    ...
```

`_ensure_stopped` 里是"`net stop` → 等 `sc query` 到 STOPPED → 补 `sc stop` → 按命令行/路径匹配 `taskkill` 残留 mysqld → 等数据目录解锁"的一整套。最终真机验证：重置时 `error.log` 末尾**不再出现** `ibdata1 must be writable`，服务干净重启，新密码可连。这个案例说明：**遇到"锁/竞态"类问题，与其在错误架构上不断打补丁，不如换一个从根上规避冲突的架构。**

---

<a id="c10"></a>

## 十、Redis 服务化：内存上限与访问密码

Redis 的服务化完全对齐 MySQL 的多实例思路（`redissvc.py`），只是配置项换成了 `maxmemory`（内存上限）与 `requirepass`（访问密码）。Windows 版 Redis（tporadowski / MicrosoftArchive 发行版）自带服务化能力：`redis-server --service-install/--service-start/--service-stop/--service-uninstall`。

### 10.1 受管配置文件 redis.conf

每个版本一份 `redis.conf`，端口同样按 `6379 + 排序下标` 分配，数据/日志目录独立。`write_conf` 支持"传 None 表示沿用现值"的语义，从而实现"只改内存不动密码"这种局部更新：

```python
def write_conf(box, ver, maxmemory_mb=None, password=None):
    existing = _parse_conf(conf_path(box, ver))
    if maxmemory_mb is None:                      # None = 沿用现有值
        cur = existing.get("maxmemory")
        if cur: maxmemory_mb = int(round(int(cur) / (1024.0 * 1024.0)))
    if password is None:
        password = existing.get("requirepass", "") or ""
    lines = [
        "# DevBox managed Redis instance config (per-version port/dir)",
        "port %d" % port, "bind 127.0.0.1", "protected-mode yes",
        "dir %s" % root_fwd, "logfile %s/redis-server.log" % root_fwd, "daemonize no",
    ]
    if maxmemory_mb:
        lines.append("maxmemory %d" % (int(maxmemory_mb) * 1024 * 1024))
        lines.append("maxmemory-policy allkeys-lru")
    if password:
        lines.append("requirepass %s" % password)
    conf.write_text("\n".join(lines) + "\n", encoding="gbk")   # 关键：GBK
    return conf
```

### 10.2 又一个 GBK 坑：Could not open logfile

Redis 最初用 UTF-8 写 `redis.conf`，结果服务一启动就报：

```
Could not open logfile d:/鍥◆…/data/runtimes/redis/3.2.100/redis-server.log: 系统找不到指定的路径。
```

和 `my.ini` 一模一样——`dir`/`logfile` 指令里嵌了含中文的绝对路径，Windows 版 redis-server 按 ANSI(GBK) 读取，UTF-8 字节被误解码成乱码目录，`ERROR_PATH_NOT_FOUND`。修复就是 `write_conf`/`_parse_conf` 统一用 GBK，并把头部注释改成 ASCII，保证"除真实路径外整份 conf 为纯 ASCII"。改完真机验证：服务能正常起、`redis-server.log` 在中文路径下正常写入，乱码报错消失。

`set_maxmemory` / `set_password` 都是"写 conf → 重启服务生效"的两步，重启用 `_restart_service`（停 → 等停 → 杀残留 → 起 → 等运行）。

---

<a id="c11"></a>

## 十一、彻底卸载：残留扫描与清理的工程化

"装得干净"不难，"卸得干净"才见功力。`uninstall.py` 把卸载拆成"先扫描、再清理"两步，并且对"系统自带环境"做了严格保护。

### 11.1 卸载前先扫描残留，让用户心里有数

`scan_residuals` 汇总该版本可能产生的所有残留，返回一份清单，GUI 在弹"确认卸载"时把它列出来——用户能清楚看到"会删掉哪些服务、目录、缓存、环境变量"：

```python
def scan_residuals(box, tool, ver):
    record = box.find_installed(tool, ver)
    is_system = bool(record) and record.get("source") == "system"
    items = []
    if tool == "mysql" and not is_system:
        if mysqlsvc.service_installed(box, ver):
            items.append(("Windows 服务", mysqlsvc.service_name(ver)))
        if mysqlsvc.running_processes(box, ver):
            items.append(("运行中进程", ...))
    # ... 版本安装目录 / 实例配置目录 / 下载缓存 zip ...
    if box.current(tool) == ver:
        detail = "卸载后将清除激活标记并重新生成 shim"
        env_name = env.ENV_MAP.get(tool)
        if env_name and _is_devbox_owned(env.read_env(env_name), ...):
            detail += "；并清理用户环境变量 %s" % env_name
        items.append(("当前激活版本", detail))
    return items, is_system
```

### 11.2 卸载流程与"系统来源"保护

`uninstall` 的顺序是：卸服务 → 杀进程 → 删版本目录 → 删实例配置目录 → 删缓存 zip → **删空的工具父目录** → 移除登记 → 若卸的是当前版本则清 current（GUI 再重写 shim、同步环境变量）。所有删除都 `ignore_errors`/`try-except` 包裹，单项失败不影响整体。

最关键的安全约定：**来源为 `system` 的记录只移除 DevBox 登记，绝不删除系统安装目录、绝不卸载系统自带服务**。因为那台机器上的 JDK/Python 可能根本不是 DevBox 装的，是"扫描登记"进来的，删它等于破坏用户环境。

这里还补了一个细节：卸载掉某工具的最后一个版本后，`<runtime>/<tool>` 会变成空目录，`uninstall` 会顺手把它 `rmdir` 掉，做到"连空壳都不留"。

---

<a id="c12"></a>

## 十二、权限、打包与发布：从脚本到可分发安装包

一个能"改系统 PATH、装 Windows 服务"的工具，绕不开权限、打包、分发三件事。

### 12.1 运行时 UAC 双重提权

服务安装/启停、写系统 PATH 都需要管理员权限。DevBox 用了"清单 + 运行时"双保障：

- 打包清单里 `uac_admin=True`（`requireAdministrator`），双击 exe 即触发 UAC；
- 入口 `devbox.py` 再兜一层：若当前非管理员，用 `ShellExecuteW(None, "runas", ...)` 以管理员身份重启自身并退出当前进程；用户在 UAC 点了"否"，也不崩，退回普通权限继续运行（相关操作会如实返回失败原因）。

```python
def _ensure_admin():
    if sys.platform != "win32" or _is_admin():
        return
    frozen = bool(getattr(sys, "frozen", False))
    args = sys.argv[1:] if frozen else sys.argv
    params = " ".join('"%s"' % a for a in args)
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, None, 1)
    if rc > 32:      # 提权进程已启动，退出当前非管理员进程避免双开
        sys.exit(0)
```

### 12.2 打包流水线

`build.py` 把整条链固化成一条命令 `python build.py --clean`：**PyInstaller onedir 打包 → 对二进制做 Authenticode 签名 → 生成 onedir zip → NSIS 生成安装包 → 对安装包签名**。还提供 `--no-nsis`、`--nsis-only` 做增量。签名用的是纯 Python 手写 DER 的 `authsign.py`（沙箱里没有 signtool/OpenSSL，只能自己按 MS Authenticode 规范拼 `WIN_CERTIFICATE`）。

NSIS 脚本 `DevBox.nsi` 里也有两个易被忽略但很重要的点：一是**必须写"应用和功能"卸载注册表项**（`HKLM\...\Uninstall\DevBox` 的 `DisplayName/UninstallString/...`，并配合 `SetRegView 64`），否则系统里看不到本程序、无法从设置卸载；二是欢迎页/版本信息里展示版本号与 MIT 许可、版权，应用内也提供"关于"对话框，做到版本与许可信息三处一致。

### 12.3 开源与分发

项目采用 MIT 许可、开发者署名，配中英双语 README；发布产物按版本号命名（`DevBox-Setup-<semver>.exe`、`DevBox-<semver>.zip`）放在 `release/` 目录并配 `CHANGELOG`，既方便别人"下载即用"（安装包或解压双击运行），又便于后续升级时做版本管理与回退。反编译防护、签名私钥与打包工具链则通过 `.gitignore` 排除，不随源码公开。

---

<a id="c13"></a>

## 十三、测试与质量保障：不联网、不碰注册表的单测策略

环境管理器这类工具，天生难测：它要联网下载、要读写注册表、要启停 Windows 服务。如果测试真的去联网、真的改注册表，那既慢又危险，还无法在 CI 里跑。DevBox 能积累到 **39 个单元测试**，靠的是从一开始就坚持的一条架构纪律：**业务模块不依赖 UI、外部副作用可被替换**。

### 13.1 可测试性来自分层

正因为 `mysqlsvc` / `redissvc` / `uninstall` / `providers` 这些模块完全不 import tkinter，只依赖标准库，测试才能直接 `import` 它们、构造一个临时 `Box` 就开测。所有对外部世界的依赖（`subprocess`、`winreg`、`socket`）都收敛在少数几个函数里（如 `_run`、`_read`、`_service_exists`），测试时用 **monkeypatch 替换这几个函数** 即可，真实环境一点不碰。

```python
def test_run_sql_uses_no_defaults_explicit_host_port(self):
    # 不真的连数据库，只断言“命令是怎么拼的”
    captured = {}
    orig = mysqlsvc._run
    mysqlsvc._run = lambda cmd, **k: (captured.__setitem__("cmd", [str(c) for c in cmd]) or (True, ""))
    try:
        mysqlsvc._run_sql(box, "8.0.37", "SELECT 1;", "root", "pw")
    finally:
        mysqlsvc._run = orig
    cmd = captured["cmd"]
    self.assertIn("--no-defaults", cmd)          # 关键：不传 --defaults-file
    self.assertIn("-P", cmd); self.assertIn("3306", cmd)
    self.assertFalse(any(c.startswith("--defaults-file") for c in cmd))
```

### 13.2 把踩过的坑，固化成回归测试

每一个线上 bug，我都会补一个能复现它的测试，防止回退。举几个典型的：

- **编码类**：写 `my.ini`/`redis.conf` 到含中文路径，读回时 `raw.decode("gbk")` 能得到正确中文，且 `raw.decode("utf-8")` 必须抛 `UnicodeDecodeError`（证明确实是 GBK 写的）。
- **浅合并污染**：连续 new 两个 `Box`，往一个里 `add_installed`，断言另一个与 `DEFAULT` 模板都不被污染。
- **tkinter StringVar 被 GC**：构造"临时密码"对话框后主动 `gc.collect()`，再断言输入框里密码还在——精准复现"偶发变空"。
- **服务已存在**：monkeypatch `_run` 返回失败、`_service_exists` 返回真，断言 `install_service` 给出"已存在"而非误导性的"请确认管理员"。
- **下载源**：断言 MySQL 的 `build_urls` 指向 `cdn.mysql.com`、镜像类工具"镜像在前、官方在后"。

```python
def test_write_conf_gbk_chinese_path(self):
    conf = redissvc.write_conf(box, "3.2.100")
    raw = conf.read_bytes()
    self.assertIn("环境管理", raw.decode("gbk"))          # GBK 解码得到正确中文
    with self.assertRaises(UnicodeDecodeError):
        raw.decode("utf-8")                                # 不是合法 UTF-8，证明 GBK 写入
```

### 13.3 GUI 冒烟 + 真机端到端

GUI 只做"能不能正常构建"的冒烟测试，并在没有图形显示环境时自动 `skipTest`，保证无头 CI 不炸。而真正"下载→初始化→改密→重置→Redis 设密码/内存"这种端到端流程，则靠**驱动真实桌面的自动化**在真机上跑一遍，作为发布前的验收。三层结合——**纯逻辑单测保证正确性、GUI 冒烟保证不崩、真机端到端保证体验**——是这个"难测"项目能持续迭代不返工的关键。

---

<a id="c14"></a>

## 十四、GUI 交互与体验设计

工具再强，界面丑、操作绕也没人爱用。DevBox 用 tkinter 也能做出不错的体验，这里分享几个设计与细节。

### 14.1 布局与主题

整体是"顶部标题区 + 左侧工具列表 + 右侧 Notebook 标签页 + 底部状态栏"的经典布局。主题用 `ttk` 的 clam 引擎 + 一套**配色令牌**（page/card/primary/border/text…），浅色/深色一键切换；连 tkinter 原生 `Listbox`、Combobox 下拉的配色，都用 `option_add("*TCombobox*Listbox.background", ...)` 和手动着色统一。所有装饰性配置都包在 `try/except` 里，**任何一步失败只降级、绝不影响功能**。

### 14.2 把"切换版本"从两步压成一步

最初切换版本要"在列表点选中某行 → 再点『设为当前』"两步。我加了两个快捷入口：**工具栏的『当前版本』下拉框（选中即切换）** 和 **双击列表行即设为当前**，把高频操作压到一步。下拉选择内部其实还是复用同一套 `set_current → write_shims → sync_homes` 逻辑，只是入口更近。

### 14.3 密码输入对话框：可见切换 + 合理尺寸 + 复制

改密/重置/建用户原本要用好几个 `simpledialog.askstring` 串联，弹窗小、不能看明文、来回好几下。我封装了一个通用 `_FormDialog`：**多字段一屏输入、每个密码框带"显示"勾选切换明文/掩码、统一合理尺寸、回车确认/Esc 取消**；把"当前/新/确认"三框合并到一个对话框，一次提交。初始化生成的临时密码则用专门的 `_TempPasswordDialog`：明文可选中、可隐藏、带"复制"按钮一键写剪贴板。

```python
class _FormDialog(tk.Toplevel):
    """密码/表单对话框：密码可见切换、统一尺寸、回车确认。"""
    def _toggle(self, key, shown):
        # 关键：StringVar/BooleanVar 必须挂到 self，否则被 GC 后输入框会变空
        self._entries[key].config(show="" if shown.get() else "*")
```

这里还藏着第十三章提过的那个 `StringVar` 被 GC 的坑——正因为对话框里的变量都挂在 `self` 上，才不会"偶发显示为空"。

### 14.4 体验细节

下载进度用"百分比 + 文本状态"双显示、切换工具时保留进度；所有错误提示中文化并给出下一步建议（比如"当前密码不正确，若已忘记请改用重置密码"）；密码在日志里一律掩码；致命异常用中文弹窗兜底，而不是甩一个 PyInstaller 的英文 traceback。这些细节不改变功能，却决定了"别人愿不愿意用它"。

---

<a id="c15"></a>

## 十五、踩坑集锦：那些文档不会告诉你的细节

这一章把全文散落各处的"坑"集中列一遍，多数都是真机上反复验证、抓日志定位出来的，价值极高：

1. **配置文件编码（GBK vs UTF-8）**：`my.ini`、`redis.conf`、`shim.cfg`、shim bat —— 只要文件里嵌了"含中文的绝对路径"、且要被原生 Windows 程序（mysqld/redis-server/cmd）读取，就必须用系统 ANSI(GBK) 写。用 UTF-8 会乱码，表现为"数据目录不可用""Could not open logfile""目标不存在"。
2. **mysql.exe 客户端不认中文 `--defaults-file`**：服务端 mysqld 能读，客户端却报 `Failed to open required defaults file`。改用 `--no-defaults -h -P` 显式连接规避。
3. **ibdata1 must be writable**：重置密码时第二个临时 mysqld 与常驻服务争用数据目录锁。解法是"让常驻服务自己加载 init-file"，单实例，从架构上消灭冲突；`CreateFileW` 探测字节范围锁不可靠。
4. **Box 浅合并污染**：`{**DEFAULT, **loaded}` 会共享嵌套 dict，导致跨实例污染。必须 `copy.deepcopy(DEFAULT)` 再 `update`。
5. **tkinter 局部 StringVar 被 GC**：对话框 `__init__` 里的 `tk.StringVar` 若只是局部变量、仅通过 `textvariable` 绑定，方法返回后会被回收并 unset 底层 Tcl 变量，导致输入框"偶发变空"。必须把 Variable 挂到 `self` 上保持引用。
6. **subprocess 窗口闪烁**：GUI 里调用任何外部命令都要 `creationflags=CREATE_NO_WINDOW`，否则每调一次闪一个黑框。
7. **下载源会漂移**：镜像 URL 今年能用明年就 404（MySQL 第三方镜像全挂）。要实测、要多源回退、关键源优先用官方 CDN。
8. **系统 PATH 优先级**：shim 必须前置到"系统级"PATH 才能压过系统已有同名命令；只写用户级会失效。
9. **NSIS 卸载注册表项默认不写**：不写 `Uninstall\DevBox` 键 + 不加 `SetRegView 64`，"设置→应用"里就看不到、卸不掉。
10. **PowerShell 假象**：脚本向 stderr 输出会被 PowerShell 当作错误（ExitCode 1 / NativeCommandError），要以后续业务输出（如 `Ran N tests OK`）为准。

这些坑有一个共同点：**它们都不在"正常路径"上，只在"中文环境 / 竞态 / 边界 / 权限"这些真实世界的褶皱里才暴露**。这也正是"自己造轮子"最值钱的地方——把别人踩过的坑，用工程手段固化成代码与测试。

---

<a id="c16"></a>

## 十六、总结与可扩展方向

回过头看，DevBox 用一套"标准库 + tkinter"的轻量实现，把"多版本开发环境"这件事的完整生命周期——**下载、安装、共存、切换、服务化、卸载**——收敛成了图形化的几次点击。它的几个核心设计值得复用：

- **shim 透明代理**：用"PATH 里一个固定代理目录 + 一份可改写的指向配置"实现零抖动切换，是解决"环境变量地狱"的优雅范式；
- **多实例服务化**：用"独立端口/服务名/数据目录/配置目录"四隔离，让数据库类环境也能多版本和平共存；
- **残留扫描式卸载**：先扫描、再清理、保护系统来源，把"卸载干净"做成可交付的能力；
- **单实例规避竞态**：重置密码从"再起一个实例"改为"让常驻服务自己加载 init-file"，用架构而非补丁消灭锁冲突；
- **面向真实世界的健壮性**：GBK 编码、`--no-defaults`、UAC 提权、原子保存、路径遍历防护——都是被中文 Windows 与真实数据"教育"出来的。

可扩展的方向也很清晰：

1. **更多环境**：接入 .NET、Go、Rust、Android SDK 等，只需新增一个 `Provider`（定义 `exe_names/bin_sub/install_markers/mirror_urls/post_install`）并登记到 `TOOL_ORDER`，几乎零改动其余模块——这正是 Provider 抽象的红利。
2. **项目级环境绑定**：在 `.devbox` 里声明项目所需版本，进入目录自动切换（类似 direnv + 版本管理）。
3. **离线源 / 私有镜像**：企业内网可配置私有下载源，`build_urls` 已预留镜像优先级。
4. **健康检查与监控**：对 MySQL/Redis 服务做端口连通性、内存占用、日志关键字的轻量巡检与告警。
5. **命令行版本**：`mysqlsvc/redissvc/uninstall` 等模块本就无 UI 依赖，加一层 CLI 即可服务无 GUI 的服务器场景。

如果你也正被"多版本环境"折磨，希望这篇从架构到踩坑的复盘能给你一些启发——无论是直接用 DevBox，还是借鉴其中"shim 透明代理""多实例服务化""残留式卸载"这几个可迁移的设计思想。欢迎在评论区聊聊你管理开发环境的野路子。

> 项目已开源（MIT，作者 子柒），含中英双语 README 与版本化安装包下载。若本文对你有帮助，欢迎点赞、收藏、关注。

---

<a id="c17"></a>

## 十七、版本迭代：tkinter → PySide6，以及 1.0.2 的服务注册坑

正文写于 tkinter 时期。后续版本把界面整体迁移到了 **PySide6（Qt Widgets）**：业务层（`config/providers/downloader/shim/env/mysqlsvc/redissvc/uninstall/systemscan`）零改动，只重写表现层——`app/ui/` 下主窗口 + 五页面 + 对话框 + QSS 设计令牌 + `PostBridge` 线程桥，迁移映射与行为差异见仓库 `docs/migration_guide.md`。tkinter 时代的踩坑（StringVar 被 GC、ttk 配色漏刷等）在 Qt 里自然消失，但**新的坑只会换地方出现**。

### 17.1 v1.0.1：Redis 新版 Windows 构建

接入 `download.redis.io/releases/` 官方版本号索引，映射到 redis-windows 社区 msys2 构建，支持 6.x/7.x/8.x；`redis.conf` 编码随构建类型切换（移植版 GBK / 社区构建 UTF-8）；GitHub 镜像漂移到 `ghfast.top` / `gh-proxy.com` / `ghproxy.net`。

### 17.2 v1.0.2：「服务名无效」背后的包装器真相

用户反馈 Redis 7.4.5 点启动报 **NET HELPMSG 2185「服务名无效」**。排查发现服务列表里根本没有 `Redis_7_4_5`——旧实现调用 `RedisService.exe install --service-name ...`，而社区包的 `RedisService.exe` **只是服务运行包装器，不认任何 install 子命令**（包内 `install_redis_service.bat` 写得明明白白：官方注册方式是 `sc create Redis binpath="...\RedisService.exe -c ...\redis.conf"`）。于是改为：

```python
binpath = '"%s" -c "%s"' % (root / "RedisService.exe", conf)
cmd = ["sc", "create", name, "binpath=", binpath,
       "start=", "auto", "DisplayName=", "DevBox Redis %s" % ver]
```

真机验证：CreateService 成功 → `net start` 成功 → 状态运行中 → `redis-cli -p 6380 ping` 回 PONG。同时给 MySQL/Redis 的启停加了「未安装先提示安装」的友好拦截，2185 原文不再甩给用户。**教训：第三方包的「服务包装器」能力要以包内脚本/README 为准，不能想当然套移植版的参数习惯。**

### 17.3 v1.0.2：交互割裂感的消除

- **服务页「管理版本」下拉框**：不再要求先在左侧列表选中版本，进入页签自动关联**运行中**的实例（子线程探测 + 代数号丢弃过期结果），手动下拉只切换管理实例、不影响客户端当前版本。
- **全链路停旧启新**：补齐「下载安装完成自动设为当前」这条绕过切换链路的路径，任何切换都先停旧服务、清残留进程再启新。
- **行选中视觉统一**：单击整行浅蓝、当前版本浅绿加粗；去掉单元格点状焦点框（`QStyledItemDelegate` 清 `State_HasFocus`）；配色改由 item 画刷控制，QSS 不再覆盖选中色——「选中」与「当前」两种语义不再互相打架。
- **密码对话框**：「显示」勾选从错位的嵌套布局移到输入框右侧垂直居中；宽度按最长标签自适应，长中文标签不再被裁。

这些改动都不大，但共同指向一个原则：**状态语义要在视觉上自洽**——用户一眼能分清「我选中了谁」「当前激活的是谁」「正在运行的是谁」，工具才谈不上割裂。

