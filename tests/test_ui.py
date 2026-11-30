# -*- coding: utf-8 -*-
"""PySide6 新 UI 的单元测试与交互测试（offscreen，无需显示器/不联网）。

覆盖：
- 纯函数与主题令牌（constants / theme）；
- 主窗口冒烟：五页签、七工具导航、状态栏文案、最小窗口与响应式；
- 功能入口：每页按钮齐全且按「工具 + busy」状态正确启用；
- 交互流程：切换工具、设为当前、快速切换、下载、扫描、卸载、设置、
  主题切换、MySQL/Redis 服务动作（业务函数全部 monkeypatch，不触真实服务）；
- 对话框：表单收集/取消、临时密码窗口、数字与文本输入解析；
- 线程桥：子线程回调必须回到主线程执行。

运行：python -m unittest tests.test_ui -v
"""

import gc
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

# 必须在导入任何 Qt 模块之前设置，保证无显示器环境可运行
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Box  # noqa: E402
from app.providers import TOOL_ORDER  # noqa: E402

APP = None


def qapp():
    """返回（按需创建）本测试进程唯一的 QApplication。"""
    global APP
    from PySide6.QtWidgets import QApplication

    if APP is None:
        APP = QApplication.instance()
    if APP is None:
        APP = QApplication(["devbox-ui-tests"])
    return APP


def pump(ms=40):
    """处理事件若干毫秒（等价旧 Tk 的 ``root.update``）。"""
    app = qapp()
    end = time.time() + ms / 1000.0
    while time.time() < end:
        app.processEvents()
        time.sleep(0.005)


def wait_until(condition, timeout=3.0):
    """循环处理事件直至条件成立；超时返回条件最终值。"""
    end = time.time() + timeout
    while time.time() < end:
        qapp().processEvents()
        if condition():
            return True
        time.sleep(0.01)
    return bool(condition())


def setUpModule():
    """整个测试模块必须先有 QApplication，否则创建任何控件都会让 Qt 直接终止。"""
    qapp()


class _Recorder:
    """把弹窗调用记录成 ``(kind, title, text, kwargs)``，替代真实模态弹窗。"""

    def __init__(self):
        self.calls = []

    def clear(self):
        self.calls = []

    def titles(self):
        return [c[1] for c in self.calls]

    def texts(self):
        return [c[2] for c in self.calls]


class BaseUiTest(unittest.TestCase):
    """每个用例独立的临时 Box + 主窗口 + 弹窗/副作用替身。"""

    #: 需要在用例中止时还原的 ``(obj, name, original)`` 列表
    def setUp(self):
        from app import mysqlsvc, redissvc
        from app.ui.dialogs import notify
        from app.ui.pages import download_page as dl_mod
        from app.ui.pages import installed_page as ins_mod

        self.tmp = Path(tempfile.mkdtemp(prefix="devbox_ui_"))
        self.box = Box(self.tmp / "box.json")
        self.box.add_installed("java", "17.0.1", self.tmp / "jdk17", "download")
        self.box.add_installed("java", "1.8.0", self.tmp / "jdk8", "download")
        self.box.add_installed("mysql", "8.0.37", self.tmp / "mysql8", "import")

        self.recorder = _Recorder()
        self._restore = []
        self._patch(notify, "info",
                    lambda parent, title, text, **kw:
                    self.recorder.calls.append(("info", title, text, kw)))
        self._patch(notify, "error",
                    lambda parent, title, text, **kw:
                    self.recorder.calls.append(("error", title, text, kw)))
        self._patch(notify, "warn",
                    lambda parent, title, text, **kw:
                    self.recorder.calls.append(("warn", title, text, kw)))

        def fake_confirm(parent, title, text, danger=False):
            self.recorder.calls.append(("confirm", title, text, {"danger": danger}))
            return self.confirm_result

        self.confirm_result = True
        self._patch(notify, "confirm", fake_confirm)

        # 业务副作用替身：不写真实 shim/环境变量，不碰真实服务
        self._patch(ins_mod, "write_shims", lambda box: None)
        self._patch(ins_mod, "sync_homes", lambda box: None)
        self._patch(dl_mod, "write_shims", lambda box: None)
        self._patch(dl_mod, "sync_homes", lambda box: None)
        self._patch(mysqlsvc, "service_status", lambda box, ver: "STOPPED")
        self._patch(redissvc, "service_status", lambda box, ver: "STOPPED")

        from app.ui.main_window import MainWindow

        self.window = MainWindow(self.box)
        self.window.show()  # offscreen 下可见性断言才有效
        self.window.resize(1060, 680)
        pump(20)
        self.recorder.clear()

    def tearDown(self):
        try:
            self.window.close()
            self.window.deleteLater()
            pump(20)
        finally:
            for obj, name, original in reversed(self._restore):
                setattr(obj, name, original)
            shutil.rmtree(self.tmp, ignore_errors=True)

    def _patch(self, obj, name, value):
        """记录并替换属性，teardown 时自动还原。"""
        self._restore.append((obj, name, getattr(obj, name)))
        setattr(obj, name, value)

    # ---- 常用断言/操作 ----

    def select_tool(self, tool):
        """通过左侧导航切换工具（等价用户点击）；重复选择同一工具也强制刷新。"""
        row = TOOL_ORDER.index(tool)
        if self.window.nav_list.currentRow() == row:
            # QListWidget 对重复 set 同一行不发信号，测试里需手动触发刷新
            self.window._select_tool(row)
        else:
            self.window.nav_list.setCurrentRow(row)
        pump(20)

    def click(self, button):
        button.click()
        pump(30)


