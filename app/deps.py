# -*- coding: utf-8 -*-
"""环境依赖层：建模「工具 A 的某个版本需要工具 B 的某个版本区间」。

DevBox 原有的 ``Provider`` / ``box.json`` / ``write_shims`` 都是「按工具独立扁平
处理」：shim 会把当前 JDK 无条件注入到**所有**转发脚本的 ``JAVA_HOME``，但它既
不声明「谁依赖 Java」，也不校验版本，更不覆盖绕过 shim 直接调用原生脚本的场景。

Neo4j 是第一个必须显式建模依赖的工具：它是 Java 应用，Windows zip 发行包
**不自带 JVM**，服务器进程（含 Windows 服务）启动前必须有兼容的 JDK/JRE。
本模块因此提供三块能力：

1. :func:`java_requirement` —— Neo4j 版本 → 允许的 Java 主版本集合。数据来自
   Neo4j Operations Manual「Installation → System requirements」Table 7：
   3.x→Java 8、4.x→Java 11、5.x→Java 17（5.14 / 5.26 LTS 另支持 21）、
   2025.01→21、2025.10 起→21/25，当前 Windows 软件要求表同样为 21/25。
2. :func:`check_java` —— 结合 ``box.json`` 的当前 JDK 做依赖校验，返回
   ``{"ok", "level", "message", ...}``，供 UI 告警与服务层阻断使用。
3. :func:`build_java_env` —— 为直接调用 ``bin\\neo4j.bat`` /
   ``bin\\neo4j-admin.bat`` 的子进程显式注入 ``JAVA_HOME`` 与 ``PATH``。
   这一步**不能省**：shim 的 JAVA_HOME 注入只在命令经由 ``shim\\*.bat`` 转发时
   生效，服务管理直接调用原生 bat 时不会经过 shim。

设计约定：仅依赖标准库，不 import Qt，不写注册表，所有函数只读配置与文件系统；
异常统一转成结果字典，绝不让上层崩溃。
"""

import os
import re
from pathlib import Path

#: 官方依据（Operations Manual / current / installation / requirements）
NEO4J_REQUIREMENTS_DOC = (
    "https://neo4j.com/docs/operations-manual/current/installation/requirements/"
)
#: Windows 安装手册（服务命令、初始密码、端口）
NEO4J_WINDOWS_DOC = (
    "https://neo4j.com/docs/operations-manual/current/installation/windows/"
)


def ver_parts(ver):
    """把 ``2025.10.2`` / ``5.26.33`` / ``4.4.48-enterprise`` 解析为 ``(主,次,补丁)``。

    允许版本串带 ``-community`` / ``-enterprise`` 等后缀；非数字段按 0 处理。
    """
    head = str(ver or "").strip().split("-")[0]
    nums = []
    for piece in head.split("."):
        match = re.match(r"\d+", piece.strip())
        nums.append(int(match.group()) if match else 0)
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums[:3])


def java_major(ver):
    """提取 Java 主版本：``1.8.0``→8、``17.0.2``→17、``jdk-21.0.1+35``→21。"""
    text = str(ver or "").strip()
    if not text:
        return None
    if text.startswith("1."):
        parts = text.split(".")
        if len(parts) > 1 and parts[1].isdigit():
            return int(parts[1])
    match = re.search(r"\d+", text)
    return int(match.group()) if match else None


def java_requirement(tool, ver):
    """返回该工具版本对 Java 的要求字典；不依赖 Java 的工具返回 ``None``。

    返回结构：``{"min", "max", "allowed", "label", "note", "source"}``。
    ``allowed`` 是官方支持的 Java 主版本元组（不是连续区间，例如 2025.10 只
    支持 21 和 25，并不支持 22/23/24）。
    """
    if tool != "neo4j":
        return None

    major, minor, _ = ver_parts(ver)
    if major == 3:
        allowed, note = (8,), "Neo4j 3.x 对应 Java SE 8 Platform Specification。"
    elif major == 4:
        allowed, note = (11,), "Neo4j 4.x 对应 Java SE 11 Platform Specification。"
    elif major == 5:
        if minor >= 14:
            allowed = (17, 21)
            note = "Neo4j 5.14 / 5.26 LTS 支持 Java SE 17 与 Java SE 21。"
        else:
            allowed = (17,)
            note = "Neo4j 5.x 对应 Java SE 17 Platform Specification。"
    elif major >= 2025:
        if major > 2025 or minor >= 10:
            allowed = (21, 25)
            note = "Neo4j 2025.10 起支持 Java SE 21 与 Java SE 25（Java 25 自 2025.10 起受支持）。"
        else:
            allowed = (21,)
            note = "Neo4j 2025.01 对应 Java SE 21 Platform Specification。"
    else:
        # 无法识别的版本（例如手输的未来版本号）：按当前手册保守给出要求
        allowed = (21, 25)
        note = "未能识别的 Neo4j 版本，按当前官方手册要求 Java 21 或 25。"

    return {
        "min": min(allowed),
        "max": max(allowed),
        "allowed": allowed,
        "label": "Java " + " / ".join(str(n) for n in allowed),
        "note": note,
        "source": NEO4J_REQUIREMENTS_DOC,
    }


