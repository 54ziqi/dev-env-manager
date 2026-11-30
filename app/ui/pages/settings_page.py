# -*- coding: utf-8 -*-
"""「设置」页面（对应旧 Tk ``_build_settings_tab`` 及主题/下载源/目录设置）。

功能 1:1 迁移：界面主题下拉（选择即切换并持久化）、下载源下拉（即改即存）、
运行时目录与 Shim 目录编辑、保存并回填规范化路径。
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from app.downloader import set_proxy
from app.ui.dialogs import notify
from app.ui.theme import THEMES, THEME_LABELS
from app.ui.widgets import make_button


class SettingsPage(QWidget):
    """主题、下载源与目录设置。"""

    #: 下载源展示名 -> 配置 key（选择即持久化到 box.json）
    MIRROR_OPTIONS = [
        ("国内镜像（优先，自动回退官方）", "cn"),
        ("官方源", "default"),
    ]

    def __init__(self, window):
        super().__init__()
        self.win = window
        self.buttons = {}  # 文案 -> 按钮，供交互测试定位
        self._syncing_theme = False
        self._build()

    # ------------------------------------------------------------------ #
    # 界面搭建
    # ------------------------------------------------------------------ #

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        root.addLayout(form)

        # 主题下拉框：可读标签 -> 主题 key，选择即切换并持久化
        self.theme_combo = QComboBox()
        self.theme_combo.addItems([THEME_LABELS[key] for key in THEMES])
        self.theme_combo.setMinimumWidth(200)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_change)
        form.addRow("界面主题：", self.theme_combo)

        # 下载源：国内镜像优先（失败自动回退官方）/ 仅官方源；选择即持久化
        self.mirror_combo = QComboBox()
        self.mirror_combo.addItems([label for label, _ in self.MIRROR_OPTIONS])
        self.mirror_combo.setMinimumWidth(280)
        mirror_key = str(self.win.box.data.get("mirror", "cn"))
        index = next(
            (i for i, (_, key) in enumerate(self.MIRROR_OPTIONS) if key == mirror_key),
            0,
        )
        self.mirror_combo.setCurrentIndex(index)
        self.mirror_combo.currentIndexChanged.connect(self._on_mirror_change)
        form.addRow("下载源：", self.mirror_combo)

        self.runtime_edit = QLineEdit(str(self.win.box.data.get("runtime_dir", "")))
        form.addRow("运行时目录：", self.runtime_edit)
        self.shim_edit = QLineEdit(str(self.win.box.data.get("shim_dir", "")))
        form.addRow("Shim 目录：", self.shim_edit)

        # Neo4j 官方 dist.neo4j.org 在国内被地区拦截，允许填可达的镜像/代理根地址
        self.neo4j_base_edit = QLineEdit(
            str(self.win.box.data.get("neo4j_download_base", ""))
        )
        self.neo4j_base_edit.setPlaceholderText(
            "可选，如 https://your-mirror.example.com/neo4j；留空则用官方源"
        )
        form.addRow("Neo4j 下载源：", self.neo4j_base_edit)

        # 下载代理：用于绕开地域封锁（如 Neo4j 官方 CDN 在中国大陆被拦截）。
        # 填 http(s)://host:port 形式的 HTTP 代理；留空则尊重系统代理环境变量。
        self.proxy_edit = QLineEdit(
            str(self.win.box.data.get("download_proxy", ""))
        )
        self.proxy_edit.setPlaceholderText(
            "可选，如 http://127.0.0.1:7890；留空则用系统代理环境变量"
        )
        form.addRow("下载代理：", self.proxy_edit)

        row = QWidget()
        row_layout = QVBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.addStretch(1)
        make_button("保存", self._save_settings, registry=self.buttons)
        row_layout.addWidget(self.buttons["保存"])
        root.addWidget(row)
        root.addStretch(1)

    # ------------------------------------------------------------------ #
    # 刷新
    # ------------------------------------------------------------------ #

    def refresh(self):
        """回填配置中的目录值（保存后 / 启动后调用）。"""
        self.runtime_edit.setText(str(self.win.box.data.get("runtime_dir", "")))
        self.shim_edit.setText(str(self.win.box.data.get("shim_dir", "")))
        self.neo4j_base_edit.setText(
            str(self.win.box.data.get("neo4j_download_base", ""))
        )
        self.proxy_edit.setText(
            str(self.win.box.data.get("download_proxy", ""))
        )
        self.sync_theme_combo()

    def sync_theme_combo(self):
        """程序化切换主题后同步下拉框展示（不触发切换事件）。"""
        self._syncing_theme = True
        try:
            self.theme_combo.setCurrentText(THEME_LABELS.get(self.win.theme_name, ""))
        finally:
            self._syncing_theme = False

    # ------------------------------------------------------------------ #
    # 动作
    # ------------------------------------------------------------------ #

    def _on_theme_change(self, index):
        """设置页主题下拉框变更：把展示名映射回主题 key 并切换。"""
        if self._syncing_theme:
            return
        label = self.theme_combo.currentText()
        key = next((k for k, disp in THEME_LABELS.items() if disp == label), None)
        if key:
            self.win.apply_theme(key)

    def _on_mirror_change(self, index):
        """下载源下拉变更：把展示名映射回 key 并持久化到配置。"""
        if self._syncing_theme:
            return
        label = self.mirror_combo.currentText()
        key = next((k for l, k in self.MIRROR_OPTIONS if l == label), None)
        if key:
            try:
                self.win.box.data["mirror"] = key
                self.win.box.save()
            except Exception as exc:  # noqa: BLE001 - 持久化失败不影响界面
                print("[DevBox] 警告：保存下载源设置失败：%s" % exc)

    def _save_settings(self):
        """保存 runtime_dir / shim_dir 到配置并刷新相关显示。"""
        win = self.win
        runtime_dir = self.runtime_edit.text().strip()
        shim_dir = self.shim_edit.text().strip()
        neo4j_base = self.neo4j_base_edit.text().strip().rstrip("/")
        proxy = self.proxy_edit.text().strip()
        try:
            if runtime_dir:
                win.box.data["runtime_dir"] = runtime_dir
            if shim_dir:
                win.box.data["shim_dir"] = shim_dir
            win.box.data["neo4j_download_base"] = neo4j_base
            win.box.data["download_proxy"] = proxy
            set_proxy(proxy)  # 立即生效，无需重启
            win.box.save()
        except Exception as exc:  # noqa: BLE001
            notify.error(win, "保存失败", str(exc))
            return

        # 回填规范化后的路径，并刷新状态栏
        self.refresh()
        win.refresh_status()
        notify.info(win, "已保存", "设置已保存。")
