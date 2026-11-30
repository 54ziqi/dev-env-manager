# -*- coding: utf-8 -*-
"""「已安装版本」页面（对应旧 Tk ``_build_installed_tab`` 及其全部动作）。

功能 1:1 迁移：版本列表（当前版本高亮 / 斑马纹）、双击设为当前、
快速切换下拉、设为当前、导入本地 zip、卸载版本、扫描系统环境。
耗时操作（扫描 / 卸载）在守护子线程执行，结果经 ``window.post`` 回主线程。
"""

import shutil
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app import systemscan, uninstall
from app.downloader import unpack, validate_zip_package
from app.env import sync_homes
from app.providers import PROVIDERS
from app.shim import write_shims
from app.ui.constants import TOOL_NAMES, guess_version_from_name, installed_has_marker, source_label
from app.ui.dialogs import ask_text, notify
from app.ui.widgets import RowSelectDelegate, make_button, make_label
from app.ui.workers import start_worker


class InstalledPage(QWidget):
    """已安装版本列表与版本生命周期动作。"""

    #: 选中行变化（含刷新后清空）时发出，主窗口据此刷新 MySQL/Redis 页
    selection_changed = Signal()

    def __init__(self, window):
        super().__init__()
        self.win = window
        self.buttons = {}  # 文案 -> 按钮，供交互测试定位
        self._updating_combo = False
        self._current_item = None  # 「当前版本」行（绿色高亮，不被选中色覆盖）
        self._build()

    # ------------------------------------------------------------------ #
    # 界面搭建
    # ------------------------------------------------------------------ #

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["版本", "来源", "路径"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionBehavior(QTreeWidget.SelectRows)
        self.tree.setSelectionMode(QTreeWidget.SingleSelection)
        self.tree.setEditTriggers(QTreeWidget.NoEditTriggers)
        # 去掉单元格点状焦点框，整行选中视觉统一
        self.tree.setItemDelegate(RowSelectDelegate(self.tree))
        header = self.tree.header()
        header.setSectionResizeMode(0, QHeaderView.Interactive)
        header.setSectionResizeMode(1, QHeaderView.Interactive)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        header.resizeSection(0, 150)
        header.resizeSection(1, 90)
        # 双击行 = 设为当前，缩短操作路径；单击选中行加背景色反馈
        self.tree.itemDoubleClicked.connect(lambda *_: self._set_current())
        self.tree.currentItemChanged.connect(self._on_current_item_changed)
        root.addWidget(self.tree, 1)

        # 空状态提示：列表为空时给出引导，有数据时自动隐藏
        self.empty_hint = make_label(
            "暂无已安装版本——可点击「扫描系统环境」或「下载新版本」", "hint"
        )
        root.addWidget(self.empty_hint)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        bar.addWidget(make_label("当前版本："))
        # 快速切换当前版本：下拉选择即生效，免去「选中行 + 点按钮」两步操作
        self.quick_combo = QComboBox()
        self.quick_combo.setMinimumWidth(150)
        self.quick_combo.currentIndexChanged.connect(self._on_quick_switch)
        bar.addWidget(self.quick_combo)
        bar.addSpacing(6)
        make_button("设为当前", self._set_current, "primary", self.buttons)
        make_button("导入本地 zip", self._import_zip, registry=self.buttons)
        make_button("卸载版本", self._uninstall_version, "danger", self.buttons)
        make_button("扫描系统环境", self._scan_system, registry=self.buttons)
        for text in ("设为当前", "导入本地 zip", "卸载版本", "扫描系统环境"):
            bar.addWidget(self.buttons[text])
        bar.addStretch(1)
        root.addLayout(bar)

    # ------------------------------------------------------------------ #
    # 刷新
    # ------------------------------------------------------------------ #

    def refresh(self):
        """从 ``box.installed_list`` 重新加载列表并同步快速切换下拉框。"""
        box, tool = self.win.box, self.win.tool
        prev_sel = self.selected_ver()
        # 重建期间阻塞信号：clear() 会销毁旧行，避免 currentItemChanged
        # 回调触碰已删除的 C++ 对象；重建完成后统一恢复选中并通知
        self.tree.blockSignals(True)
        try:
            self.tree.clear()
            self._current_item = None
            current = box.current(tool)
            for index, record in enumerate(box.installed_list(tool)):
                ver = str(record.get("ver", ""))
                item = QTreeWidgetItem(
                    [ver, source_label(record.get("source", "")), str(record.get("path", ""))]
                )
                # 当前激活版本：浅绿底 + 成功色加粗；其余行交给斑马纹
                if current and ver == str(current):
                    self._paint_current_row(item)
                    self._current_item = item
                item.setToolTip(2, str(record.get("path", "")))
                self.tree.addTopLevelItem(item)
        finally:
            self.tree.blockSignals(False)

        # 刷新后保留原选中行；无选中时默认选中当前版本行，单击即有背景色反馈
        if prev_sel and self.select_ver(prev_sel):
            pass
        elif self._current_item is not None:
            self.tree.setCurrentItem(self._current_item)
        else:
            self.selection_changed.emit()

        # 同步快速切换下拉框：列出当前工具所有已安装版本并回填激活版本
        self._updating_combo = True
        try:
            self.quick_combo.clear()
            self.quick_combo.addItems(
                [str(r.get("ver", "")) for r in box.installed_list(tool)]
            )
            if current:
                self.quick_combo.setCurrentText(str(current))
        finally:
            self._updating_combo = False

        self.empty_hint.setVisible(self.tree.topLevelItemCount() == 0)

    def _paint_current_row(self, item):
        """把整行按「当前版本」语义着色（浅绿底 + 成功色加粗）。"""
        pal = self.win.palette
        bg = QBrush(QColor(pal.get("success_bg", "#eaf6ee")))
        fg = QBrush(QColor(pal.get("success", "#2ea44f")))
        font = QFont(self.font())
        font.setBold(True)
        for column in range(item.columnCount()):
            item.setBackground(column, bg)
            item.setForeground(column, fg)
            item.setFont(column, font)

    def _on_current_item_changed(self, current, previous):
        """单击选中行：整行加主色浅底背景（当前版本行保持绿色高亮）。"""
        if previous is not None and previous is not self._current_item:
            for column in range(previous.columnCount()):
                previous.setBackground(column, QBrush())
        if current is not None and current is not self._current_item:
            bg = QBrush(QColor(self.win.palette.get("primary_light", "#e8f0ff")))
            for column in range(current.columnCount()):
                current.setBackground(column, bg)
        self.selection_changed.emit()

    def selected_ver(self):
        """返回列表中选中行的版本号；未选中返回 ``None``。"""
        item = self.tree.currentItem()
        return item.text(0) if item is not None else None

    def select_ver(self, ver):
        """选中指定版本行；未找到返回 ``False``。"""
        for index in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(index)
            if item.text(0) == str(ver):
                self.tree.setCurrentItem(item)
                return True
        return False

    # ------------------------------------------------------------------ #
    # 设为当前
    # ------------------------------------------------------------------ #

    def _on_quick_switch(self, index):
        """快速切换下拉框变更：选中对应行并立即设为当前版本。"""
        if self._updating_combo:
            return
        ver = self.quick_combo.currentText()
        if not ver or ver == self.win.box.current(self.win.tool):
            return
        if not self.select_ver(ver):
            return
        self._set_current()

    def _set_current(self):
        """把选中的已安装版本设为当前版本，并重新生成 shim、同步环境变量。"""
        win = self.win
        ver = self.selected_ver()
        if not ver:
            notify.info(win, "提示", "请先在列表中选择一个已安装版本。")
            return

        win.check_maven_java_compat(ver)
        win.check_java_requirement(ver)

        prev = win.box.current(win.tool)
        try:
            win.box.set_current(win.tool, ver)
            write_shims(win.box)
            sync_homes(win.box)
        except Exception as exc:  # noqa: BLE001 - 界面层需兜底提示
            notify.error(win, "错误", "切换当前版本失败：%s" % exc)
            return

        win.refresh_installed()
        win.refresh_status()
        # 切换 MySQL / Redis 版本：停旧启新，避免端口/实例冲突
        win.restart_services_on_switch(prev, ver)

    # ------------------------------------------------------------------ #
    # 导入本地 zip
    # ------------------------------------------------------------------ #

    def _import_zip(self):
        """导入本地 zip 压缩包为指定版本（先校验是否为对应工具的安装包）。"""
        win = self.win
        tool = win.tool
        path, _ = QFileDialog.getOpenFileName(
            win,
            "选择本地 zip 压缩包",
            "",
            "Zip 压缩包 (*.zip);;所有文件 (*.*)",
        )
        if not path:
            return

        # 1) 解压前先校验：合法 zip 且含当前工具的关键文件（避免装错包）
        markers = PROVIDERS[tool].install_markers
        try:
            validate_zip_package(path, markers)
        except ValueError as exc:
            notify.error(win, "导入失败", str(exc))
            return

        ver = ask_text(win, "版本号", "请输入该压缩包对应的版本号：",
                       guess_version_from_name(path))
        if not ver:
            return

        target_dir = Path(win.box.data["runtime_dir"]) / tool / ver
        try:
            unpack(path, target_dir)
            PROVIDERS[tool].post_install(target_dir)
        except ValueError as exc:
            # 路径遍历/损坏等校验失败：清理半成品，不登记
            shutil.rmtree(target_dir, ignore_errors=True)
            notify.error(win, "导入失败", str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            shutil.rmtree(target_dir, ignore_errors=True)
            notify.error(win, "导入失败", "解压失败：%s" % exc)
            return

        # 2) 解压后再校验：目标目录确实含关键文件（防止空目录/结构异常）
        missing = [m for m in markers if not installed_has_marker(target_dir, m)]
        if missing:
            shutil.rmtree(target_dir, ignore_errors=True)
            notify.error(
                win,
                "导入失败",
                "解压后未找到 %s，该压缩包可能不是完整的 %s 安装包。"
                % ("、".join(missing), TOOL_NAMES.get(tool, tool)),
            )
            return

        win.box.add_installed(tool, ver, target_dir, "import")
        win.refresh_installed()
        win.refresh_status()
        notify.info(
            win,
            "导入成功",
            "已导入 %s %s。\n可在“已安装版本”中“设为当前”以启用。"
            % (TOOL_NAMES.get(tool, tool), ver),
        )

    # ------------------------------------------------------------------ #
    # 扫描系统环境
    # ------------------------------------------------------------------ #

    def _scan_system(self):
        """扫描系统已安装环境并注册进 DevBox（子线程执行，不覆盖已有记录）。"""
        win = self.win
        tool = win.tool
        self.buttons["扫描系统环境"].setEnabled(False)
        win.status_set("正在扫描系统已安装环境...")
        start_worker(self._scan_system_worker, tool)

    def _scan_system_worker(self, tool):
        """子线程：调用 ``systemscan.scan_system`` 扫描指定工具的系统安装。"""
        try:
            found = systemscan.scan_system(tool)
        except Exception as exc:  # noqa: BLE001 - 扫描异常统一转主线程提示
            self.win.post(self._scan_system_failed, exc)
            return
        self.win.post(self._scan_system_done, tool, found)

    def _scan_system_done(self, tool, found):
        """主线程：注册扫描结果（绝不覆盖已有记录）、刷新并汇报数量。"""
        win = self.win
        self.buttons["扫描系统环境"].setEnabled(True)
        added = skipped = 0
        try:
            for record in (found or {}).get(tool, []) or []:
                ver = record.get("ver")
                path = record.get("path")
                if not ver or not path:
                    continue
                # 任何来源的同版本记录已存在时跳过，绝不覆盖
                if win.box.find_installed(tool, ver) is None:
                    win.box.add_installed(tool, ver, path, "system")
                    added += 1
                else:
                    skipped += 1
        except Exception as exc:  # noqa: BLE001
            win.refresh_installed()
            win.refresh_status()
            notify.error(win, "错误", "注册系统环境失败：%s" % exc)
            return

        win.refresh_installed()
        win.refresh_status()
        notify.info(
            win,
            "扫描完成",
            "%s：新注册 %d 个系统环境（%d 个已存在被跳过）。"
            % (TOOL_NAMES.get(tool, tool), added, skipped),
        )

    def _scan_system_failed(self, exc):
        """主线程：扫描失败提示并恢复按钮。"""
        self.buttons["扫描系统环境"].setEnabled(True)
        self.win.refresh_status()
        notify.error(self.win, "扫描失败", str(exc))

    # ------------------------------------------------------------------ #
    # 卸载版本
    # ------------------------------------------------------------------ #

    def _uninstall_version(self):
        """卸载选中的已安装版本，并清理服务/进程/目录/缓存等残留。

        卸载前先扫描残留并向用户展示将被清理的内容；来源为 ``system`` 的
        记录只移除 DevBox 登记，绝不删除系统安装目录或系统服务。
        """
        win = self.win
        ver = self.selected_ver()
        if not ver:
            notify.info(win, "提示", "请先在列表中选择要卸载的版本。")
            return

        name = TOOL_NAMES.get(win.tool, win.tool)
        items, is_system = uninstall.scan_residuals(win.box, win.tool, ver)
        if is_system:
            prompt = (
                "确定从 DevBox 移除 %s %s 的记录吗？\n"
                "该版本来自系统安装，仅移除 DevBox 记录，不会删除系统安装目录或系统服务。"
                % (name, ver)
            )
        else:
            lines = ["确定卸载 %s %s 吗？将一并清理以下残留：" % (name, ver)]
            if items:
                lines += ["  · %s：%s" % (k, v) for k, v in items]
            else:
                lines.append("  · 版本登记")
            lines.append("此操作不可恢复。")
            prompt = "\n".join(lines)
        # 危险操作：确认框的默认焦点落在「否」，降低误操作概率
        if not notify.confirm(win, "确认卸载", prompt, danger=True):
            return

        tool = win.tool
        self.buttons["扫描系统环境"].setEnabled(False)
        win.status_set("正在卸载 %s %s ..." % (name, ver))
        start_worker(self._uninstall_worker, tool, ver)

    def _uninstall_worker(self, tool, ver):
        """子线程：执行卸载，过程文本经 ``post`` 回主线程状态栏。"""

        def log_cb(text):
            self.win.post(self.win.status_set, str(text))

        try:
            result = uninstall.uninstall(self.win.box, tool, ver, log_cb)
        except Exception as exc:  # noqa: BLE001
            result = {"ok": False, "message": "卸载失败：%s" % exc, "was_current": False}
        self.win.post(self._uninstall_done, tool, ver, result)

    def _uninstall_done(self, tool, ver, result):
        """主线程：卸载完成后重写 shim（若卸的是激活版本）、刷新并汇报。"""
        win = self.win
        self.buttons["扫描系统环境"].setEnabled(True)
        if result.get("was_current"):
            try:
                write_shims(win.box)
                sync_homes(win.box)
            except Exception:  # noqa: BLE001
                pass
        win.refresh_installed()
        win.refresh_status()
        if result.get("ok"):
            notify.info(win, "卸载完成", result.get("message", ""))
        else:
            notify.error(win, "卸载失败", result.get("message", ""))
