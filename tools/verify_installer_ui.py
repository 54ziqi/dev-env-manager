# -*- coding: utf-8 -*-
"""真实运行 DevBox NSIS 安装向导，逐页截图 + 采集控件文本，做界面回归验证。

用于验证：欢迎页 / 目录页 / 安装进度页 / 完成页 的文案、换行、品牌位图、
按钮状态，以及安装完成后注册表、快捷方式、随包文档是否写入正确。

默认执行**真实安装**（安装到 ``InstallDirRegKey`` 指向的目录，
即本机已有的正式安装位置），因此会升级当前安装；
只做界面检查、不写入时可加 ``--no-install``（停在目录页并取消退出）。

用法（需管理员权限 + pywin32 + Pillow）：

    D:\\python3.13.15\\python.exe tools/verify_installer_ui.py
    D:\\python3.13.15\\python.exe tools/verify_installer_ui.py --no-install

产物：``测试截图/安装向导_<版本>_<序号>_<页名>.png``

实现注意：
* NSIS 页面切换会重建 dialog，不能缓存主窗口句柄，每步都重新枚举；
* 截图前把窗口设为 TOPMOST 并移到屏幕固定位置，避免被其它窗口遮挡；
* 完成页复选框显式取消勾选，避免自动启动程序或弹出记事本。
"""
from __future__ import annotations

import argparse
import ctypes
import os
import subprocess
import sys
import time
import winreg
from pathlib import Path

# 必须在任何窗口操作前声明 DPI 感知：否则 GetWindowRect 返回逻辑像素，
# 而 ImageGrab 抓的是物理像素，高 DPI 屏幕下截图会被裁掉右半边。
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PER_MONITOR_DPI_AWARE
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

import win32con
import win32gui
from PIL import ImageGrab

ROOT = Path(__file__).resolve().parent.parent
SETUP = ROOT / "dist" / "DevBox-Setup.exe"
SHOTS = ROOT / "测试截图"

HKLM = winreg.HKEY_LOCAL_MACHINE
WOW64 = winreg.KEY_WOW64_64KEY
REG_DEVBOX = r"Software\DevBox"
REG_UNINST = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\DevBox"
DESKTOP_LNK = Path(os.environ["USERPROFILE"]) / "Desktop" / "开发环境管理器.lnk"
SM_DIR = (
    Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu"
    / "Programs" / "开发环境管理器"
)

BM_GETCHECK = 0x00F0
BM_SETCHECK = 0x00F1
IDYES = 6


# ---------------------------------------------------------------- 注册表读取
def _reg_values(path: str):
    try:
        key = winreg.OpenKey(HKLM, path, 0, winreg.KEY_READ | WOW64)
    except FileNotFoundError:
        return {}
    out = {}
    with key:
        i = 0
        while True:
            try:
                name, value, _ = winreg.EnumValue(key, i)
                out[name] = value
                i += 1
            except OSError:
                break
    return out


def _install_dir() -> str:
    return str(_reg_values(REG_DEVBOX).get("InstallDir", r"C:\Program Files\DevBox"))


# ---------------------------------------------------------------- 窗口辅助
def _top_windows():
    out = []

    def cb(hwnd, _):
        if win32gui.IsWindowVisible(hwnd):
            title = win32gui.GetWindowText(hwnd)
            if title and "安装向导" in title:
                out.append(hwnd)
        return True

    win32gui.EnumWindows(cb, None)
    return out


def _child_texts(hwnd):
    items = []

    def cb(child, _):
        try:
            text = win32gui.GetWindowText(child)
            if text:
                items.append((win32gui.GetClassName(child), text))
        except Exception:
            pass
        return True

    win32gui.EnumChildWindows(hwnd, cb, None)
    return items


def _all_text(hwnd) -> str:
    return " ".join(t for _, t in _child_texts(hwnd))


def find_main():
    """返回安装向导主窗口（排除 .onInit 的 MessageBox）。"""
    for hwnd in _top_windows():
        texts = _all_text(hwnd)
        if "是否仍要继续安装" in texts:
            continue
        if "取消(&C)" in texts or "下一步" in texts or "完成(&F)" in texts:
            return hwnd
    return None