class TestPureFunctions(unittest.TestCase):
    """constants 中的纯函数（与旧 gui.py 行为逐条对齐）。"""

    def test_fmt_mb(self):
        from app.ui.constants import fmt_mb

        self.assertEqual(fmt_mb(1024 * 1024), "1.0 MB")
        self.assertEqual(fmt_mb(0), "0 MB")
        self.assertEqual(fmt_mb(-1), "0 MB")
        self.assertEqual(fmt_mb(None), "-")
        self.assertEqual(fmt_mb("abc"), "-")

    def test_java_major(self):
        from app.ui.constants import java_major

        self.assertEqual(java_major("1.8.0"), 8)
        self.assertEqual(java_major("17.0.2"), 17)
        self.assertIsNone(java_major(""))
        self.assertIsNone(java_major("abc"))

    def test_guess_version_from_name(self):
        from app.ui.constants import guess_version_from_name

        # 现在从文件名提取干净的版本号（不再把整个文件名主体当版本）
        self.assertEqual(guess_version_from_name(r"D:\a\jdk-17.0.11.zip"), "17.0.11")
        self.assertEqual(
            guess_version_from_name("neo4j-community-5.26.33-windows.zip"),
            "5.26.33-community",
        )
        self.assertEqual(
            guess_version_from_name("node-v18.20.4-win-x64.zip"), "18.20.4"
        )

    def test_installed_has_marker(self):
        from app.ui.constants import installed_has_marker

        root = Path(tempfile.mkdtemp(prefix="devbox_marker_"))
        try:
            (root / "bin").mkdir()
            (root / "bin" / "java.exe").write_bytes(b"x")
            self.assertTrue(installed_has_marker(root, "bin/java.exe"))
            self.assertFalse(installed_has_marker(root, "bin/node.exe"))
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_source_label(self):
        from app.ui.constants import source_label

        self.assertEqual(source_label("download"), "下载")
        self.assertEqual(source_label("system"), "系统")
        self.assertEqual(source_label(""), "-")
        self.assertEqual(source_label("other"), "other")


class TestTheme(unittest.TestCase):
    def test_resolve_theme_fallback(self):
        from app.ui.theme import DEFAULT_THEME, resolve_theme

        self.assertEqual(resolve_theme("dark"), "dark")
        self.assertEqual(resolve_theme("DARK"), "dark")
        self.assertEqual(resolve_theme("nope"), DEFAULT_THEME)
        self.assertEqual(resolve_theme(None), DEFAULT_THEME)

    def test_build_qss_contains_tokens_and_variants(self):
        from app.ui.theme import THEMES, build_qss

        qss = build_qss(THEMES["light"])
        self.assertIn(THEMES["light"]["primary"], qss)
        self.assertIn('QPushButton[class="primary"]', qss)
        self.assertIn('QPushButton[class="danger"]', qss)
        self.assertIn("QListWidget#toolNav", qss)
        self.assertIn("QProgressBar", qss)

    def test_build_qss_tolerates_missing_token(self):
        from app.ui.theme import build_qss

        self.assertIn("QPushButton", build_qss({"primary": "#123456"}))


class TestWindowSmoke(BaseUiTest):
    def test_tabs_and_tools(self):
        from app.ui.main_window import TAB_TITLES
        from app.ui.constants import TOOL_NAMES

        self.assertEqual(self.window.tabs.count(), len(TAB_TITLES))
        titles = [self.window.tabs.tabText(i) for i in range(self.window.tabs.count())]
        self.assertEqual(titles, TAB_TITLES)
        nav = self.window.nav_list
        self.assertEqual(nav.count(), len(TOOL_ORDER))
        labels = [nav.item(i).text() for i in range(nav.count())]
        self.assertEqual(labels, [TOOL_NAMES[t] for t in TOOL_ORDER])

    def test_initial_state(self):
        self.assertEqual(self.window.tool, TOOL_ORDER[0])
        self.assertFalse(self.window._downloading)
        self.assertIn("工具：%s" % "Java", self.window.statusBar().currentMessage())
        self.assertIn("当前版本：未设置", self.window.statusBar().currentMessage())

    def test_nav_switch_updates_tool_and_status(self):
        self.box.add_installed("node", "20.20.2", self.tmp / "node20", "download")
        self.box.set_current("node", "20.20.2")
        self.select_tool("node")
        self.assertEqual(self.window.tool, "node")
        self.assertIn("Node.js", self.window.statusBar().currentMessage())
        self.assertIn("20.20.2", self.window.statusBar().currentMessage())

    def test_out_of_range_select_is_ignored(self):
        self.window._select_tool(99)
        self.assertEqual(self.window.tool, TOOL_ORDER[0])
        self.window._select_tool(-1)
        self.assertEqual(self.window.tool, TOOL_ORDER[0])

    def test_about_button_exists(self):
        self.assertTrue(self.window.about_button.isEnabled())
        self.assertEqual(self.window.about_button.text(), "关于")

    def test_about_content(self):
        from app.ui.constants import APP_NAME, APP_VERSION

        self.click(self.window.about_button)
        self.assertEqual(self.recorder.titles(), ["关于"])
        self.assertIn(APP_NAME, self.recorder.texts()[0])
        self.assertIn(APP_VERSION, self.recorder.texts()[0])


