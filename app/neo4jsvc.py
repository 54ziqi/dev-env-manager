# -*- coding: utf-8 -*-
"""DevBox Neo4j 服务端实例管理（UI 无关，便于单独测试）。

Neo4j 与 MySQL / Redis  alike，属于「需要后台常驻的服务型软件」，但多了三条
必须显式建模的约束：

1. **依赖 JVM**：Windows zip 发行包不含 Java 运行时。启动、安装服务、执行
   ``neo4j-admin`` 之前都要通过 :mod:`app.deps` 校验当前 JDK 版本并注入
   ``JAVA_HOME``。shim 的全局 ``JAVA_HOME`` 注入只覆盖经 shim 转发的命令，
   直接调用 ``bin\\neo4j.bat`` 时必须由本模块自己注入。官方还特别说明：服务
   安装后 Java 路径会固化在服务配置里，**更换 JDK 后必须执行
   ``windows-service update`` 并重启**（见 :func:`update_service`）。
2. **初始化与密码**：默认用户固定为 ``neo4j``。密码可在首次启动前用
   ``set-initial-password`` 预设，否则为默认密码 ``neo4j`` 且首次登录强制修改。
   命令随版本分代：4.x 为 ``neo4j-admin set-initial-password``，
   5.3+ 为 ``neo4j-admin dbms set-initial-password``（官方标注 Introduced in 5.3）。
   已知旧密码时用 ``ALTER CURRENT USER SET PASSWORD FROM 'old' TO 'new'``；
   忘记密码时按官方 Password and user recovery 流程：停机 → 临时
   ``dbms.security.auth_enabled=false`` 且仅允许 localhost → 在 ``system`` 库执行
   ``ALTER USER neo4j SET PASSWORD '...'`` → 停机 → **还原配置** → 启动。
   还原放在 ``finally`` 中，任何异常都不会把数据库留在「无认证」状态。
3. **建库能力取决于版本**：``CREATE DATABASE`` 属于企业版功能；官方
   Database administration 明确写着「Community Edition can have exactly one
   standard database」，社区版直接使用默认的 ``neo4j`` 库。

多实例隔离策略（与 mysqlsvc / redissvc 一致）：
- 每个版本使用独立的实例目录 ``<runtime_dir>/neo4j-instances/<ver>``，
  通过 ``NEO4J_CONF`` 指向该目录，data / logs 也放在其中，避免升级覆盖数据；
- 每个版本使用独立的 Bolt / HTTP 端口（7687 / 7474 起按版本排序递增）；
- 官方 Windows 服务名固定为 ``neo4j``，**同一时间只能有一个版本注册服务**，
  因此 :func:`install_service` 会先卸载同名旧服务，:func:`switch_active` 负责
  停旧卸旧 → 装新启新。

**非 ASCII 路径桥接（重要）**：Neo4j 官方 Windows 启动器（Bootloader 与
PowerShell 模块）会把含中文的安装路径转义成 ``\\uXXXX`` 字面量再用，导致
「Config file does not exist」「Couldn't find prunsrv file」等假性错误
（实测 Java 本身处理中文路径正常，缺陷在 Neo4j 的参数重组环节；社区版
zip 的 bin\\tools\\prunsrv-amd64.exe 其实存在）。因此凡传给 Neo4j 的路径
——环境变量 NEO4J_HOME/NEO4J_CONF、命令行、以及写入 neo4j.conf 的
directories.* ——一律先经 :func:`_bridge` 映射到 ``runtime_dir`` 的 ASCII
junction（建在 ProgramData/LOCALAPPDATA 下，无需管理员权限）；桥接不可
用时回退真实路径。Python 自身的文件读写（写 conf、扫描、卸载）仍用真实
路径，不受影响。

设计约定：仅依赖标准库；所有外部命令带超时 / GBK 容错编码 / 无窗口；
异常统一转成 ``{"ok", "message", ...}``；密码通过环境变量与 stdin 传递，
不写入命令行与日志。
"""

import hashlib
import os
import re
import subprocess
import time
from pathlib import Path

from app import deps
from app.providers import PROVIDERS

# 命令默认超时（秒）
_TIMEOUT_SHORT = 30     # 状态查询 / sc query
_TIMEOUT_NORMAL = 120   # 服务安装、启停、admin 命令
_TIMEOUT_START = 180    # 启动与等待就绪可能较慢

#: 官方 Windows 服务名（固定，无法按版本命名）
SERVICE_NAME = "neo4j"
#: 原生用户，官方固定且初始化阶段不可更改
DEFAULT_USER = "neo4j"
#: 未在首次启动前预设时的默认密码（首次登录会被强制修改）
DEFAULT_PASSWORD = "neo4j"
#: 官方默认最小密码长度（dbms.security.auth_minimum_password_length）
MIN_PASSWORD_LENGTH = 8

# sc query 的 STATE 数值 -> 中文状态文本
_STATE_TEXT = {
    1: "已停止",
    2: "正在启动",
    3: "正在停止",
    4: "运行中",
    5: "正在继续",
    6: "正在暂停",
    7: "已暂停",
}

# 数据库名保守校验：字母开头，仅字母/数字/下划线，长度 <= 63（官方不建议含点号）
_DB_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,62}$")

