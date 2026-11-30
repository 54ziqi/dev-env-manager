# -*- coding: utf-8 -*-
"""主窗口（对应旧 Tk ``App`` 的窗口骨架：头部、左右分栏、状态栏、工具切换）。

职责：
- 持有 ``box`` / 当前线程桥 ``post`` / 当前工具 ``tool``；
- 构建头部标题区、左侧环境导航（QListWidget）、右侧页签（QTabWidget）、
  底部状态栏；
- 作为各页面的上下文：提供刷新、选中版本、主题切换、兼容性告警等统一入口；
- 首次运行提示延迟 300ms 弹出（与旧实现一致）。
"""

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app import deps
from app.config import Box
from app.providers import TOOL_ORDER
from app.ui.constants import (
    APP_VERSION,
    APP_WINDOW_TITLE,
    NOTICE_ATTR,
    TOOL_NAMES,
    java_major,
)
from app.ui.dialogs import notify, show_about
from app.ui.pages.download_page import DownloadPage
from app.ui.pages.installed_page import InstalledPage
from app.ui.pages.mysql_page import MysqlPage
from app.ui.pages.neo4j_page import Neo4jPage
from app.ui.pages.redis_page import RedisPage
from app.ui.pages.settings_page import SettingsPage
from app.ui.theme import THEMES, apply_theme, resolve_theme
from app.ui.widgets import make_button, make_label
from app.ui.workers import PostBridge

#: 右侧页签标题（顺序固定；新增服务型工具时在此追加）
TAB_TITLES = [
    "已安装版本", "下载新版本", "设置",
    "MySQL 服务", "Redis 服务", "Neo4j 服务",
]