class TestResponsiveLayout(BaseUiTest):
    def test_minimum_size_enforced(self):
        self.window.resize(320, 240)
        pump(20)
        self.assertGreaterEqual(self.window.width(), 600)
        self.assertGreaterEqual(self.window.height(), 400)

    def test_small_window_keeps_pages_visible(self):
        self.window.resize(640, 480)
        pump(30)
        self.assertTrue(self.window.nav_list.isVisible())
        self.assertTrue(self.window.tabs.isVisible())
        self.assertGreater(self.window.tabs.width(), 0)
        # 导航宽度固定，右侧面板随窗口伸缩
        self.assertEqual(self.window.nav_list.width(), 170)
        self.assertGreater(self.window.tabs.width(), 640 - 170 - 40)

    def test_large_window_stretches_content(self):
        self.window.resize(1600, 900)
        pump(30)
        self.assertGreater(self.window.tabs.width(), 1200)

    def test_pages_stay_layout_valid_after_resizes(self):
        pages = (
            self.window.installed_page,
            self.window.download_page,
            self.window.settings_page,
            self.window.mysql_page,
            self.window.redis_page,
        )
        for size in ((800, 600), (640, 480), (1366, 768)):
            self.window.resize(*size)
            pump(15)
            for page in pages:
                # 非当前页签的页面本就隐藏，逐页切换后再断言可见与高度
                self.window.tabs.setCurrentWidget(page)
                pump(10)
                self.assertTrue(page.isVisible())
                self.assertGreater(page.height(), 0)


class TestFunctionEntries(BaseUiTest):
    """所有功能入口可正常访问：按钮齐全、状态位正确。"""

    INSTALLED = ["设为当前", "导入本地 zip", "卸载版本", "扫描系统环境"]
    DOWNLOAD = ["下载", "刷新版本列表"]
    SETTINGS = ["保存"]
    MYSQL = [
        "初始化实例", "安装服务", "启动", "停止", "卸载服务",
        "刷新状态", "查看临时密码",
        "修改root密码", "重置root密码", "创建用户",
    ]
    REDIS = [
        "安装服务", "启动", "停止", "卸载服务", "刷新状态",
        "设置内存上限", "设置访问密码",
    ]

    def test_installed_entries(self):
        page = self.window.installed_page
        for text in self.INSTALLED:
            self.assertIn(text, page.buttons)
            self.assertTrue(page.buttons[text].isVisible())
            self.assertTrue(page.buttons[text].isEnabled())

    def test_download_entries(self):
        page = self.window.download_page
        self.window.tabs.setCurrentWidget(page)  # 先切到该页签，可见性断言才有意义
        pump(10)
        for text in self.DOWNLOAD:
            self.assertIn(text, page.buttons)
            self.assertTrue(page.buttons[text].isVisible())
            self.assertTrue(page.buttons[text].isEnabled())

    def test_settings_entries(self):
        page = self.window.settings_page
        for text in self.SETTINGS:
            self.assertIn(text, page.buttons)
            self.assertTrue(page.buttons[text].isEnabled())

    def test_mysql_entries_enabled_only_on_mysql(self):
        page = self.window.mysql_page
        for text in self.MYSQL:
            self.assertIn(text, page.buttons)
        # 选中 Java 时全部禁用
        for text in self.MYSQL:
            self.assertFalse(page.buttons[text].isEnabled(), text)
        # 选中 MySQL 且空闲时全部启用
        self.select_tool("mysql")
        for text in self.MYSQL:
            self.assertTrue(page.buttons[text].isEnabled(), text)

    def test_redis_entries_enabled_only_on_redis(self):
        page = self.window.redis_page
        for text in self.REDIS:
            self.assertIn(text, page.buttons)
        for text in self.REDIS:
            self.assertFalse(page.buttons[text].isEnabled(), text)
        self.select_tool("redis")
        for text in self.REDIS:
            self.assertTrue(page.buttons[text].isEnabled(), text)

    def test_service_pages_hint_when_wrong_tool(self):
        self.assertEqual(
            self.window.mysql_page.log.text(), "请先在左侧选中 MySQL。"
        )
        self.assertEqual(
            self.window.redis_page.log.text(), "请先在左侧选中 Redis。"
        )

    def test_empty_hints_follow_list_state(self):
        # 已安装列表有 2 条记录 -> 提示隐藏；下载列表为空 -> 提示显示
        self.assertFalse(self.window.installed_page.empty_hint.isVisible())
        self.window.tabs.setCurrentWidget(self.window.download_page)
        pump(10)
        self.assertTrue(self.window.download_page.empty_hint.isVisible())