# 初始密码必须作为 .bat 命令行参数传递，禁止 cmd 元字符与空白，避免被 shell 解释。
# 允许 ! / ' / , / ; 等常见密码字符：cmd 默认未开启延迟变量扩展，且 Cypher 语句
# 中的单引号由 _cypher_quote 单独转义。
_CMD_UNSAFE = set("\"&<>()^%| \t\r\n")


# --------------------------------------------------------------------------- #
# 内部工具
# --------------------------------------------------------------------------- #

def _result(ok, message, **extra):
    """统一构造结果字典。"""
    data = {"ok": bool(ok), "message": str(message)}
    data.update(extra)
    return data


def _version_root(box, ver):
    """返回该版本的安装根目录 Path；未登记时抛出 RuntimeError。"""
    record = box.find_installed("neo4j", ver)
    if not record or not record.get("path"):
        raise RuntimeError("未找到 Neo4j %s 的安装记录，请先安装该版本。" % ver)
    return Path(record["path"])


def _bin_dir(box, ver):
    """返回该版本的 bin 目录（neo4j.bat / neo4j-admin.bat 所在目录）。

    供命令行调用时必须走 :func:`_run_root`（ASCII 桥接）；本函数保留真实
    路径语义，供纯 Python 文件操作使用。
    """
    return PROVIDERS["neo4j"].bin_path(_version_root(box, ver))


def _bin_dir_run(box, ver):
    """命令行用的 bin 目录（必要时经 ASCII 桥接）。"""
    return PROVIDERS["neo4j"].bin_path(_run_root(box, ver))


# --------------------------------------------------------------------------- #
# ASCII 路径桥接（绕开 Neo4j 启动器的非 ASCII 路径缺陷）
# --------------------------------------------------------------------------- #

def _needs_ascii_bridge(text):
    """路径含非 ASCII 字符时需要桥接。

    Neo4j 官方启动器（Bootloader / PowerShell 模块）在 Windows 上处理非 ASCII
    安装路径时会把路径转义成 ``\\uXXXX`` 字面量再使用，导致「Config file does
    not exist」「Couldn't find prunsrv file」等假性文件缺失错误（实测复现：
    Java 自身处理中文路径完全正常，问题出在 Neo4j 的参数重组环节）。
    """
    return any(ord(ch) > 127 for ch in str(text))


def _is_pure_ascii(text):
    """路径是否不含非 ASCII 字符（供测试与日志判断）。"""
    return not _needs_ascii_bridge(text)


def _bridge_base_candidates():
    """候选桥接根目录：必须自身是纯 ASCII 且可写。"""
    candidates = []
    program_data = os.environ.get("ProgramData", r"C:\ProgramData")
    if program_data:
        candidates.append(Path(program_data) / "DevBox")
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        candidates.append(Path(local_app) / "DevBox")
    return candidates


def _ascii_bridge(box):
    """为 ``runtime_dir`` 建立纯 ASCII 的 junction 根，返回其路径或 None。

    - runtime_dir 本身是纯 ASCII 时不需要桥接，返回 None；
    - junction 放在系统级 ASCII 目录（ProgramData 优先，LOCALAPPDATA 兜底），
      名字带 runtime_dir 的摘要，避免多个数据目录互相覆盖；
    - junction 创建失败（权限/文件系统限制）时返回 None，调用方回退真实路径。
    """
    runtime = str(Path(box.data["runtime_dir"]))
    if not _needs_ascii_bridge(runtime):
        return None
    digest = hashlib.md5(runtime.lower().encode("utf-8")).hexdigest()[:10]
    for base in _bridge_base_candidates():
        if _needs_ascii_bridge(base):
            continue
        link = base / ("neo4j-" + digest)
        try:
            link.parent.mkdir(parents=True, exist_ok=True)
            if link.exists():
                # 已存在：校验指向；指错就重建（删除 junction 只删链接不删目标）
                try:
                    current = os.readlink(str(link))
                except OSError:
                    current = ""
                if current.startswith("\\\\?\\"):
                    current = current[4:]
                if current.lower().rstrip("\\/") != runtime.lower().rstrip("\\/"):
                    link.rmdir()
                    _winapi_create_junction(runtime, str(link))
            else:
                _winapi_create_junction(runtime, str(link))
            # 冒烟验证可达
            if os.path.isdir(str(link)):
                return str(link)
        except OSError:
            continue
    return None


def _winapi_create_junction(target, link):
    """创建目录联接（junction，无需管理员权限）；仅 Windows 可用。"""
    try:
        import _winapi  # noqa: PLC0415 - 标准库私有模块，仅 Windows 存在
        _winapi.CreateJunction(target, link)
    except ImportError:  # pragma: no cover - 非 Windows 测试环境
        raise OSError("junction 仅支持 Windows")


def _bridge(path, box):
    """把 ``runtime_dir`` 下的路径映射为 ASCII junction 路径；不可用时原样返回。"""
    text = str(path)
    link_root = _ascii_bridge(box)
    if not link_root:
        return path
    runtime = str(Path(box.data["runtime_dir"]).resolve())
    try:
        resolved = str(Path(path).resolve())
    except OSError:
        resolved = text
    prefix = resolved.lower()
    if not prefix.startswith(runtime.lower().rstrip("\\/")):
        return path
    suffix = resolved[len(runtime):]
    return Path(link_root.rstrip("\\/") + suffix)


