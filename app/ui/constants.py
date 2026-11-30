"""新 UI（PySide6）的纯常量与无依赖工具函数。

本模块不 import PySide6，只放「界面层用到的展示常量与纯函数」，
便于脱离图形环境做单元测试。所有函数从原 Tk 实现（app/gui.py）原样迁移，
行为保持一致——只服务展示，不参与任何业务逻辑。
"""

import re
from pathlib import Path

# 工具英文名 -> 中文显示名。
TOOL_NAMES = {
    "java": "Java",
    "node": "Node.js",
    "python": "Python",
    "php": "PHP",
    "maven": "Maven",
    "mysql": "MySQL",
    "redis": "Redis",
    "neo4j": "Neo4j",
}

# 首次运行提示通过 box 上的临时属性传递，GUI 启动后由主线程延迟弹出。
# 属性名保持与旧 Tk 实现一致，devbox.py 侧无需区分两套 UI。
NOTICE_ATTR = "_devbox_startup_notice"

# 「来源」列原始值 -> 中文显示名（仅改变展示，不改 box.json 存储值）
SOURCE_NAMES = {
    "download": "下载",
    "import": "导入",
    "scan": "扫描",
    "system": "系统",
}

# 应用元信息（用于「关于」对话框与许可/版权展示）
APP_NAME = "开发环境管理器 (DevBox)"
APP_VERSION = "2.0.1"
APP_AUTHOR = "子柒"
APP_LICENSE = "MIT License"
APP_COPYRIGHT = "© 2026 子柒"
APP_WINDOW_TITLE = "环境管理 - 多版本开发环境管理器"


def fmt_mb(num_bytes):
    """把字节数格式化为 MB 文本，非法值返回 "-"。"""
    try:
        n = float(num_bytes)
    except (TypeError, ValueError):
        return "-"
    if n <= 0:
        return "0 MB"
    return "%.1f MB" % (n / (1024.0 * 1024.0))


def java_major(ver):
    """从 Java 版本号中提取主版本：``1.8.0`` -> 8，``17.0.2`` -> 17；解析失败返回 None。"""
    if not ver:
        return None
    v = str(ver)
    if v.startswith("1."):
        parts = v.split(".")
        if len(parts) > 1 and parts[1].isdigit():
            return int(parts[1])
        return None
    head = v.split(".")[0]
    return int(head) if head.isdigit() else None


# 版本号状片段：XXXX.Y.Z（年式）/ X.Y / X.Y.Z（最多 3 段，每段 1-3 位）。
# 前后用“非数字 / 非点”锚定，避免把文件名里其它数字串误判为版本；
# 允许版本前的 v/r 等字母前缀（如 node-v18.20.4），匹配后剥离前缀。
_VERSION_RE = re.compile(r"(?<![\d.])(?:[vr])?(\d{4}|\d{1,3})(?:\.\d{1,3}){1,3}(?![\d.])")


def guess_version_from_name(path):
    """从压缩包文件名推断默认版本号。

    - 优先提取文件名主体中首个“版本号状”片段（如 ``5.26.33`` /
      ``2025.10.1`` / ``18.20.4``），避免把 ``neo4j-community-5.26.33-windows``
      这类带前缀/后缀的文件名主体原样当成版本号（否则 Neo4j 的 JDK 依赖校验、
      服务命令分代会全部失效）；
    - 若主体含 ``-enterprise`` / ``-community`` 发行标记，追加到版本号后，
      与下载列表的版次命名保持一致（``ver_parts`` 会按首个 ``-`` 剥离后缀，
      不影响版本解析）；
    - 提取失败则回退为文件名主体，保证永不返回空串。
    """
    stem = Path(path).stem or "1.0"
    text = stem.lower()
    m = _VERSION_RE.search(text)
    ver = m.group(0) if m else stem
    # 剥离版本前的 v/r 等字母前缀（如 node-v18.20.4 -> 18.20.4）
    if ver[:1].lower() in ("v", "r"):
        ver = ver[1:]
    for tag in ("enterprise", "community"):
        if re.search(r"(?:^|[-_])" + tag + r"(?:[-_]|$)", text):
            if not ver.lower().endswith("-" + tag):
                ver = ver + "-" + tag
            break
    return ver


def installed_has_marker(target_dir, marker):
    """判断解压后的目录是否含指定关键文件（相对路径后缀，忽略大小写）。

    先查直接拼接路径；未命中则按末级文件名递归搜索，匹配以 marker 结尾的路径
    （兼容压缩包带顶层目录、post_install 展平与否等不同结构）。
    """
    marker_norm = str(marker).replace("\\", "/").lower().lstrip("/")
    direct = Path(target_dir) / marker
    if direct.is_file():
        return True
    base = marker_norm.rsplit("/", 1)[-1]
    try:
        for cand in Path(target_dir).rglob(base):
            if cand.is_file() and str(cand).replace("\\", "/").lower().endswith(marker_norm):
                return True
    except OSError:
        return False
    return False


def source_label(source):
    """把「来源」原始值映射为中文显示名；未知值原样显示。"""
    text = str(source or "")
    return SOURCE_NAMES.get(text, text or "-")