class TestInstalledPageInteractions(BaseUiTest):
    def test_rows_loaded_with_source_labels(self):
        page = self.window.installed_page
        self.assertEqual(page.tree.topLevelItemCount(), 2)
        sources = {page.tree.topLevelItem(i).text(1) for i in range(2)}
        self.assertEqual(sources, {"下载"})

    def test_set_current_without_selection_prompts(self):
        page = self.window.installed_page
        self.click(page.buttons["设为当前"])
        self.assertEqual(self.recorder.titles(), ["提示"])
        self.assertIn("请先在列表中选择一个已安装版本。", self.recorder.texts()[0])

    def test_set_current_updates_box_and_status(self):
        page = self.window.installed_page
        self.assertTrue(page.select_ver("17.0.1"))
        self.recorder.clear()
        self.click(page.buttons["设为当前"])
        self.assertEqual(self.box.current("java"), "17.0.1")
        self.assertIn("当前版本：17.0.1", self.window.statusBar().currentMessage())
        self.assertEqual(self.recorder.calls, [])

    def test_double_click_row_sets_current(self):
        page = self.window.installed_page
        page.select_ver("1.8.0")
        item = page.tree.currentItem()
        page.tree.itemDoubleClicked.emit(item, 0)
        pump(30)
        self.assertEqual(self.box.current("java"), "1.8.0")

    def test_quick_switch_selects_and_applies(self):
        page = self.window.installed_page
        self.box.set_current("java", "1.8.0")
        page.refresh()
        page.quick_combo.setCurrentText("17.0.1")  # 触发 currentIndexChanged
        pump(30)
        self.assertEqual(self.box.current("java"), "17.0.1")

    def test_quick_switch_ignores_current_value(self):
        page = self.window.installed_page
        self.box.set_current("java", "17.0.1")
        page.refresh()
        page.quick_combo.setCurrentText("17.0.1")
        pump(30)
        self.assertEqual(self.box.current("java"), "17.0.1")

    def test_scan_system_registers_without_overwrite(self):
        from app import systemscan

        page = self.window.installed_page
        original = systemscan.scan_system

        def fake_scan(tool):
            return {
                tool: [
                    {"ver": "17.0.1", "path": str(self.tmp / "other-jdk17")},
                    {"ver": "11.0.2", "path": str(self.tmp / "jdk11")},
                ]
            }

        self._patch(systemscan, "scan_system", fake_scan)
        try:
            self.click(page.buttons["扫描系统环境"])
            self.assertTrue(
                wait_until(lambda: "扫描完成" in self.recorder.titles())
            )
        finally:
            systemscan.scan_system = original

        # 已存在的版本不被覆盖，新版本被登记
        record = self.box.find_installed("java", "17.0.1")
        self.assertEqual(record["source"], "download")
        self.assertIsNotNone(self.box.find_installed("java", "11.0.2"))
        self.assertEqual(
            self.box.find_installed("java", "11.0.2")["source"], "system"
        )
        self.assertIn("新注册 1 个", self.recorder.texts()[0])

    def test_uninstall_denied_by_confirm_does_nothing(self):
        from app import uninstall

        page = self.window.installed_page
        page.select_ver("1.8.0")
        self.confirm_result = False
        called = []
        self._patch(uninstall, "uninstall",
                    lambda *a, **k: called.append(1) or {"ok": True})
        self._patch(uninstall, "scan_residuals", lambda *a, **k: ([], False))
        self.recorder.clear()

        self.click(page.buttons["卸载版本"])
        pump(100)
        self.assertEqual(self.recorder.titles(), ["确认卸载"])
        # 危险确认默认焦点在「否」
        self.assertTrue(self.recorder.calls[0][3]["danger"])
        self.assertEqual(called, [])

    def test_uninstall_executed_when_confirmed(self):
        from app import uninstall

        page = self.window.installed_page
        page.select_ver("1.8.0")
        self.confirm_result = True
        self._patch(uninstall, "scan_residuals", lambda *a, **k: ([("版本登记", "x")], False))

        def fake_uninstall(box, tool, ver, cb):
            # 模拟真实 uninstall.uninstall 的契约：成功时移除版本登记
            box.remove_installed(tool, ver)
            return {"ok": True, "message": "已卸载 %s" % ver, "was_current": False}

        self._patch(uninstall, "uninstall", fake_uninstall)
        self.recorder.clear()

        self.click(page.buttons["卸载版本"])
        self.assertTrue(wait_until(lambda: "卸载完成" in self.recorder.titles()))
        self.assertIsNone(self.box.find_installed("java", "1.8.0"))

    def test_import_zip_cancel_closes_without_action(self):
        from app.ui.pages import installed_page as ins_mod

        page = self.window.installed_page
        self._patch(ins_mod.QFileDialog, "getOpenFileName",
                    lambda *a, **k: ("", ""))
        self.recorder.clear()
        self.click(page.buttons["导入本地 zip"])
        pump(30)
        self.assertEqual(self.recorder.calls, [])

    def test_import_zip_rejects_invalid_package(self):
        from app.ui.pages import installed_page as ins_mod

        page = self.window.installed_page
        bad = self.tmp / "not-a-tool.zip"
        bad.write_bytes(b"PK\x03\x04 not really a zip")
        self._patch(ins_mod.QFileDialog, "getOpenFileName",
                    lambda *a, **k: (str(bad), ""))
        self.recorder.clear()
        self.click(page.buttons["导入本地 zip"])
        self.assertEqual(self.recorder.titles(), ["导入失败"])


class TestDownloadPageInteractions(BaseUiTest):
    def test_download_requires_version(self):
        page = self.window.download_page
        page.ver_edit.clear()
        self.recorder.clear()
        self.click(page.buttons["下载"])
        self.assertEqual(self.recorder.titles(), ["提示"])
        self.assertIn("请先选择或输入要下载的版本号", self.recorder.texts()[0])

    def test_version_list_refresh_fills_tree(self):
        from app.providers import PROVIDERS

        page = self.window.download_page
        original = PROVIDERS["java"].list_versions
        PROVIDERS["java"].list_versions = (
            lambda query=None: [{"ver": "17.0.11", "size": 190 * 1024 * 1024}]
        )
        try:
            self.click(page.buttons["刷新版本列表"])
            self.assertTrue(
                wait_until(lambda: page.tree.topLevelItemCount() == 1)
            )
        finally:
            PROVIDERS["java"].list_versions = original

        self.assertEqual(page.tree.topLevelItem(0).text(0), "17.0.11")
        self.assertEqual(page.tree.topLevelItem(0).text(1), "190.0 MB")
        self.assertIn("共获取到 1 个版本", page.status_label.text())
        # 点击版本回填输入框
        page.tree.setCurrentItem(page.tree.topLevelItem(0))
        pump(20)
        self.assertEqual(page.ver_edit.text(), "17.0.11")

    def test_reset_on_tool_switch_keeps_progress_while_downloading(self):
        page = self.window.download_page
        page.status_label.setText("下载中 10%")
        page.ver_edit.setText("9.9.9")
        page.tree.clear()

        self.window._downloading = False
        page.reset_for_tool_switch()
        self.assertEqual(page.ver_edit.text(), "")
        self.assertEqual(page.status_label.text(), "")

        page.status_label.setText("下载中 10%")
        page.ver_edit.setText("9.9.9")
        self.window._downloading = True
        page.reset_for_tool_switch()
        self.assertEqual(page.status_label.text(), "下载中 10%")
        self.window._downloading = False

    def test_progress_indeterminate_when_total_unknown(self):
        page = self.window.download_page
        page._update_progress(1024 * 1024, 0)
        self.assertEqual(page.progress.maximum(), 0)
        self.assertEqual(page.pct_label.text(), "大小未知")
        page._update_progress(50 * 1024 * 1024, 100 * 1024 * 1024)
        self.assertEqual(page.progress.maximum(), 100)
        self.assertEqual(page.progress.value(), 50)
        self.assertEqual(page.pct_label.text(), "50%")
        self.assertIn("下载中 50.0%", page.status_label.text())