def _run_root(box, ver):
    """命令行 / 环境变量用的版本根目录（必要时经 ASCII 桥接）。"""
    return _bridge(_version_root(box, ver), box)


def _run_instance(box, ver):
    """命令行 / 环境变量用的实例目录（必要时经 ASCII 桥接）。"""
    return _bridge(instance_dir(box, ver), box)


def _run(cmd, cwd=None, env=None, timeout=_TIMEOUT_NORMAL, log_cb=None,
         stdin_text=None, masked=()):
    """执行外部命令，返回 ``(ok, output)``；异常一律转成 ``(False, 文本)``。

    ``masked`` 中的敏感字符串在日志里替换为 ``******``（密码绝不落日志）。
    ``stdin_text`` 非空时作为子进程标准输入传入（用于向 cypher-shell 送 Cypher）。
    """
    display = " ".join(str(c) for c in cmd)
    for secret in masked:
        if secret:
            display = display.replace(str(secret), "******")
    if log_cb:
        try:
            log_cb("> " + display)
        except Exception:  # noqa: BLE001 - 回调异常不得影响主流程
            pass

    kwargs = {
        "cwd": str(cwd) if cwd else None,
        "capture_output": True,
        "text": True,
        "encoding": "gbk",
        "errors": "replace",
        "timeout": timeout,
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
    }
    if env is not None:
        kwargs["env"] = env
    if stdin_text is not None:
        kwargs["input"] = stdin_text

    try:
        proc = subprocess.run([str(c) for c in cmd], **kwargs)
    except FileNotFoundError:
        return False, "命令不存在或无法执行：%s" % cmd[0]
    except subprocess.TimeoutExpired:
        return False, "命令执行超时（%s 秒）。" % timeout
    except OSError as exc:
        return False, "命令执行失败：%s" % exc

    output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    for secret in masked:
        if secret:
            output = output.replace(str(secret), "******")
    if log_cb and output:
        try:
            log_cb(output)
        except Exception:  # noqa: BLE001
            pass
    return proc.returncode == 0, output


def _cypher_quote(value):
    """把字符串转义成 Cypher 单引号字面量（防止引号/反斜杠破坏语句）。"""
    text = str(value).replace("\r", "").replace("\n", "")
    text = text.replace("\\", "\\\\").replace("'", "\\'")
    return "'%s'" % text


def validate_password(password):
    """校验密码：至少 8 位、无空白与 cmd 元字符；返回错误说明或空串。"""
    text = str(password or "")
    if len(text) < MIN_PASSWORD_LENGTH:
        return "密码至少需要 %d 位。" % MIN_PASSWORD_LENGTH
    bad = sorted({c for c in text if c in _CMD_UNSAFE})
    if bad:
        return "密码不能包含空格或命令行特殊字符（%s），请更换后重试。" % " ".join(bad)
    return ""


def validate_db_name(name):
    """校验数据库名；返回错误说明或空串。"""
    text = str(name or "").strip()
    if not _DB_NAME_RE.match(text):
        return "数据库名需以字母开头，仅含字母/数字/下划线且不超过 63 个字符。"
    return ""


# --------------------------------------------------------------------------- #
# 命名 / 端口 / 目录 / 配置
# --------------------------------------------------------------------------- #

def service_name(ver=None):
    """返回官方固定的 Windows 服务名 ``neo4j``（多版本不能同时注册）。"""
    return SERVICE_NAME


def instance_dir(box, ver):
    """返回该版本的实例目录：``<runtime_dir>/neo4j-instances/<ver>``。

    刻意不与安装目录 ``<runtime_dir>/neo4j/<ver>`` 重合：后者会被
    ``Provider.scan_installed`` 当作「版本目录」扫描；同时把 data / conf 放在
    NEO4J_HOME 之外也是官方 Windows 安装手册推荐的做法（便于升级不丢数据）。
    """
    return Path(box.data["runtime_dir"]) / "neo4j-instances" / str(ver)


def conf_path(box, ver):
    """返回该版本的 ``neo4j.conf`` 路径（通过 NEO4J_CONF 传给服务）。"""
    return instance_dir(box, ver) / "neo4j.conf"


def _version_index(box, ver):
    """返回该版本在「安装登记顺序」中的下标（端口分配依据）。

    这里**刻意不排序**：``box.installed_list`` 保持登记先后，新增版本只会追加到
    末尾，已有版本的下标与端口不变。若按版本号排序，新增一个 4.4 会让已装的
    5.26 端口从 7687 漂移到 7688，而它的 neo4j.conf 与已注册服务仍用旧端口，
    造成配置与实例不一致。代价是卸载中间版本后其余版本端口会前移，与
    MySQL / Redis 的既有行为一致（切换版本时会重写配置并停旧启新）。
    """
    vers = [str(r.get("ver", "")) for r in box.installed_list("neo4j")]
    ver = str(ver)
    return vers.index(ver) if ver in vers else len(vers)


def instance_port(box, ver):
    """为该版本分配独立 Bolt 端口（7687 + 稳定下标）。"""
    return 7687 + _version_index(box, ver)


def http_port(box, ver):
    """为该版本分配独立 HTTP 端口（7474 + 稳定下标）。"""
    return 7474 + _version_index(box, ver)


def browser_url(box, ver):
    """返回 Neo4j Browser 地址。"""
    return "http://127.0.0.1:%d/browser/" % http_port(box, ver)