class MainWindow(QMainWindow):
    """环境管理主窗口：左右分栏 + 功能页签 + 状态栏。"""

    def __init__(self, box):
        super().__init__()
        self.box = box
        self.tool = TOOL_ORDER[0]
        self._downloading = False  # 是否有下载正在进行（切换工具时保留进度显示）

        # 当前主题（从配置读取，非法值回退默认）与激活配色令牌
        self.theme_name = resolve_theme(box.data.get("theme"))
        self.palette = dict(THEMES[self.theme_name])

        # 子线程 → 主线程回调桥（等价旧 ``_post``/``root.after``）
        self._bridge = PostBridge(self)

        self._build_ui()
        self._center_window(1060, 680)
        apply_theme(self._app(), self.theme_name)

        # 默认选中第一个工具，触发各页签内容刷新（同时高亮左侧导航）
        self._syncing_nav = True
        self.nav_list.setCurrentRow(0)
        self._syncing_nav = False
        self._select_tool(0)

    # ------------------------------------------------------------------ #
    # 便捷访问
    # ------------------------------------------------------------------ #

    @staticmethod
    def _app():
        from PySide6.QtWidgets import QApplication

        return QApplication.instance()

    def post(self, func, *args):
        """把回调从子线程投递到主线程执行；窗口已销毁时静默忽略。"""
        self._bridge.post(func, *args)

    # ------------------------------------------------------------------ #
    # 界面构建
    # ------------------------------------------------------------------ #

    def _build_ui(self):
        """搭建顶部标题区、左右分栏（导航 + 页签）与底部状态栏。"""
        self.setWindowTitle(APP_WINDOW_TITLE)
        self.setMinimumSize(600, 400)

        try:
            from app import resource_path

            self.setWindowIcon(QIcon(str(resource_path("devbox.ico"))))
        except Exception:  # noqa: BLE001 - 图标缺失时静默回退
            pass

        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.setCentralWidget(central)

        # 顶部标题区：主色强调条 + 大字号产品名 + 副标题，底部分隔线
        header = QFrame()
        header.setProperty("class", "header")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(16, 10, 16, 10)
        header_layout.setSpacing(10)

        accent = QFrame()
        accent.setProperty("class", "accent")
        accent.setFixedWidth(4)
        accent.setFixedHeight(26)
        header_layout.addWidget(accent)

        header_layout.addWidget(make_label("环境管理", "title"))
        header_layout.addWidget(make_label("多版本开发环境管理器", "subtitle"))
        header_layout.addStretch(1)
        header_layout.addWidget(make_label("v" + APP_VERSION, "subtitle"))
        self.about_button = make_button("关于", self.show_about)
        header_layout.addWidget(self.about_button)
        outer.addWidget(header)

        # 主区分栏：左侧环境导航 | 右侧页签
        splitter = QSplitter()
        splitter.setChildrenCollapsible(False)

        self.nav_list = QListWidget()
        self.nav_list.setObjectName("toolNav")
        self.nav_list.setFixedWidth(170)
        self.nav_list.setSelectionMode(QListWidget.SingleSelection)
        for tool in TOOL_ORDER:
            QListWidgetItem(TOOL_NAMES.get(tool, tool), self.nav_list)
        self.nav_list.currentRowChanged.connect(self._on_nav_select)
        splitter.addWidget(self.nav_list)

        self.tabs = QTabWidget()
        self.installed_page = InstalledPage(self)
        self.download_page = DownloadPage(self)
        self.settings_page = SettingsPage(self)
        self.mysql_page = MysqlPage(self)
        self.redis_page = RedisPage(self)
        self.neo4j_page = Neo4jPage(self)
        for title, page in zip(
            TAB_TITLES,
            [
                self.installed_page,
                self.download_page,
                self.settings_page,
                self.mysql_page,
                self.redis_page,
                self.neo4j_page,
            ],
        ):
            self.tabs.addTab(page, title)
        # 在「已安装版本」中切换选中项时，同步刷新各服务页
        self.installed_page.selection_changed.connect(self._on_installed_select)
        # 进入服务页签时重新自动关联运行中的版本
        self.tabs.currentChanged.connect(self._on_tab_changed)
        splitter.addWidget(self.tabs)

        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([170, 890])
        outer.addWidget(splitter, 1)

        # 底部状态栏：展示当前选中工具与当前版本
        status = QStatusBar()
        status.setSizeGripEnabled(False)
        self.setStatusBar(status)

    def _center_window(self, width, height):
        """把窗口设为指定尺寸并居中显示（装饰性，失败仅回退默认尺寸）。"""
        try:
            screen = self.screen()
            if screen is None:
                self.resize(width, height)
                return
            area = screen.availableGeometry()
            w = min(width, max(area.width() - 40, 600))
            h = min(height, max(area.height() - 80, 400))
            self.resize(w, h)
            frame = self.frameGeometry()
            frame.moveCenter(area.center())
            self.move(frame.topLeft())
        except Exception:  # noqa: BLE001 - 几何设置失败不影响功能
            self.resize(width, height)

    # ------------------------------------------------------------------ #
    # 工具切换
    # ------------------------------------------------------------------ #

    def _on_nav_select(self, row):
        """左侧导航选中事件。"""
        if getattr(self, "_syncing_nav", False):
            return
        self._select_tool(row)

    def _select_tool(self, index):
        """切换当前工具并刷新右侧各页签内容。"""
        if index < 0 or index >= len(TOOL_ORDER):
            return
        self.tool = TOOL_ORDER[index]

        # 工具切换后服务页重新自动关联运行中版本（清除旧的手动选择）
        self.mysql_page.reset_auto_pick()
        self.redis_page.reset_auto_pick()
        self.neo4j_page.reset_auto_pick()

        self.refresh_installed()

        # 下载页复位：清空版本列表、输入框（下载中保留进度与状态显示）
        self.download_page.reset_for_tool_switch()
        self.download_page.refresh_empty_hint()

        self.refresh_status()

    def refresh_installed(self):
        """从 ``box.installed_list`` 重新加载列表并同步刷新服务页。"""
        self.installed_page.refresh()
        self.refresh_mysql()
        self.refresh_redis()
        self.refresh_neo4j()

    def refresh_empty_hints(self):
        """按列表是否为空切换两处空状态提示的显示。"""
        self.installed_page.empty_hint.setVisible(
            self.installed_page.tree.topLevelItemCount() == 0
        )
        self.download_page.refresh_empty_hint()

    def refresh_status(self):
        """刷新底部状态栏中的当前工具与当前版本。"""
        name = TOOL_NAMES.get(self.tool, self.tool)
        current = self.box.current(self.tool)
        if current:
            text = "工具：%s        当前版本：%s" % (name, current)
        else:
            text = "工具：%s        当前版本：未设置" % name
        self.statusBar().showMessage(text)

    def status_set(self, text):
        """直接写入状态栏文案（子线程经 ``post`` 调用）。"""
        self.statusBar().showMessage(str(text))

    def _on_installed_select(self):
        """「已安装版本」选中项变化时，刷新各服务页。"""
        self.refresh_mysql()
        self.refresh_redis()
        self.refresh_neo4j()

    def _on_tab_changed(self, index):
        """页签切换：进入服务页时自动关联运行中版本 / 查询服务状态。"""
        widget = self.tabs.widget(index)
        if widget is self.mysql_page:
            self.mysql_page.on_shown()
        elif widget is self.redis_page:
            self.redis_page.on_shown()
        elif widget is self.neo4j_page:
            self.neo4j_page.on_shown()

    def refresh_mysql(self):
        """刷新 MySQL 服务页。"""
        self.mysql_page.refresh()

    def refresh_redis(self):
        """刷新 Redis 服务页。"""
        self.redis_page.refresh()

    def refresh_neo4j(self):
        """刷新 Neo4j 服务页。"""
        self.neo4j_page.refresh()

    def selected_installed_ver(self):
        """返回「已安装版本」列表中选中行的版本号；未选中返回 ``None``。"""
        return self.installed_page.selected_ver()

    def select_installed_ver(self, ver):
        """在「已安装版本」列表中选中指定版本行。"""
        return self.installed_page.select_ver(ver)

    def restart_services_on_switch(self, prev, ver):
        """切换服务型工具当前版本后停旧启新（其他工具无常驻服务）。"""
        if not prev or prev == ver:
            return
        if self.tool == "mysql":
            self.mysql_page.restart_on_switch(prev, ver)
        elif self.tool == "redis":
            self.redis_page.restart_on_switch(prev, ver)
        elif self.tool == "neo4j":
            self.neo4j_page.restart_on_switch(prev, ver)

    # ------------------------------------------------------------------ #
    # 主题与「关于」
    # ------------------------------------------------------------------ #

    def apply_theme(self, name, persist=True):
        """切换到指定主题：重应用 QSS 并刷新依赖配色的页面。

        ``persist=True`` 时把选择写入 box.json；非法主题名回退默认主题。
        """
        if name not in THEMES:
            name = "light"
        self.theme_name = name
        self.palette = dict(THEMES[name])
        apply_theme(self._app(), name)
        self.settings_page.sync_theme_combo()
        # 已安装列表的「当前版本」高亮取自主题令牌，需重绘
        self.installed_page.refresh()
        if persist:
            try:
                self.box.data["theme"] = name
                self.box.save()
            except Exception as exc:  # noqa: BLE001 - 持久化失败不影响界面
                print("[DevBox] 警告：保存主题设置失败：%s" % exc)

    def show_about(self):
        """弹出「关于」：展示版本号、开发者与 MIT 许可/版权信息。"""
        show_about(self)

    def check_maven_java_compat(self, ver):
        """Maven 4.x 需要 Java 11+，与当前 Java（如 8）明显不兼容时给出告警。"""
        if self.tool != "maven":
            return
        if not str(ver).startswith("4."):
            return
        major = java_major(self.box.current("java"))
        if major is not None and major < 11:
            notify.warn(
                self,
                "版本兼容性提示",
                "Maven %s 需要 Java 11 及以上版本，当前 Java 主版本为 %s，"
                "可能无法正常运行。" % (ver, major),
            )

    def check_java_requirement(self, ver):
        """通用 JDK 依赖告警：Neo4j 等需要 JVM 的工具在切换 / 下载前提示。

        与 :meth:`check_maven_java_compat` 的区别：要求来自 :mod:`app.deps` 的
        官方版本映射，而不是特例化硬编码；这里只提示不阻断，真正启动服务时由
        :mod:`app.neo4jsvc` 做强制校验（缺 JDK 或版本不符会拒绝启动）。
        """
        req = deps.java_requirement(self.tool, ver)
        if not req:
            return
        try:
            status = deps.check_java(self.box, ver, tool=self.tool)
        except Exception:  # noqa: BLE001 - 提示失败不得阻断切换
            return
        if status.get("level") == "error":
            notify.warn(
                self,
                "JDK 依赖提示",
                "%s\n\n可在「Neo4j 服务」页点击「检查 JDK 依赖」查看详情。"
                % status.get("message", ""),
            )

    # ------------------------------------------------------------------ #
    # 启动
    # ------------------------------------------------------------------ #

    def run(self):
        """显示窗口并进入主事件循环；启动后按需弹出首次运行提示。"""
        self.show()
        notice = getattr(self.box, NOTICE_ATTR, None)
        if notice:
            QTimer.singleShot(
                300,
                lambda: notify.info(self, "环境管理", str(notice)),
            )
        from PySide6.QtWidgets import QApplication

        return QApplication.exec()