class TestSettingsPageInteractions(BaseUiTest):
    def test_save_settings_updates_box(self):
        page = self.window.settings_page
        page.runtime_edit.setText(str(self.tmp / "runtimes2"))
        page.shim_edit.setText(str(self.tmp / "shim2"))
        self.recorder.clear()
        self.click(page.buttons["保存"])
        self.assertEqual(self.box.data["runtime_dir"], str(self.tmp / "runtimes2"))
        self.assertEqual(self.box.data["shim_dir"], str(self.tmp / "shim2"))
        self.assertEqual(self.recorder.titles(), ["已保存"])

    def test_theme_switch_persists_and_syncs_combo(self):
        page = self.window.settings_page
        self.window.apply_theme("dark")
        self.assertEqual(self.box.data["theme"], "dark")
        self.assertEqual(page.theme_combo.currentText(), "深色")
        self.assertIn("#14161a", qapp().styleSheet())

        page.theme_combo.setCurrentText("浅色")  # 触发切换信号
        pump(20)
        self.assertEqual(self.window.theme_name, "light")
        self.assertEqual(self.box.data["theme"], "light")

    def test_mirror_change_persists(self):
        page = self.window.settings_page
        page.mirror_combo.setCurrentText("官方源")
        pump(20)
        self.assertEqual(self.box.data["mirror"], "default")
        page.mirror_combo.setCurrentText("国内镜像（优先，自动回退官方）")
        pump(20)
        self.assertEqual(self.box.data["mirror"], "cn")