def _conf_lines(box, ver, overrides=None):
    """按版本生成 ``neo4j.conf`` 文本行。

    Neo4j 5.0 把配置键从 ``dbms.connector.*`` / ``dbms.directories.*``
    重命名为 ``server.*``，写错前缀会导致「Unrecognized setting」启动失败，
    因此必须按主版本分支。``overrides`` 用于密码恢复时临时禁用认证。
    """
    major = PROVIDERS["neo4j"].major(ver)
    inst = instance_dir(box, ver)
    # 写入 conf 的目录必须经 ASCII 桥接：Java 按 conf 内容原样使用这些路径，
    # 非 ASCII 会再次触发启动器转义缺陷（实测 logs/data/plugins 全部失效）。
    run_inst = _run_instance(box, ver)
    run_root = _run_root(box, ver)
    bolt = instance_port(box, ver)
    http = http_port(box, ver)
    fwd = lambda p: str(p).replace("\\", "/")  # noqa: E731 - 仅用于路径规范化

    settings = {}
    if major >= 5:
        settings.update({
            "server.default_listen_address": "127.0.0.1",
            "server.bolt.enabled": "true",
            "server.bolt.listen_address": "127.0.0.1:%d" % bolt,
            "server.http.enabled": "true",
            "server.http.listen_address": "127.0.0.1:%d" % http,
            "server.https.enabled": "false",
            "server.directories.data": fwd(run_inst / "data"),
            "server.directories.logs": fwd(run_inst / "logs"),
            "server.directories.plugins": fwd(run_root / "plugins"),
        })
    else:
        # 4.x（及 3.x）旧键名
        settings.update({
            "dbms.default_listen_address": "127.0.0.1",
            "dbms.connector.bolt.enabled": "true",
            "dbms.connector.bolt.listen_address": "127.0.0.1:%d" % bolt,
            "dbms.connector.http.enabled": "true",
            "dbms.connector.http.listen_address": "127.0.0.1:%d" % http,
            "dbms.connector.https.enabled": "false",
            "dbms.directories.data": fwd(run_inst / "data"),
            "dbms.directories.logs": fwd(run_inst / "logs"),
            "dbms.directories.plugins": fwd(run_root / "plugins"),
        })

    # 认证相关键在 4.x / 5.x / 2025.x 官方恢复文档中均为 dbms.security.*
    settings.update({
        "dbms.security.auth_enabled": "true",
        "dbms.security.auth_minimum_password_length": str(MIN_PASSWORD_LENGTH),
    })
    settings.update(overrides or {})

    lines = [
        "# 由 DevBox 生成，供 NEO4J_CONF 指向；请勿直接修改包内 conf/neo4j.conf",
        "# Neo4j %s / %s" % (ver, PROVIDERS["neo4j"].edition(ver)),
    ]
    lines.extend("%s=%s" % (k, v) for k, v in settings.items())
    return lines


def write_conf(box, ver, overrides=None, log_cb=None):
    """生成（覆盖写入）该版本的实例配置，返回 conf 的 Path。"""
    inst = instance_dir(box, ver)
    try:
        inst.mkdir(parents=True, exist_ok=True)
        (inst / "data").mkdir(parents=True, exist_ok=True)
        (inst / "logs").mkdir(parents=True, exist_ok=True)
        # Java 读取 conf 使用 UTF-8；路径统一正斜杠避免反斜杠转义
        conf_path(box, ver).write_text(
            "\n".join(_conf_lines(box, ver, overrides)) + "\n", encoding="utf-8"
        )
    except OSError as exc:
        raise RuntimeError("写入 Neo4j 实例配置失败：%s" % exc)
    if log_cb:
        try:
            log_cb("已生成实例配置：%s" % conf_path(box, ver))
        except Exception:  # noqa: BLE001
            pass
    return conf_path(box, ver)


def _neo4j_env(box, ver, extra=None):
    """构造 Neo4j 原生 bat 所需的环境变量（含 JVM 注入）。

    ``NEO4J_HOME`` / ``NEO4J_CONF`` 走 ASCII 桥接：环境变量同样会被 Neo4j
    启动器按非 ASCII 转义处理，必须给纯 ASCII 路径。
    """
    base = {
        "NEO4J_HOME": str(_run_root(box, ver)),
        "NEO4J_CONF": str(_run_instance(box, ver)),
    }
    if PROVIDERS["neo4j"].edition(ver) == "enterprise":
        # 官方：企业版首次运行前必须接受商业/评估许可
        base["NEO4J_ACCEPT_LICENSE_AGREEMENT"] = "yes"
    base.update(extra or {})
    return deps.build_java_env(box, base)


def _require_java(box, ver):
    """启动类动作的 JDK 前置校验；失败返回错误结果字典，成功返回 None。"""
    try:
        status = deps.check_java(box, ver)
    except Exception as exc:  # noqa: BLE001
        return _result(False, "JDK 依赖检查失败：%s" % exc)
    if status.get("level") == "error":
        return _result(False, status.get("message", "JDK 版本不满足要求。"),
                       dependency=status)
    return None


def _cmd(box, ver, *args):
    """构造 ``neo4j.bat <args>`` 命令（bin 路径经 ASCII 桥接）。"""
    return [str(_bin_dir_run(box, ver) / "neo4j.bat")] + [str(a) for a in args]