def find_message_box():
    for hwnd in _top_windows():
        if "是否仍要继续安装" in _all_text(hwnd):
            return hwnd
    return None


def _wait_for(predicate, timeout=45.0, label="条件"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(0.3)
    raise TimeoutError(f"等待超时：{label}")


def _click(hwnd, control_id=1) -> None:
    # NSIS 页面按钮 ID：1=下一步/安装/完成；异步投递，避免安装循环阻塞调用方
    if not hwnd:
        raise RuntimeError("主窗口不存在，无法点击按钮")
    win32gui.PostMessage(hwnd, win32con.WM_COMMAND, control_id, 0)


def _wait_text(fragment: str, timeout: float, label: str):
    """等待主窗口出现且包含指定文案；每轮重新枚举窗口，避免缓存失效句柄。"""
    def check():
        hwnd = find_main()
        if not hwnd:
            return None
        try:
            return hwnd if fragment in _all_text(hwnd) else None
        except Exception:
            return None
    return _wait_for(check, timeout=timeout, label=label)


def _dump(tag: str) -> None:
    hwnd = find_main()
    if not hwnd:
        print(f"  [{tag}] 主窗口不存在，跳过文本采集")
        return
    print(f"\n--- {tag} 控件文本 ---")
    for cls, text in _child_texts(hwnd):
        print(f"  [{cls}] {text!r}")
    print(f"--- {tag} 结束 ---\n")


def _visible_rect(hwnd):
    """用 DWM 的 EXTENDED_FRAME_BOUNDS 取真实可见边界。

    GetWindowRect 会包含约 8px 的 DWM 阴影/扩展边框，直接截图会把窗口
    后面其它应用的内容一起抓进来（表现为窗口底部出现半截黑字）。
    """
    try:
        class RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        rect = RECT()
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect),
        )
        if hr == 0:
            return rect.left, rect.top, rect.right, rect.bottom
    except Exception:
        pass
    return win32gui.GetWindowRect(hwnd)


def _screenshot(name: str) -> None:
    hwnd = find_main()
    if not hwnd:
        print("  [截图] 跳过：主窗口不存在")
        return
    SHOTS.mkdir(parents=True, exist_ok=True)
    # 置顶 + 移到固定位置，防止被其它应用窗口遮挡
    try:
        win32gui.SetWindowPos(
            hwnd, win32con.HWND_TOPMOST, 80, 80, 0, 0,
            win32con.SWP_NOSIZE | win32con.SWP_SHOWWINDOW,
        )
        win32gui.BringWindowToTop(hwnd)
    except Exception:
        pass
    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        pass
    time.sleep(0.5)
    rect = _visible_rect(hwnd)
    img = ImageGrab.grab(bbox=rect, all_screens=True)
    target = SHOTS / name
    img.save(target)
    print(f"  [截图] {target.name}  {img.width}x{img.height}  rect={rect}")


def _uncheck_finish_options() -> None:
    hwnd = find_main()
    if not hwnd:
        return

    def cb(child, _):
        try:
            cls = win32gui.GetClassName(child)
            text = win32gui.GetWindowText(child)
            if cls == "Button" and ("立即启动" in text or "查看使用说明" in text):
                if win32gui.SendMessage(child, BM_GETCHECK, 0, 0):
                    win32gui.SendMessage(child, BM_SETCHECK, 0, 0)
                    print(f"  [完成页] 已取消勾选：{text}")
        except Exception:
            pass
        return True

    win32gui.EnumChildWindows(hwnd, cb, None)


def _install_done() -> bool:
    hwnd = find_main()
    if not hwnd:
        return False
    try:
        btn = win32gui.GetDlgItem(hwnd, 1)
        if not (btn and win32gui.IsWindowEnabled(btn)):
            return False
    except Exception:
        return False
    texts = _all_text(hwnd)
    return any(s in texts for s in ("安装完成", "下一步", "已中止"))


