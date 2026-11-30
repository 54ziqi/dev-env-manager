# -*- coding: utf-8 -*-
"""「下载新版本」页面（对应旧 Tk ``_build_download_tab`` 及下载/刷新流程）。

功能 1:1 迁移：版本列表获取（子线程）、点击版本回填输入框、多源下载
（进度回主线程）、未知大小时的不确定进度动画、下载完成登记与失败恢复。
"""

from pathlib import Path
from urllib.parse import urlparse

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.downloader import download_any, set_proxy, unpack
from app.env import sync_homes
from app.providers import PROVIDERS, apply_custom_download_base
from app.shim import write_shims
from app.ui.constants import TOOL_NAMES, fmt_mb
from app.ui.dialogs import notify
from app.ui.widgets import RowSelectDelegate, make_button, make_label
from app.ui.workers import start_worker


class DownloadPage(QWidget):
    """版本列表获取与下载安装。"""

    def __init__(self, window):
        super().__init__()
        self.win = window
        self.buttons = {}  # 文案 -> 按钮，供交互测试定位
        self._build()

    # ------------------------------------------------------------------ #
    # 界面搭建
    # ------------------------------------------------------------------ #

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["版本", "大小"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionBehavior(QTreeWidget.SelectRows)
        self.tree.setSelectionMode(QTreeWidget.SingleSelection)
        self.tree.setEditTriggers(QTreeWidget.NoEditTriggers)
        # 去掉单元格点状焦点框，整行选中视觉统一
        self.tree.setItemDelegate(RowSelectDelegate(self.tree))
        header = self.tree.header()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Interactive)
        header.resizeSection(1, 120)
        # 点击版本列表中的版本时，回填到版本号输入框
        self.tree.currentItemChanged.connect(self._on_version_select)
        self.tree.currentItemChanged.connect(self._on_row_selected)
        root.addWidget(self.tree, 1)

        # 空状态提示：版本列表为空时给出引导，有数据时自动隐藏
        self.empty_hint = make_label("点击「刷新版本列表」获取可用版本", "hint")
        root.addWidget(self.empty_hint)

        form = QHBoxLayout()
        form.setSpacing(6)
        form.addWidget(make_label("版本号："))
        self.ver_edit = QLineEdit()
        self.ver_edit.setClearButtonEnabled(True)
        self.ver_edit.setPlaceholderText("如 17.0.11（可手输或点上方列表选择）")
        form.addWidget(self.ver_edit, 1)
        # 主操作按钮在前，按钮间距统一 6px
        make_button("下载", self._download, "primary", self.buttons)
        make_button("刷新版本列表", self._refresh_versions, registry=self.buttons)
        form.addWidget(self.buttons["下载"])
        form.addWidget(self.buttons["刷新版本列表"])
        root.addLayout(form)

        # 进度条 + 右侧百分比数字，视觉更清晰
        prog_row = QHBoxLayout()
        prog_row.setSpacing(8)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)
        prog_row.addWidget(self.progress, 1)
        self.pct_label = QLabel("0%")
        self.pct_label.setProperty("class", "sub")
        self.pct_label.setMinimumWidth(52)
        self.pct_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        prog_row.addWidget(self.pct_label)
        root.addLayout(prog_row)

        self.status_label = make_label("", "sub")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

    # ------------------------------------------------------------------ #
    # 刷新
    # ------------------------------------------------------------------ #

    def reset_for_tool_switch(self):
        """切换工具时复位下载页：清空版本列表与输入框，下载中保留进度显示。"""
        self.tree.blockSignals(True)
        try:
            self.tree.clear()
        finally:
            self.tree.blockSignals(False)
        self.ver_edit.clear()
        if not self.win._downloading:
            self._reset_progress_bar()
            self.pct_label.setText("0%")
            self.status_label.setText("")
        self.empty_hint.setVisible(True)

    def refresh_empty_hint(self):
        """按列表是否为空切换空状态提示的显示（纯展示，不影响数据）。"""
        self.empty_hint.setVisible(self.tree.topLevelItemCount() == 0)

    # ------------------------------------------------------------------ #
    # 版本列表
    # ------------------------------------------------------------------ #

    def _on_version_select(self, current, previous=None):
        """点击版本列表中的版本时，回填到版本号输入框。"""
        if current is not None:
            self.ver_edit.setText(current.text(0))

    def _on_row_selected(self, current, previous=None):
        """单击选中行整行加主色浅底背景（与已安装页一致的选中语义）。"""
        if previous is not None:
            for column in range(previous.columnCount()):
                previous.setBackground(column, QBrush())
        if current is not None:
            bg = QBrush(QColor(self.win.palette.get("primary_light", "#e8f0ff")))
            for column in range(current.columnCount()):
                current.setBackground(column, bg)

    def _refresh_versions(self):
        """在子线程中获取版本列表，避免界面卡死。"""
        tool = self.win.tool
        query = self.ver_edit.text().strip()

        self.buttons["刷新版本列表"].setEnabled(False)
        self.status_label.setText("正在获取版本列表...")
        start_worker(self._load_versions, tool, query)

    def _load_versions(self, tool, query):
        """子线程：调用 ``Provider.list_versions``。"""
        try:
            items = PROVIDERS[tool].list_versions(query or None)
        except Exception:  # noqa: BLE001 - 网络/解析异常统一兜底
            items = []
        self.win.post(self._versions_loaded, tool, items)

    def _versions_loaded(self, tool, items):
        """主线程：回填版本列表（期间切换过工具则丢弃过期结果）。"""
        self.buttons["刷新版本列表"].setEnabled(True)
        if tool != self.win.tool:
            return

        self.tree.blockSignals(True)
        try:
            self.tree.clear()
            for item in items or []:
                ver = item.get("ver", "")
                size = item.get("size", 0)
                size_txt = fmt_mb(size) if size else "-"
                self.tree.addTopLevelItem(QTreeWidgetItem([str(ver), size_txt]))
        finally:
            self.tree.blockSignals(False)
        self.refresh_empty_hint()

        if items:
            self.status_label.setText(
                "共获取到 %d 个版本，可选择或手动输入版本号。" % len(items)
            )
        else:
            self.status_label.setText("获取失败，可手动输入版本号。")

    # ------------------------------------------------------------------ #
    # 下载
    # ------------------------------------------------------------------ #

    def _download(self):
        """根据版本号输入框的内容发起下载（在子线程中执行）。"""
        win = self.win
        tool = win.tool
        ver = self.ver_edit.text().strip()
        if not ver:
            notify.warn(win, "提示", "请先选择或输入要下载的版本号。")
            return

        mirror = win.box.data.get("mirror", "cn")
        urls = PROVIDERS[tool].build_urls(ver, mirror)
        urls = apply_custom_download_base(win.box, tool, urls)
        if not urls:
            notify.error(
                win, "错误", "无法为版本 %s 构造下载地址，请检查版本号。" % ver
            )
            return

        win.check_maven_java_compat(ver)
        win.check_java_requirement(ver)

        # 下载文件名从首选 URL 的 basename 提取（各镜像文件名一致）
        filename = Path(urlparse(urls[0]).path).name or ("%s-%s.zip" % (tool, ver))
        dest = Path(win.box.data["cache_dir"]) / filename
        target_dir = Path(win.box.data["runtime_dir"]) / tool / ver

        self.buttons["下载"].setEnabled(False)
        win._downloading = True
        self._reset_progress_bar()
        self.status_label.setText("开始下载：%s" % filename)

        start_worker(self._download_worker, tool, ver, urls, dest, target_dir)

    def _download_worker(self, tool, ver, urls, dest, target_dir):
        """子线程：多源下载 -> 解压 -> post_install -> 回主线程登记。"""
        # 每次下载前同步代理设置（设置项可能已改但尚未保存 / 启动时已配置）
        set_proxy(self.win.box.data.get("download_proxy", ""))
        try:
            download_any(urls, dest, cb=self._progress_cb)
            self.win.post(self.status_label.setText, "下载完成，正在解压...")
            unpack(dest, target_dir)
            PROVIDERS[tool].post_install(target_dir)
        except Exception as exc:  # noqa: BLE001 - 子线程异常统一转主线程提示
            self.win.post(self._download_failed, exc, tool)
            return
        self.win.post(self._download_done, tool, ver, target_dir)

    def _progress_cb(self, downloaded, total):
        """下载进度回调（在子线程中被调用，转发到主线程）。"""
        self.win.post(self._update_progress, downloaded, total)

    def _reset_progress_bar(self):
        """复位进度条为确定模式、0%。"""
        self.progress.setRange(0, 100)
        self.progress.setValue(0)

    def _update_progress(self, downloaded, total):
        """主线程：更新进度条与状态文字。

        部分镜像不返回 Content-Length（total<=0），确定模式进度条会看似卡住，
        此时改用不确定进度动画（range 0,0 自动滚动）明确表示「正在下载」。
        """
        if total and total > 0:
            pct = min(100.0, downloaded * 100.0 / total)
            if self.progress.maximum() != 100:
                self.progress.setRange(0, 100)
            self.progress.setValue(int(pct))
            self.pct_label.setText("%.0f%%" % pct)
            self.status_label.setText(
                "下载中 %.1f%%（%s / %s）"
                % (pct, fmt_mb(downloaded), fmt_mb(total))
            )
        else:
            if self.progress.maximum() != 0:
                self.progress.setRange(0, 0)
            self.pct_label.setText("大小未知")
            self.status_label.setText(
                "下载中 %s（镜像未提供总大小）" % fmt_mb(downloaded)
            )

    def _download_done(self, tool, ver, target_dir):
        """主线程：登记安装记录、设为当前、生成 shim 与同步环境变量。"""
        win = self.win
        prev = win.box.current(tool)
        try:
            win.box.add_installed(tool, ver, target_dir, "download")
            win.box.set_current(tool, ver)
            write_shims(win.box)
            sync_homes(win.box)
        except Exception as exc:  # noqa: BLE001
            notify.error(win, "错误", "安装登记失败：%s" % exc)

        win._downloading = False
        self.buttons["下载"].setEnabled(True)
        self._reset_progress_bar()
        self.progress.setValue(100)
        self.pct_label.setText("100%")
        self.status_label.setText(
            "下载并安装完成：%s %s" % (TOOL_NAMES.get(tool, tool), ver)
        )
        win.refresh_installed()
        win.refresh_status()
        # 下载安装即版本切换：MySQL/Redis 需停旧启新，避免旧实例继续占用端口
        win.restart_services_on_switch(prev, ver)

    def _download_failed(self, exc, tool=None):
        """主线程：下载/解压失败提示并恢复按钮。

        Provider 可通过 ``download_hint`` 提供该工具专属的人工兜底指引
        （Neo4j 官方下载域名在国内被地区拦截时提示手动下载 + 导入）。
        """
        self.win._downloading = False
        self.buttons["下载"].setEnabled(True)
        self._reset_progress_bar()
        self.status_label.setText("下载失败。")
        message = str(exc)
        hint = getattr(PROVIDERS.get(tool or self.win.tool), "download_hint", "")
        if hint:
            message += "\n\n" + str(hint)
        notify.error(self.win, "下载失败", message)