def _admin_cmd(box, ver, *args):
    """构造 ``neo4j-admin.bat <args>`` 命令（bin 路径经 ASCII 桥接）。"""
    return [str(_bin_dir_run(box, ver) / "neo4j-admin.bat")] + [str(a) for a in args]


def _shell_cmd(box, ver, database="system"):
    """构造 ``cypher-shell.bat`` 命令（凭据走环境变量，不写入命令行）。"""
    port = instance_port(box, ver)
    return [
        str(_bin_dir_run(box, ver) / "cypher-shell.bat"),
        "-a", "bolt://127.0.0.1:%d" % port,
        "-u", DEFAULT_USER,
        "-d", database,
        "--non-interactive",
        "--format", "plain",
    ]


def _cypher(box, ver, statement, password="", database="system",
            log_cb=None, timeout=_TIMEOUT_NORMAL):
    """通过 stdin 执行一条 Cypher 管理语句，返回 ``(ok, output)``。

    官方 cypher-shell 支持 ``NEO4J_USERNAME`` / ``NEO4J_PASSWORD`` 环境变量，
    也支持从 stdin 管道送入语句；两者结合可让密码完全不出现在命令行里。
    """
    env = _neo4j_env(box, ver, {
        "NEO4J_USERNAME": DEFAULT_USER,
        "NEO4J_PASSWORD": str(password or ""),
        "NEO4J_DATABASE": database,
    })
    cmd = _shell_cmd(box, ver, database)
    return _run(cmd, env=env, timeout=timeout, log_cb=log_cb,
                stdin_text=statement.strip().rstrip(";") + ";\n",
                masked=(password,))


# --------------------------------------------------------------------------- #
# 依赖检查（供 UI 单独调用）
# --------------------------------------------------------------------------- #

def check_dependency(box, ver):
    """返回 Neo4j 版本与当前 JDK 的兼容性检查结果（结果字典）。"""
    try:
        status = deps.check_java(box, ver)
    except Exception as exc:  # noqa: BLE001
        return _result(False, "JDK 依赖检查失败：%s" % exc)
    req = status.get("requirement") or {}
    message = status.get("message", "")
    if status.get("level") == "ok":
        message += "\n" + deps.JDK_VENDOR_HINT
    return _result(
        status.get("ok", False),
        message,
        level=status.get("level", "error"),
        java_home=status.get("java_home"),
        java_ver=status.get("java_ver"),
        java_major=status.get("java_major"),
        required=req.get("label", ""),
        note=req.get("note", ""),
        source=req.get("source", ""),
    )


# --------------------------------------------------------------------------- #
# 初始化与密码
# --------------------------------------------------------------------------- #

def _already_started(box, ver):
    """判断数据库是否已经启动过（set-initial-password 仅允许首次启动前执行一次）。"""
    candidates = (
        instance_dir(box, ver) / "data" / "databases",
        _version_root(box, ver) / "data" / "databases",
    )
    for path in candidates:
        try:
            if path.is_dir() and any(path.iterdir()):
                return True
        except OSError:
            continue
    return False


def initialize(box, ver, password, log_cb=None):
    """首次启动前初始化：生成实例配置 + 为 ``neo4j`` 用户预设初始密码。

    官方约定：``set-initial-password`` 只能在数据库第一次启动前使用一次；
    若不预设则默认密码为 ``neo4j``，首次登录时强制修改。
    """
    err = validate_password(password)
    if err:
        return _result(False, err)
    blocked = _require_java(box, ver)
    if blocked:
        return blocked
    try:
        if _already_started(box, ver):
            return _result(
                False,
                "检测到该版本已有数据库数据，说明 DBMS 已经启动过。\n"
                "set-initial-password 仅能在首次启动前执行一次；"
                "请改用「修改密码」（已知旧密码）或「重置密码」（忘记密码）。",
            )
        write_conf(box, ver, log_cb=log_cb)
        env = _neo4j_env(box, ver)
        args = PROVIDERS["neo4j"].initial_password_args(ver, password)
        ok, output = _run(_admin_cmd(box, ver, *args), cwd=_run_root(box, ver),
                          env=env, timeout=_TIMEOUT_NORMAL, log_cb=log_cb,
                          masked=(password,))
    except (RuntimeError, OSError) as exc:
        return _result(False, str(exc))
    if not ok:
        return _result(False, "设置初始密码失败：%s" % output)
    return _result(
        True,
        "初始化完成：默认用户 neo4j，初始密码已预设。\n"
        "接下来可「安装服务」并「启动」，浏览器访问 %s。" % browser_url(box, ver),
        user=DEFAULT_USER,
    )


def change_password(box, ver, old_password, new_password, log_cb=None):
    """已知旧密码时修改当前用户密码（官方 ``ALTER CURRENT USER`` 语法）。

    该命令只对已登录用户有效，且**不能在禁用认证时执行**，因此要求服务运行中。
    """
    err = validate_password(new_password)
    if err:
        return _result(False, err)
    if not old_password:
        return _result(False, "请输入当前密码。")
    blocked = _require_java(box, ver)
    if blocked:
        return blocked
    if service_status(box, ver) != "运行中":
        return _result(False, "服务未在运行；请先「启动」后再修改密码。")
    statement = "ALTER CURRENT USER SET PASSWORD FROM %s TO %s" % (
        _cypher_quote(old_password), _cypher_quote(new_password)
    )
    try:
        ok, output = _cypher(box, ver, statement, password=old_password,
                             log_cb=log_cb)
    except (RuntimeError, OSError) as exc:
        return _result(False, str(exc))
    if not ok:
        return _result(False, "修改密码失败（请确认当前密码正确）：%s" % output)
    return _result(True, "密码已修改。用户固定为 neo4j，新密码已生效。")