# ---------------------------------------------------------------- 主流程
def main(no_install: bool) -> int:
    if not SETUP.is_file():
        raise RuntimeError(f"未找到安装包：{SETUP}")
    version = "2.0.0"
    before = _reg_values(REG_UNINST)
    target = _install_dir()
    print(f"[安装前] 目标目录={target}  DisplayVersion={before.get('DisplayVersion', '-')}")

    proc = subprocess.Popen([str(SETUP)], cwd=str(ROOT))
    try:
        # .onInit 可能在主程序运行时弹「是否继续」，有则点「是」
        time.sleep(1.2)
        dlg = find_message_box()
        if dlg:
            print("[运行中检测] 已弹出提示，选择「是」继续")
            win32gui.PostMessage(dlg, win32con.WM_COMMAND, IDYES, 0)

        # 1. 欢迎页
        _wait_text("一键下载", timeout=30, label="欢迎页")
        print(f"[窗口] {win32gui.GetWindowText(find_main())!r}")
        _dump("欢迎页")
        _screenshot(f"安装向导_{version}_1_欢迎页.png")

        # 2. 目录页
        _click(find_main())
        _wait_text("请选择 开发环境管理器 的安装目录", timeout=20, label="目录页")
        _dump("目录页")
        _screenshot(f"安装向导_{version}_2_目录页.png")

        if no_install:
            # 截图已完成；直接结束安装进程，避免触发 MUI_ABORTWARNING 确认框残留
            print("[--no-install] 停在目录页，结束安装进程，不执行安装")
            proc.kill()
            proc.wait(timeout=10)
            return 0

        # 3. 安装进度页
        _click(find_main())
        time.sleep(2.0)
        _dump("安装进度页")
        _screenshot(f"安装向导_{version}_3_安装进度页.png")

        # 4. 等待安装结束。MUI2 在 INSTFILES 安装完成后会直接呈现
        #    FINISH 页控件（含 MUI_FINISHPAGE_TEXT 与两个复选框），
        #    不需要再点一次「下一步」；此时再点按钮就是「完成」，会关闭窗口。
        _wait_for(_install_done, timeout=180, label="安装完成")
        _wait_text("点击「完成」退出", timeout=30, label="完成页")
        _dump("完成页")
        _uncheck_finish_options()
        _screenshot(f"安装向导_{version}_4_完成页.png")

        _click(find_main())
        try:
            proc.wait(timeout=25)
        except subprocess.TimeoutExpired:
            proc.kill()
        print("[完成] 安装向导已退出")

        # 6. 安装结果校验
        after = _reg_values(REG_UNINST)
        exe = Path(target) / "DevBox.exe"
        readme = Path(target) / "README.txt"
        print("\n=== 安装结果校验 ===")
        print(f"  DisplayVersion  : {before.get('DisplayVersion', '-')} -> {after.get('DisplayVersion', '-')}")
        print(f"  InstallLocation : {after.get('InstallLocation', '-')}")
        print(f"  UninstallString : {after.get('UninstallString', '-')}")
        print(f"  DevBox.exe      : exists={exe.is_file()}, size={exe.stat().st_size if exe.is_file() else 0}")
        print(f"  桌面快捷方式    : {DESKTOP_LNK.is_file()}")
        print(f"  开始菜单目录    : {SM_DIR.is_dir()}")
        if readme.is_file():
            lines = readme.read_text(encoding="utf-8-sig").splitlines()
            print(f"  README.txt 版本行: {[x for x in lines if x.startswith('版本')]}")
            print(f"  README.txt 含 Neo4j: {any('Neo4j' in x for x in lines)}")
        ok = (
            after.get("DisplayVersion") == version
            and exe.is_file()
            and DESKTOP_LNK.is_file()
        )
        print(f"  => {'通过' if ok else '未通过'}")
        return 0 if ok else 1
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-install", action="store_true",
                    help="只检查欢迎页/目录页，取消退出，不执行安装")
    args = ap.parse_args()
    try:
        sys.exit(main(no_install=args.no_install))
    except Exception as exc:
        print(f"[失败] {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