class TestMysqlPageInteractions(BaseUiTest):
    def setUp(self):
        super().setUp()
        self.select_tool("mysql")
        self.recorder.clear()

    def test_log_prompts_when_no_version_selected(self):
        self.box.remove_installed("mysql", "8.0.37")
        self.select_tool("mysql")
        self.assertEqual(
            self.window.mysql_page.log.text(),
            "暂无已安装的 MySQL 版本，请先下载或导入。",
        )

    def test_status_query_fills_state(self):
        page = self.window.mysql_page
        self.assertTrue(self.window.select_installed_ver("8.0.37"))
        pump(20)
        page.refresh()
        self.assertTrue(wait_until(lambda: page.value_labels["state"].text() == "STOPPED"))
        # 服务名格式：MySQL80_<ver 用下划线连接>
        self.assertEqual(page.value_labels["name"].text(), "MySQL80_8_0_37")
        self.assertEqual(page.value_labels["password"].text(), "-")

    def test_select_mysql_row_shows_instance_details(self):
        self.window.select_installed_ver("8.0.37")
        pump(30)
        page = self.window.mysql_page
        self.assertNotEqual(page.value_labels["port"].text(), "")
        self.assertIn("mysql8", page.value_labels["datadir"].text())

    def test_get_ver_prompts_when_none_selected(self):
        self.box.remove_installed("mysql", "8.0.37")
        page = self.window.mysql_page
        page.refresh()
        self.assertIsNone(page.get_ver())
        self.assertEqual(self.recorder.titles(), ["提示"])

    def test_combo_auto_associates_running_version(self):
        from app import mysqlsvc

        page = self.window.mysql_page
        self.box.add_installed("mysql", "8.4.0", self.tmp / "mysql84", "download")
        self.box.set_current("mysql", "8.4.0")
        self._patch(mysqlsvc, "service_status",
                    lambda box, ver: "运行中" if ver == "8.0.37" else "已停止")
        self.select_tool("mysql")
        # 当前版本是 8.4.0，但运行中的是 8.0.37 → 下拉框自动关联运行中版本
        self.assertTrue(
            wait_until(lambda: page.ver_combo.currentText() == "8.0.37")
        )
        self.assertEqual(page.value_labels["name"].text(), "MySQL80_8_0_37")

    def test_combo_manual_pick_preserved_across_refresh(self):
        page = self.window.mysql_page
        self.box.add_installed("mysql", "8.4.0", self.tmp / "mysql84", "download")
        self.select_tool("mysql")
        page.ver_combo.setCurrentText("8.4.0")  # 用户手动选择
        pump(20)
        page.refresh()
        self.assertEqual(page.ver_combo.currentText(), "8.4.0")
        self.assertEqual(page.get_ver(), "8.4.0")

    def test_download_done_restarts_mysql_services(self):
        from app import mysqlsvc

        self.box.set_current("mysql", "8.0.37")
        switched = []
        self._patch(mysqlsvc, "switch_active",
                    lambda box, old, new, cb=None:
                    switched.append((old, new)) or {"ok": True, "message": "已切换"})
        self.recorder.clear()
        self.window.download_page._download_done(
            "mysql", "8.0.40", self.tmp / "mysql8040"
        )
        self.assertTrue(wait_until(lambda: switched))
        self.assertEqual(switched, [("8.0.37", "8.0.40")])

    def test_action_runs_in_worker_and_restores_buttons(self):
        from app import mysqlsvc

        page = self.window.mysql_page
        self.window.select_installed_ver("8.0.37")
        pump(20)
        # 用事件卡住工作线程：保证能观察到「执行期间按钮禁用」的中间态
        gate = threading.Event()

        def blocking_initialize(box, ver, cb):
            gate.wait(5)
            return {"ok": True, "message": "实例已初始化"}

        self._patch(mysqlsvc, "initialize", blocking_initialize)
        self.recorder.clear()

        self.click(page.buttons["初始化实例"])
        # 执行期间：按钮禁用 + 日志提示
        self.assertFalse(page.buttons["初始化实例"].isEnabled())
        self.assertEqual(page.log.text(), "操作进行中...")
        gate.set()
        self.assertTrue(
            wait_until(lambda: "实例已初始化" in self.recorder.texts())
        )
        for text in page.buttons:
            self.assertTrue(page.buttons[text].isEnabled(), text)
        self.assertEqual(page.log.text(), "实例已初始化")
        self.assertEqual(self.recorder.titles(), ["MySQL 服务"])

    def test_action_failure_reports_error(self):
        from app import mysqlsvc

        page = self.window.mysql_page
        self.window.select_installed_ver("8.0.37")
        pump(20)
        self._patch(mysqlsvc, "start_service",
                    lambda box, ver, cb: {"ok": False, "message": "服务不存在"})
        self.recorder.clear()

        self.click(page.buttons["启动"])
        self.assertTrue(wait_until(lambda: "服务不存在" in self.recorder.texts()))
        self.assertEqual(self.recorder.calls[0][0], "error")

    def test_change_pwd_rejects_empty_and_mismatch(self):
        from app.ui.dialogs import form_dialog as fd

        page = self.window.mysql_page
        self.window.select_installed_ver("8.0.37")
        pump(20)
        self.recorder.clear()

        # 空新密码
        self._patch(fd.FormDialog, "exec",
                    lambda self: (self._edits["new"].setText(""),
                                  self._edits["confirm"].setText(""),
                                  self._ok()))
        self.click(page.buttons["修改root密码"])
        self.assertEqual(self.recorder.calls[-1][2], "新密码不能为空。")

        # 两次输入不一致
        self._patch(fd.FormDialog, "exec",
                    lambda self: (self._edits["new"].setText("abc12345"),
                                  self._edits["confirm"].setText("xyz12345"),
                                  self._ok()))
        self.click(page.buttons["修改root密码"])
        self.assertEqual(self.recorder.calls[-1][2], "两次输入的新密码不一致。")

    def test_reset_pwd_confirm_is_danger_default_no(self):
        page = self.window.mysql_page
        self.window.select_installed_ver("8.0.37")
        pump(20)
        self.confirm_result = False
        self.recorder.clear()

        self.click(page.buttons["重置root密码"])
        self.assertEqual(self.recorder.titles(), ["重置 root 密码"])
        self.assertTrue(self.recorder.calls[0][3]["danger"])

    def test_show_password_missing_reports_not_found(self):
        from app import mysqlsvc

        page = self.window.mysql_page
        self.window.select_installed_ver("8.0.37")
        pump(20)
        self._patch(mysqlsvc, "read_temp_password", lambda box, ver: "")
        self.recorder.clear()

        self.click(page.buttons["查看临时密码"])
        self.assertEqual(page.value_labels["password"].text(), "未找到")
        self.assertEqual(self.recorder.titles(), ["临时密码"])


class TestRedisPageInteractions(BaseUiTest):
    def setUp(self):
        super().setUp()
        self.select_tool("redis")
        self.recorder.clear()

    def test_log_prompts_when_no_version_selected(self):
        self.assertEqual(
            self.window.redis_page.log.text(),
            "暂无已安装的 Redis 版本，请先下载或导入。",
        )

    def test_refresh_shows_defaults_for_redis_tool(self):
        # 选中 Redis 工具但列表中没有 Redis 版本 -> 走「未选择」分支
        self.assertEqual(
            self.window.redis_page.value_labels["state"].text(), "-"
        )

    def test_set_memory_uses_ask_int_result(self):
        from app import redissvc
        from app.ui.pages import redis_page as redis_mod

        page = self.window.redis_page
        self.box.add_installed("redis", "7.2.4", self.tmp / "redis7", "download")
        self.box.set_current("redis", "7.2.4")
        self.select_tool("redis")
        self.window.select_installed_ver("7.2.4")
        pump(20)
        self._patch(redis_mod, "ask_int", lambda *a, **k: 512)
        self._patch(redissvc, "set_maxmemory",
                    lambda box, ver, mb, cb: {"ok": True,
                                              "message": "内存上限已设为 %d MB" % mb})
        self.recorder.clear()

        self.click(page.buttons["设置内存上限"])
        self.assertTrue(wait_until(lambda: "512" in " ".join(self.recorder.texts())))

    def test_set_password_empty_requires_confirm(self):
        from app.ui.dialogs import form_dialog as fd

        page = self.window.redis_page
        self.box.add_installed("redis", "7.2.4", self.tmp / "redis7", "download")
        self.box.set_current("redis", "7.2.4")
        self.select_tool("redis")
        self.window.select_installed_ver("7.2.4")
        pump(20)
        self.confirm_result = False
        self._patch(fd.FormDialog, "exec",
                    lambda self: (self._edits["pwd"].setText(""),
                                  self._edits["confirm"].setText(""),
                                  self._ok()))
        self.recorder.clear()

        self.click(page.buttons["设置访问密码"])
        self.assertEqual(self.recorder.titles(), ["设置访问密码"])
        self.assertTrue(self.recorder.calls[0][3]["danger"])

    def test_set_password_mismatch_rejected(self):
        from app.ui.dialogs import form_dialog as fd

        page = self.window.redis_page
        self.box.add_installed("redis", "7.2.4", self.tmp / "redis7", "download")
        self.box.set_current("redis", "7.2.4")
        self.select_tool("redis")
        self.window.select_installed_ver("7.2.4")
        pump(20)
        self._patch(fd.FormDialog, "exec",
                    lambda self: (self._edits["pwd"].setText("abc"),
                                  self._edits["confirm"].setText("xyz"),
                                  self._ok()))
        self.recorder.clear()

        self.click(page.buttons["设置访问密码"])
        self.assertEqual(self.recorder.calls[-1][2], "两次输入的密码不一致。")