def reset_password(box, ver, new_password, log_cb=None):
    """忘记密码时按官方 Password and user recovery 流程重置。

    1. 停止服务；2. 临时写入 ``dbms.security.auth_enabled=false`` 并仅允许
    localhost（禁用 HTTP）；3. 启动后在 ``system`` 库执行
    ``ALTER USER neo4j SET PASSWORD '<new>' CHANGE NOT REQUIRED``；
    4. **finally** 停止服务、还原原配置、按原状态启动。

    配置还原放在 finally 中，任何异常都不会把实例留在无认证状态。
    """
    err = validate_password(new_password)
    if err:
        return _result(False, err)
    blocked = _require_java(box, ver)
    if blocked:
        return blocked

    conf = conf_path(box, ver)
    try:
        if not conf.is_file():
            write_conf(box, ver, log_cb=log_cb)
        original = conf.read_text(encoding="utf-8", errors="replace")
    except (OSError, RuntimeError) as exc:
        return _result(False, "读取实例配置失败：%s" % exc)

    was_running = service_status(box, ver) == "运行中"
    was_installed = service_installed(box, ver)
    installed_now = was_installed
    started_now = False
    recovery_ok = False
    recovery_output = ""

    try:
        # 1) 停机
        if was_running:
            if log_cb:
                log_cb("重置密码：正在停止服务...")
            stop_service(box, ver, log_cb)

        # 2) 临时禁用认证 + 仅本机 + 关闭 HTTP（官方安全要求）
        overrides = {
            "dbms.security.auth_enabled": "false",
        }
        if PROVIDERS["neo4j"].major(ver) >= 5:
            overrides["server.http.enabled"] = "false"
            overrides["server.default_listen_address"] = "127.0.0.1"
        else:
            overrides["dbms.connector.http.enabled"] = "false"
            overrides["dbms.default_listen_address"] = "127.0.0.1"
        if log_cb:
            log_cb("重置密码：临时禁用认证并限制为仅 localhost 访问。")
        write_conf(box, ver, overrides=overrides, log_cb=None)

        # 3) 安装（若尚未安装）并启动
        if not installed_now:
            # 保留恢复态 conf（auth_enabled=false），不能由安装流程覆盖回去
            res = install_service(box, ver, log_cb, rewrite_conf=False)
            if not res.get("ok"):
                return _result(False, "重置密码失败，无法安装服务：%s" % res.get("message", ""))
            installed_now = True
        res = start_service(box, ver, log_cb)
        if not res.get("ok"):
            return _result(False, "重置密码失败，无法启动服务：%s" % res.get("message", ""))
        started_now = True

        # 4) 等待 Bolt 就绪后执行 ALTER USER（官方示例用 ALTER USER neo4j SET PASSWORD）
        statement = "ALTER USER %s SET PASSWORD %s CHANGE NOT REQUIRED" % (
            DEFAULT_USER, _cypher_quote(new_password)
        )
        for attempt in range(12):
            ok, output = _cypher(box, ver, statement, password="", log_cb=log_cb,
                                 timeout=_TIMEOUT_SHORT)
            if ok:
                recovery_ok, recovery_output = True, output
                break
            recovery_output = output
            time.sleep(2)
        if not recovery_ok:
            return _result(False, "重置密码失败（服务未就绪或命令被拒绝）：%s" % recovery_output)
    except (RuntimeError, OSError) as exc:
        return _result(False, "重置密码失败：%s" % exc)
    finally:
        # 无论成功失败，都必须停服 → 还原认证配置 → 恢复原运行状态
        try:
            if started_now:
                stop_service(box, ver, log_cb)
            conf.write_text(original, encoding="utf-8")
            if log_cb:
                log_cb("已还原 neo4j.conf，认证重新启用。")
            if was_running or (was_installed and recovery_ok):
                start_service(box, ver, log_cb)
            elif not was_installed and installed_now:
                # 原本没有服务：恢复完成后卸载，避免留下意外注册的 Windows 服务
                uninstall_service(box, ver, log_cb)
        except Exception as exc:  # noqa: BLE001 - 还原失败必须如实告知
            if log_cb:
                log_cb("警告：还原配置/恢复服务失败：%s" % exc)

    return _result(
        True,
        "密码已重置：用户 neo4j，新密码已生效，认证配置已还原。\n"
        "若服务原本未运行，现已按原状态处理。",
    )


# --------------------------------------------------------------------------- #
# 数据库管理（社区版 / 企业版差异）
# --------------------------------------------------------------------------- #

def edition(ver):
    """返回 ``community`` / ``enterprise``。"""
    return PROVIDERS["neo4j"].edition(ver)