def requirement_text(tool, ver):
    """返回用于界面展示的简短依赖说明；无依赖返回空串。"""
    req = java_requirement(tool, ver)
    if not req:
        return ""
    return "%s %s 需要 %s" % ("Neo4j", ver, req["label"])


def java_home(box):
    """返回当前激活 JDK 的 ``(根目录, 版本)``；未设置或无安装记录返回 ``(None, None)``。"""
    try:
        ver = box.current("java")
        rec = box.find_installed("java", ver) if ver else None
    except Exception:  # noqa: BLE001 - 配置损坏时按「无 JDK」处理
        return None, None
    if not ver or not rec or not rec.get("path"):
        return None, None
    return str(rec["path"]), str(ver)


def check_java(box, ver, tool="neo4j"):
    """校验当前 JDK 是否满足 ``tool`` 指定版本的运行要求。

    返回 ``{"ok", "level", "message", "java_home", "java_ver", "java_major",
    "requirement"}``。``level`` 为 ``ok`` / ``warn`` / ``error``：

    - 未选择 JDK、JDK 目录不完整、主版本不被官方支持 → ``error``（服务层应阻断启动）；
    - 版本号无法解析 → ``warn``（不阻断，但提示人工确认）；
    - 满足要求 → ``ok``。
    """
    req = java_requirement(tool, ver)
    if not req:
        return {"ok": True, "level": "ok", "message": "", "java_home": None,
                "java_ver": None, "java_major": None, "requirement": None}

    home, java_ver = java_home(box)
    base = {
        "java_home": home,
        "java_ver": java_ver,
        "java_major": None,
        "requirement": req,
    }

    if not home:
        base.update({
            "ok": False,
            "level": "error",
            "message": (
                "Neo4j %s 需要 %s，但当前未选择 JDK。\n"
                "请先在左侧 Java 中安装并「设为当前」一个兼容版本；"
                "Neo4j 的 Windows 发行包不含 JVM。" % (ver, req["label"])
            ),
        })
        return base

    major = java_major(java_ver)
    base["java_major"] = major
    if major is None:
        base.update({
            "ok": False,
            "level": "warn",
            "message": "无法解析当前 JDK 版本 %s，请确认它满足 %s。" % (java_ver, req["label"]),
        })
        return base
    if major not in req["allowed"]:
        base.update({
            "ok": False,
            "level": "error",
            "message": (
                "当前 JDK 主版本为 %s，而 Neo4j %s 官方要求 %s。\n"
                "请切换到兼容的 Java 版本后再启动服务；%s\n"
                "（官方手册：%s）"
                % (major, ver, req["label"], req["note"], req["source"])
            ),
        })
        return base

    try:
        exe = Path(home) / "bin" / "java.exe"
        has_java = exe.is_file()
    except OSError:
        has_java = False
    if not has_java:
        base.update({
            "ok": False,
            "level": "error",
            "message": "当前 JDK 目录缺少 bin\\java.exe：%s，请重新安装该版本。" % home,
        })
        return base

    base.update({
        "ok": True,
        "level": "ok",
        "message": "JDK %s（Java %s）满足 Neo4j %s 的要求。" % (java_ver, major, ver),
    })
    return base


def build_java_env(box, extra=None):
    """构造供 Neo4j 原生 bat 使用的子进程环境变量副本。

    - ``JAVA_HOME`` 指向当前激活的 JDK 根目录；
    - ``<JDK>\\bin`` 前置到 ``PATH``（Neo4j 的 bat 依赖 ``java.exe`` 可被调用）；
    - ``extra`` 中的项最后写入（用于 ``NEO4J_HOME`` / ``NEO4J_CONF`` / 许可证等）。

    返回 dict；任何异常都不抛出（最坏返回 ``os.environ`` 的副本）。
    """
    try:
        env = dict(os.environ)
    except Exception:  # noqa: BLE001
        env = {}
    home, _ = java_home(box)
    if home:
        env["JAVA_HOME"] = str(home)
        bin_dir = str(Path(home) / "bin")
        env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
    for key, value in (extra or {}).items():
        if value is not None:
            env[str(key)] = str(value)
    return env


#: 官方手册给出的 Windows 支持发行版提示（DevBox 默认使用 Eclipse Temurin）
JDK_VENDOR_HINT = (
    "官方 Windows 支持表列出 OracleJDK / ZuluJDK 21/25；DevBox 使用 Eclipse Temurin，"
    "同属 OpenJDK 兼容实现。若启动报 JVM 不兼容，请换用官方列出的发行版。"
)