class TestDialogs(unittest.TestCase):
    def test_form_dialog_collects_values(self):
        from app.ui.dialogs import FormDialog

        dlg = FormDialog(None, "测试", [
            ("user", "用户名：", "text"),
            ("pwd", "密码：", "password"),
        ])
        dlg._edits["user"].setText("root")
        dlg._edits["pwd"].setText("s3cret")
        dlg._ok()
        self.assertEqual(dlg.result, {"user": "root", "pwd": "s3cret"})

    def test_form_dialog_cancel_returns_none(self):
        from app.ui.dialogs import FormDialog

        dlg = FormDialog(None, "测试", [("a", "A：", "text")])
        dlg._cancel()
        self.assertIsNone(dlg.result)

    def test_form_dialog_password_masked_with_show_toggle(self):
        from PySide6.QtWidgets import QCheckBox, QLineEdit

        from app.ui.dialogs import FormDialog

        dlg = FormDialog(None, "测试", [("pwd", "密码：", "password")])
        edit = dlg._edits["pwd"]
        self.assertEqual(edit.echoMode(), QLineEdit.Password)
        toggles = dlg.findChildren(QCheckBox)
        self.assertTrue(toggles)
        toggles[0].setChecked(True)
        self.assertEqual(edit.echoMode(), QLineEdit.Normal)
        toggles[0].setChecked(False)
        self.assertEqual(edit.echoMode(), QLineEdit.Password)

    def test_form_dialog_show_checkbox_right_of_edit(self):
        """回归：「显示」勾选必须位于输入框右侧（旧 QFormLayout 嵌套导致错位）。"""
        from PySide6.QtWidgets import QCheckBox

        from app.ui.dialogs import FormDialog

        dlg = FormDialog(None, "测试", [("pwd", "密码：", "password")])
        dlg.show()
        pump(20)
        edit = dlg._edits["pwd"]
        box = dlg.findChildren(QCheckBox)[0]
        self.assertGreaterEqual(box.x(), edit.x() + edit.width())
        self.assertGreaterEqual(box.y(), edit.y() - 2)
        self.assertLessEqual(box.y(), edit.y() + edit.height())
        dlg.close()
        dlg.deleteLater()
        pump(10)

    def test_temp_password_dialog_keeps_text_after_gc(self):
        """回归：临时密码对话框 GC 后输入框仍显示密码（旧 Tk StringVar 回收风险）。"""
        from app.ui.dialogs import TempPasswordDialog

        dlg = TempPasswordDialog(None, "lKijpjohy3*_")
        gc.collect()
        pump(10)
        self.assertEqual(dlg.edit.text(), "lKijpjohy3*_")
        self.assertTrue(dlg.show_check.isChecked())
        dlg.show_check.setChecked(False)
        from PySide6.QtWidgets import QLineEdit

        self.assertEqual(dlg.edit.echoMode(), QLineEdit.Password)
        dlg.close()
        dlg.deleteLater()
        pump(10)

    def test_ask_text_parsing(self):
        from app.ui.dialogs import form_dialog as fd

        def make_exec(text, cancel=False):
            def fake(self):
                if cancel:
                    self._cancel()
                else:
                    self._edits["value"].setText(text)
                    self._ok()
            return fake

        original = fd.FormDialog.exec
        try:
            fd.FormDialog.exec = make_exec("  17.0.11  ")
            self.assertEqual(fd.ask_text(None, "t", "l", "1.0"), "17.0.11")

            fd.FormDialog.exec = make_exec("   ")
            self.assertIsNone(fd.ask_text(None, "t", "l"))

            fd.FormDialog.exec = make_exec("", cancel=True)
            self.assertIsNone(fd.ask_text(None, "t", "l"))
        finally:
            fd.FormDialog.exec = original

    def test_ask_int_parsing(self):
        from app.ui.dialogs import form_dialog as fd

        def make_exec(text, cancel=False):
            def fake(self):
                if cancel:
                    self._cancel()
                else:
                    self._edits["value"].setText(text)
                    self._ok()
            return fake

        original = fd.FormDialog.exec
        try:
            fd.FormDialog.exec = make_exec("512")
            self.assertEqual(fd.ask_int(None, "t", "l", 256), 512)

            fd.FormDialog.exec = make_exec("abc")
            self.assertIsNone(fd.ask_int(None, "t", "l", 256))

            fd.FormDialog.exec = make_exec("0")
            self.assertIsNone(fd.ask_int(None, "t", "l", 256, minvalue=1))

            fd.FormDialog.exec = make_exec("", cancel=True)
            self.assertIsNone(fd.ask_int(None, "t", "l", 256))
        finally:
            fd.FormDialog.exec = original

    def test_notify_module_exposes_all_feedback_entrypoints(self):
        from app.ui.dialogs import notify

        for name in ("info", "error", "warn", "confirm"):
            self.assertTrue(callable(getattr(notify, name)), name)