def create_database(box, ver, name, password, log_cb=None):
    """创建数据库：企业版执行 ``CREATE DATABASE ... IF NOT EXISTS WAIT``；社区版拒绝。

    官方依据：Operations Manual → Database administration 明确
    「Installations of Community Edition can have exactly one standard database」，
    且 Create databases 页面标注 Enterprise Edition。社区版应直接使用默认
    ``neo4j`` 库，无需（也不能）手动建库。
    """
    err = validate_db_name(name)
    if err:
        return _result(False, err)
    if edition(ver) == "community":
        return _result(
            False,
            "社区版不支持 CREATE DATABASE：按官方手册，Community Edition 只能有"
            " 1 个 standard database（默认名为 neo4j），另有内置的 system 库。\n"
            "请直接使用默认的 neo4j 数据库；如需多库请安装企业版"
            "（版本号带 -enterprise 后缀）。",
            level="info",
        )
    blocked = _require_java(box, ver)
    if blocked:
        return blocked
    if service_status(box, ver) != "运行中":
        return _result(False, "服务未在运行；请先「启动」后再创建数据库。")
    statement = "CREATE DATABASE %s IF NOT EXISTS WAIT" % name.strip()
    try:
        ok, output = _cypher(box, ver, statement, password=password, log_cb=log_cb)
    except (RuntimeError, OSError) as exc:
        return _result(False, str(exc))
    if not ok:
        return _result(False, "创建数据库失败：%s" % output)
    return _result(True, "数据库 %s 创建完成（或已存在）。" % name.strip())


def list_databases(box, ver, password, log_cb=None):
    """在 ``system`` 库执行 ``SHOW DATABASES``，返回原始输出。"""
    blocked = _require_java(box, ver)
    if blocked:
        return blocked
    if service_status(box, ver) != "运行中":
        return _result(False, "服务未在运行；请先「启动」后再查看数据库。")
    try:
        ok, output = _cypher(box, ver, "SHOW DATABASES", password=password,
                             log_cb=log_cb)
    except (RuntimeError, OSError) as exc:
        return _result(False, str(exc))
    if not ok:
        return _result(False, "查看数据库失败：%s" % output)
    return _result(True, "数据库列表：\n%s" % output, databases=output)


# --------------------------------------------------------------------------- #
# 服务生命周期
# --------------------------------------------------------------------------- #

def service_installed(box=None, ver=None):
    """判断 ``neo4j`` 服务是否已注册（sc query 1060 表示不存在）。"""
    ok, output = _run(["sc", "query", SERVICE_NAME], timeout=_TIMEOUT_SHORT)
    if ok:
        return True
    low = (output or "").lower()
    return not ("1060" in low or "does not exist" in low or "不存在" in (output or ""))


def service_status(box, ver):
    """返回服务状态中文文本（优先用该版本自带的 ``neo4j.bat status``）。"""
    try:
        env = _neo4j_env(box, ver)
        ok, output = _run(_cmd(box, ver, "status"), cwd=_run_root(box, ver),
                          env=env, timeout=_TIMEOUT_SHORT)
    except (RuntimeError, OSError):
        return "未知"
    low = (output or "").lower()
    if "not installed" in low or "not found" in low or "1060" in low:
        return "未安装"
    if "running" in low and "not running" not in low:
        return "运行中"
    if "not running" in low or "stopped" in low:
        return "已停止"
    if not ok:
        return "未安装" if not service_installed(box, ver) else "未知"
    # 回退到 sc query 的 STATE 数值
    state_ok, state_out = _run(["sc", "query", SERVICE_NAME], timeout=_TIMEOUT_SHORT)
    if state_ok:
        match = re.search(r"(?:STATE|状态)\s*:\s*(\d+)", state_out or "")
        if match:
            return _STATE_TEXT.get(int(match.group(1)), "未知")
    return "未知"


def install_service(box, ver, log_cb=None, rewrite_conf=True):
    """安装 Windows 服务（同名服务只能有一个，安装前自动卸载旧服务）。

    ``rewrite_conf=False`` 供密码恢复流程使用：此时 conf 已被临时改写为
    「禁用认证 + 仅 localhost」，安装服务不能把它覆盖回启用认证。
    """
    blocked = _require_java(box, ver)
    if blocked:
        return blocked
    try:
        # 每次安装都重写 conf，保证端口 / JDK 相关设置与当前登记一致；
        # 密码恢复流程通过 rewrite_conf=False 保留临时禁用认证的配置。
        if rewrite_conf or not conf_path(box, ver).is_file():
            write_conf(box, ver, log_cb=log_cb)
        env = _neo4j_env(box, ver)
        if service_installed(box, ver):
            if log_cb:
                log_cb("检测到已存在同名服务 %s，先卸载旧服务（官方服务名固定）。" % SERVICE_NAME)
            res = uninstall_service(box, ver, log_cb)
            if not res.get("ok"):
                return _result(False, "无法卸载旧服务：%s" % res.get("message", ""))
        args = PROVIDERS["neo4j"].service_args(ver, "install")
        ok, output = _run(_cmd(box, ver, *args), cwd=_run_root(box, ver),
                          env=env, timeout=_TIMEOUT_NORMAL, log_cb=log_cb)
    except (RuntimeError, OSError) as exc:
        return _result(False, str(exc))
    if not ok:
        return _result(False, "安装服务失败（需管理员权限）：%s" % output)
    return _result(True, "已安装 Neo4j Windows 服务 %s。" % SERVICE_NAME)


def uninstall_service(box, ver, log_cb=None):
    """卸载 Windows 服务（卸载前尽力停止）。"""
    try:
        env = _neo4j_env(box, ver)
        if service_status(box, ver) == "运行中":
            stop_service(box, ver, log_cb)
        args = PROVIDERS["neo4j"].service_args(ver, "uninstall")
        ok, output = _run(_cmd(box, ver, *args), cwd=_run_root(box, ver),
                          env=env, timeout=_TIMEOUT_NORMAL, log_cb=log_cb)
    except (RuntimeError, OSError) as exc:
        return _result(False, str(exc))
    if not ok:
        return _result(False, "卸载服务失败：%s" % output)
    return _result(True, "已卸载 Neo4j Windows 服务 %s。" % SERVICE_NAME)


def _lifecycle(box, ver, action, log_cb=None):
    """start / stop / restart / console 等通用动作的执行骨架。"""
    blocked = _require_java(box, ver)
    if blocked:
        return blocked
    try:
        env = _neo4j_env(box, ver)
        args = PROVIDERS["neo4j"].service_args(ver, action)
        ok, output = _run(_cmd(box, ver, *args), cwd=_run_root(box, ver),
                          env=env, timeout=_TIMEOUT_START, log_cb=log_cb)
    except (RuntimeError, OSError) as exc:
        return _result(False, str(exc))
    if not ok:
        return _result(False, "%s 失败：%s" % (action, output))
    return _result(True, "%s 完成。%s" % (action, output))


def start_service(box, ver, log_cb=None):
    """启动服务。"""
    return _lifecycle(box, ver, "start", log_cb)


def stop_service(box, ver, log_cb=None):
    """停止服务。"""
    return _lifecycle(box, ver, "stop", log_cb)


def restart_service(box, ver, log_cb=None):
    """重启服务。"""
    return _lifecycle(box, ver, "restart", log_cb)


def update_service(box, ver, log_cb=None):
    """把当前 JDK 路径 / 配置重新固化到服务并重启。

    官方手册：服务安装后 Java options 与 Java 安装路径存放在服务配置中，
    修改 JDK 或环境变量后必须 ``windows-service update``（4.x 为
    ``update-service``）并重启，否则服务仍使用旧 JVM。
    """
    blocked = _require_java(box, ver)
    if blocked:
        return blocked
    try:
        env = _neo4j_env(box, ver)
        args = PROVIDERS["neo4j"].service_args(ver, "update")
        ok, output = _run(_cmd(box, ver, *args), cwd=_run_root(box, ver),
                          env=env, timeout=_TIMEOUT_NORMAL, log_cb=log_cb)
    except (RuntimeError, OSError) as exc:
        return _result(False, str(exc))
    if not ok:
        return _result(False, "同步服务配置失败：%s" % output)
    restarted = restart_service(box, ver, log_cb)
    if not restarted.get("ok"):
        return _result(False, "服务配置已更新，但重启失败：%s" % restarted.get("message", ""))
    return _result(True, "已把当前 JDK 与新配置同步到服务并重启。")


def running_processes(box, ver):
    """列出属于该版本安装目录的 java.exe 进程（供卸载残留扫描）。

    运行中的 java 命令行携带的是 ASCII 桥接路径（服务经桥接路径安装），
    因此真实根目录与桥接根目录都要参与匹配。
    """
    roots = {str(_version_root(box, ver)), str(_run_root(box, ver))}
    roots = {r.replace("'", "''").lower() for r in roots if r}
    script = (
        "Get-CimInstance Win32_Process -Filter \"Name='java.exe'\" | "
        "ForEach-Object { \"{0}|||{1}\" -f $_.ProcessId, $_.CommandLine }"
    )
    ok, output = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                      timeout=_TIMEOUT_SHORT)
    if not ok:
        return []
    result = []
    for line in (output or "").splitlines():
        low = line.lower()
        if not any(root in low for root in roots):
            continue
        pid = line.split("|||", 1)[0].strip()
        if pid.isdigit():
            result.append((int(pid), line))
    return result


def kill_version_processes(box, ver, log_cb=None):
    """强制结束属于该版本且仍在运行的 java.exe（卸载前释放数据目录锁）。"""
    killed = 0
    for pid, _ in running_processes(box, ver):
        ok, _ = _run(["taskkill", "/F", "/PID", str(pid)], timeout=_TIMEOUT_SHORT)
        if ok:
            killed += 1
    if log_cb and killed:
        try:
            log_cb("已结束 %d 个残留 Neo4j 进程。" % killed)
        except Exception:  # noqa: BLE001
            pass
    return killed


def switch_active(box, old_ver, new_ver, log_cb=None):
    """切换当前 Neo4j 版本：停旧卸旧 → 装新启新（服务名固定，避免冲突）。"""
    try:
        if log_cb:
            log_cb("切换 Neo4j 版本：正在停止并卸载旧服务...")
        if old_ver and service_installed(box, old_ver):
            stop_service(box, old_ver, log_cb)
            uninstall_service(box, old_ver, log_cb)
        res = install_service(box, new_ver, log_cb)
        if not res.get("ok"):
            return res
        return start_service(box, new_ver, log_cb)
    except Exception as exc:  # noqa: BLE001
        return _result(False, "切换 Neo4j 服务失败：%s" % exc)