class TestThreadBridge(unittest.TestCase):
    def test_post_executes_in_main_thread(self):
        from app.ui.workers import PostBridge

        bridge = PostBridge()
        seen = []
        threads = []

        def cb(value):
            seen.append(value)
            threads.append(threading.get_ident())

        worker = threading.Thread(
            target=lambda: bridge.post(cb, 42), daemon=True
        )
        worker.start()
        worker.join(2)

        self.assertTrue(wait_until(lambda: seen))
        self.assertEqual(seen, [42])
        self.assertEqual(threads[0], threading.get_ident())
        bridge.deleteLater()
        pump(10)

    def test_post_after_delete_is_silent(self):
        from app.ui.workers import PostBridge

        bridge = PostBridge()
        bridge.deleteLater()
        pump(30)
        # C++ 对象已销毁：不应抛异常
        bridge.post(lambda: None, )
        pump(10)

    def test_start_worker_runs_daemon_thread(self):
        from app.ui.workers import start_worker

        done = threading.Event()
        start_worker(done.set)
        self.assertTrue(done.wait(2))


class TestMavenCompatWarning(BaseUiTest):
    def test_warns_for_maven4_on_old_java(self):
        self.box.set_current("java", "1.8.0")
        self.select_tool("maven")
        self.recorder.clear()
        self.window.check_maven_java_compat("4.0.0")
        self.assertEqual(self.recorder.titles(), ["版本兼容性提示"])
        self.assertIn("Java 11", self.recorder.texts()[0])

    def test_no_warn_for_maven3_or_new_java(self):
        self.box.set_current("java", "17.0.1")
        self.select_tool("maven")
        self.recorder.clear()
        self.window.check_maven_java_compat("4.0.0")
        self.window.check_maven_java_compat("3.9.9")
        self.assertEqual(self.recorder.calls, [])

    def test_no_warn_for_other_tools(self):
        self.box.set_current("java", "1.8.0")
        self.select_tool("java")
        self.recorder.clear()
        self.window.check_maven_java_compat("4.0.0")
        self.assertEqual(self.recorder.calls, [])


class TestServiceBackend(unittest.TestCase):
    """服务注册/启停的后端回归（不触真实服务，_run 全部替身）。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="devbox_svc_"))
        self.box = Box(self.tmp / "box.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_redis_community_install_uses_sc_create(self):
        """回归：社区构建 RedisService.exe 不认 install 子命令，必须 sc create 注册。"""
        from app import redissvc

        root = self.tmp / "redis7"
        root.mkdir()
        (root / "RedisService.exe").write_bytes(b"x")
        (root / "redis-server.exe").write_bytes(b"x")
        self.box.add_installed("redis", "7.4.5", root, "download")

        calls = []
        original = redissvc._run
        redissvc._run = lambda cmd, **kw: (calls.append(list(cmd)), (True, ""))[1]
        try:
            res = redissvc.install_service(self.box, "7.4.5")
        finally:
            redissvc._run = original
        self.assertTrue(res["ok"], res)
        self.assertEqual(calls[0][:3], ["sc", "create", "Redis_7_4_5"])
        binpath = calls[0][calls[0].index("binpath=") + 1]
        self.assertIn("RedisService.exe", binpath)
        self.assertIn("-c", binpath)
        self.assertIn("redis.conf", binpath)

    def test_start_stop_uninstalled_friendly_message(self):
        """回归：未安装服务时启停不再抛 2185「服务名无效」，改为可操作提示。"""
        from app import mysqlsvc, redissvc

        for mod in (mysqlsvc, redissvc):
            original = mod._service_exists
            mod._service_exists = lambda name: False
            try:
                for action in (mod.start_service, mod.stop_service):
                    res = action(self.box, "9.9.9")
                    self.assertFalse(res["ok"])
                    self.assertIn("尚未安装", res["message"])
                    self.assertIn("安装服务", res["message"])
            finally:
                mod._service_exists = original


class TestNeo4jUi(BaseUiTest):
    """Neo4j 页签与主窗口集成（业务函数沿用 BaseUiTest 的副作用替身）。"""

    def test_neo4j_nav_and_tab_exist(self):
        nav = self.window.nav_list
        self.assertIn("Neo4j", [nav.item(i).text() for i in range(nav.count())])
        titles = [self.window.tabs.tabText(i) for i in range(self.window.tabs.count())]
        self.assertIn("Neo4j 服务", titles)

    def test_neo4j_page_buttons_follow_selected_tool(self):
        self.select_tool("neo4j")
        page = self.window.neo4j_page
        self.assertTrue(page.buttons["检查 JDK 依赖"].isEnabled())
        self.assertTrue(page.buttons["初始化并设初始密码"].isEnabled())
        self.assertFalse(self.window.mysql_page.buttons["启动"].isEnabled())

    def test_settings_persists_neo4j_download_base(self):
        edit = self.window.settings_page.neo4j_base_edit
        edit.setText("https://mirror.example.com/neo4j/")
        self.click(self.window.settings_page.buttons["保存"])
        self.assertEqual(
            self.box.data["neo4j_download_base"],
            "https://mirror.example.com/neo4j",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
