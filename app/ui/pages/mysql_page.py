# -*- coding: utf-8 -*-
"""「MySQL 服务」页面（对应旧 Tk ``_build_mysql_tab`` 及全部服务动作）。

功能 1:1 迁移：状态展示（服务名/端口/数据目录/状态/临时密码）、子线程查询
服务状态并回填（校验工具与选中项未变）、10 个动作、busy 期间按钮禁用、
结果回填临时密码与弹窗反馈、切换版本后的停旧启新。
"""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from app import mysqlsvc
from app.ui.dialogs import FormDialog, TempPasswordDialog, notify
from app.ui.widgets import make_button, make_label
from app.ui.workers import start_worker

#: 每行动作按钮的最大列数（小分辨率下自动换行，避免按钮被裁剪）
MAX_COLUMNS = 4


class MysqlPage(QWidget):
    """MySQL 服务端实例管理。"""

    #: 第一组动作：实例与服务生命周期
    SERVICE_SPECS = [
        ("初始化实例", "initialize", ""),
        ("安装服务", "install_service", ""),
        ("启动", "start_service", ""),
        ("停止", "stop_service", ""),
        ("卸载服务", "uninstall_service", "danger"),
        ("刷新状态", "refresh", ""),
        ("查看临时密码", "show_password", ""),
    ]
    #: 第二组动作：密码与用户管理
    ACCOUNT_SPECS = [
        ("修改root密码", "change_pwd", ""),
        ("重置root密码", "reset_pwd", ""),
        ("创建用户", "create_user", ""),
    ]

    def __init__(self, window):
        super().__init__()
        self.win = window
        self.buttons = {}  # 文案 -> 按钮，供交互测试定位
        self._busy = False
        self._user_picked = False  # 用户是否手动选过管理版本（否则自动关联运行中版本）
        self._detect_seq = 0  # 运行中版本探测的代数，丢弃过期结果
        self._build()

    # ------------------------------------------------------------------ #
    # 界面搭建
    # ------------------------------------------------------------------ #

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        # 警告提示条：警告浅底 + 深黄文字
        warn = make_label(
            "服务操作需要管理员权限；管理版本默认自动关联运行中的实例，可用下拉框切换。",
            "warn",
        )
        warn.setWordWrap(True)
        root.addWidget(warn)

        # 管理版本下拉框：独立于左侧列表选择，进入页面自动关联运行中版本
        ver_row = QHBoxLayout()
        ver_row.setSpacing(6)
        ver_row.addWidget(make_label("管理版本："))
        self.ver_combo = QComboBox()
        self.ver_combo.setMinimumWidth(160)
        self.ver_combo.currentIndexChanged.connect(self._on_ver_changed)
        ver_row.addWidget(self.ver_combo)
        ver_row.addStretch(1)
        root.addLayout(ver_row)

        # 状态区：标签列定宽右对齐，与设置页/Redis 页保持一致
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(6)
        root.addLayout(form)

        self.value_labels = {}
        for key, text in (
            ("name", "服务名："),
            ("port", "端口："),
            ("datadir", "数据目录："),
            ("state", "服务状态："),
            ("password", "临时密码："),
        ):
            value = make_label("-")
            value.setWordWrap(True)
            self.value_labels[key] = value
            form.addRow(text, value)

        root.addLayout(self._make_button_grid(self.SERVICE_SPECS))
        root.addLayout(self._make_button_grid(self.ACCOUNT_SPECS))

        self.log = make_label("", "sub")
        self.log.setWordWrap(True)
        root.addWidget(self.log)
        root.addStretch(1)

    def _make_button_grid(self, specs):
        """按固定列数排布一组动作按钮（小分辨率下自动换行）。"""
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        for i, (text, _slot, variant) in enumerate(specs):
            row, column = divmod(i, MAX_COLUMNS)
            slot = getattr(self, "_action_%s" % _slot)
            btn = make_button(text, slot, variant, self.buttons)
            grid.addWidget(btn, row, column)
        for column in range(MAX_COLUMNS):
            grid.setColumnStretch(column, 1)
        return grid

    # ------------------------------------------------------------------ #
    # 刷新
    # ------------------------------------------------------------------ #

    def refresh(self):
        """刷新版本下拉框、实例显示与控件状态。"""
        win = self.win
        enabled = win.tool == "mysql" and not self._busy
        for button in self.buttons.values():
            button.setEnabled(enabled)

        # 重建下拉框：保留用户手动选择，否则回退当前版本/首个已安装版本
        vers = [str(r.get("ver", "")) for r in win.box.installed_list("mysql")]
        prev_text = self.ver_combo.currentText()
        self.ver_combo.blockSignals(True)
        try:
            self.ver_combo.clear()
            self.ver_combo.addItems(vers)
            if self._user_picked and prev_text in vers:
                target = prev_text
            else:
                current = win.box.current("mysql")
                target = str(current) if current in vers else (vers[0] if vers else "")
            if target:
                self.ver_combo.setCurrentText(target)
        finally:
            self.ver_combo.blockSignals(False)
        self.ver_combo.setEnabled(enabled and bool(vers))

        if win.tool != "mysql":
            self.set_display("-", "-", "-", "-", "-")
            self.log.setText("请先在左侧选中 MySQL。")
            return
        if not vers:
            self.set_display("-", "-", "-", "-", "-")
            self.log.setText("暂无已安装的 MySQL 版本，请先下载或导入。")
            return

        # 成功路径清空旧提示，避免切换工具后残留「请先在左侧选中…」
        self.log.setText("")
        self._show_ver(self.current_ver())
        # 未手动选择时：子线程探测运行中的服务版本并自动关联
        if not self._user_picked:
            self._detect_seq += 1
            start_worker(self._detect_running_worker, vers, self._detect_seq)

    def current_ver(self):
        """返回本页当前管理的版本（下拉框选中值）；空列表返回 ``None``。"""
        return self.ver_combo.currentText() or None

    def on_shown(self):
        """进入页签时：清除手动选择标记，重新自动关联运行中版本。"""
        self._user_picked = False
        self.refresh()

    def reset_auto_pick(self):
        """切换工具时重置自动关联标记（下次进入重新探测运行中版本）。"""
        self._user_picked = False

    def _on_ver_changed(self, _index):
        """手动切换管理版本：仅切换本页操作的实例，不影响客户端当前版本。"""
        self._user_picked = True
        ver = self.current_ver()
        if ver and not self._busy:
            self._show_ver(ver)

    def _show_ver(self, ver):
        """回填指定版本的实例信息，并子线程查询服务状态。"""
        win = self.win
        name = mysqlsvc.service_name(ver)
        try:
            port = str(mysqlsvc.instance_port(win.box, ver))
        except Exception:  # noqa: BLE001
            port = "-"
        record = win.box.find_installed("mysql", ver) or {}
        root = record.get("path", "")
        datadir = str(Path(root) / "data") if root else "-"
        self.set_display(name, port, datadir, "查询中...", "-")

        # sc query 可能较慢，放到子线程执行，结果回主线程显示
        start_worker(self._query_status_worker, ver)

    def _detect_running_worker(self, vers, seq):
        """子线程：按序查找运行中的服务版本，供下拉框自动关联。"""
        running = None
        for v in vers:
            try:
                if mysqlsvc.service_status(self.win.box, v) == "运行中":
                    running = v
                    break
            except Exception:  # noqa: BLE001
                continue
        self.win.post(self._apply_running, seq, running)

    def _apply_running(self, seq, running):
        """主线程：用户未手动选择时把下拉框自动关联到运行中版本。"""
        if seq != self._detect_seq or self._user_picked or self._busy:
            return
        if self.win.tool != "mysql" or not running:
            return
        if running != self.current_ver():
            self.ver_combo.blockSignals(True)
            self.ver_combo.setCurrentText(running)
            self.ver_combo.blockSignals(False)
            self._show_ver(running)

    def set_display(self, name, port, datadir, state, password):
        """一次性设置本页各显示值。"""
        self.value_labels["name"].setText(name)
        self.value_labels["port"].setText(port)
        self.value_labels["datadir"].setText(datadir)
        self.value_labels["state"].setText(state)
        self.value_labels["password"].setText(password)

    def _query_status_worker(self, ver):
        """子线程：查询服务状态。"""
        try:
            status = mysqlsvc.service_status(self.win.box, ver)
        except Exception:  # noqa: BLE001
            status = "未知"
        self.win.post(self._apply_status, ver, status)

    def _apply_status(self, ver, status):
        """主线程：回填服务状态（校验工具与管理版本未被切换）。"""
        if self.win.tool != "mysql":
            return
        if self.current_ver() != ver:
            return
        self.value_labels["state"].setText(status)

    # ------------------------------------------------------------------ #
    # 动作执行骨架
    # ------------------------------------------------------------------ #

    def get_ver(self):
        """获取当前应操作的 MySQL 版本；不可用时弹窗提示并返回 ``None``。"""
        win = self.win
        if win.tool != "mysql":
            notify.info(win, "提示", "请先在左侧选中 MySQL。")
            return None
        ver = self.current_ver()
        if not ver or not win.box.find_installed("mysql", ver):
            notify.info(win, "提示", "暂无已安装的 MySQL 版本，请先下载或导入。")
            return None
        return ver

    def run(self, action):
        """在主线程取版本后，把耗时操作放入子线程执行。"""
        ver = self.get_ver()
        if not ver:
            return
        self._busy = True
        self.refresh()
        self.log.setText("操作进行中...")
        start_worker(self._worker, action, ver)

    def _worker(self, action, ver):
        """子线程：执行 mysqlsvc 中的动作函数，过程文本经 ``post`` 回主线程。"""

        def log_cb(text):
            self.win.post(self.log.setText, str(text))

        try:
            result = action(self.win.box, ver, log_cb)
        except Exception as exc:  # noqa: BLE001
            result = {"ok": False, "message": "操作失败：%s" % exc}
        self.win.post(self._done, ver, result)

    def _done(self, ver, result):
        """主线程：展示结果、恢复控件并刷新显示。"""
        self._busy = False
        self.refresh()

        message = result.get("message", "")
        self.log.setText(message)

        password = result.get("password")
        if password:
            self.value_labels["password"].setText(str(password))

        if result.get("ok"):
            notify.info(self.win, "MySQL 服务", message)
        else:
            notify.error(self.win, "MySQL 服务", message)

    def restart_on_switch(self, old_ver, new_ver):
        """切换 MySQL 版本后：停旧服务、清理残留进程、启动新服务（后台执行）。"""
        self._user_picked = False
        self._busy = True
        self.refresh()
        self.log.setText("切换 MySQL 版本：正在停止旧实例并启动新实例...")

        def worker():
            def log_cb(text):
                self.win.post(self.log.setText, str(text))

            try:
                result = mysqlsvc.switch_active(self.win.box, old_ver, new_ver, log_cb)
            except Exception as exc:  # noqa: BLE001
                result = {"ok": False, "message": "切换 MySQL 服务失败：%s" % exc}
            self.win.post(self._done, new_ver, result)

        start_worker(worker)

    # ------------------------------------------------------------------ #
    # 具体动作
    # ------------------------------------------------------------------ #

    def _action_initialize(self):
        """初始化实例。"""
        self.run(mysqlsvc.initialize)

    def _action_install_service(self):
        """安装 Windows 服务。"""
        self.run(mysqlsvc.install_service)

    def _action_start_service(self):
        """启动服务。"""
        self.run(mysqlsvc.start_service)

    def _action_stop_service(self):
        """停止服务。"""
        self.run(mysqlsvc.stop_service)

    def _action_uninstall_service(self):
        """卸载 Windows 服务。"""
        self.run(mysqlsvc.uninstall_service)

    def _action_refresh(self):
        """刷新本页显示与服务状态。"""
        self.refresh()

    def _action_show_password(self):
        """从错误日志读取并展示临时密码：专用窗口，可一键复制。"""
        ver = self.get_ver()
        if not ver:
            return
        password = mysqlsvc.read_temp_password(self.win.box, ver)
        if password:
            self.value_labels["password"].setText(password)
            TempPasswordDialog(self.win, password).exec()
        else:
            self.value_labels["password"].setText("未找到")
            notify.info(self.win, "临时密码", "未在错误日志中找到临时密码。")

    def _action_change_pwd(self):
        """修改 root 密码（需知道当前密码且服务已启动）：单对话框，密码可切换显示。"""
        ver = self.get_ver()
        if not ver:
            return
        dlg = FormDialog(self.win, "修改 root 密码", [
            ("old", "当前 root 密码：", "password"),
            ("new", "新 root 密码：", "password"),
            ("confirm", "确认新密码：", "password"),
        ])
        dlg.exec()
        if dlg.result is None:
            return
        new = dlg.result["new"] or ""
        if not new:
            notify.error(self.win, "错误", "新密码不能为空。")
            return
        if new != dlg.result["confirm"]:
            notify.error(self.win, "错误", "两次输入的新密码不一致。")
            return
        old = dlg.result["old"] or ""
        self.run(lambda b, v, cb: mysqlsvc.set_root_password(b, v, new, old, cb))

    def _action_reset_pwd(self):
        """重置 root 密码（无需旧密码，会短暂重启服务）：单对话框，密码可切换显示。"""
        ver = self.get_ver()
        if not ver:
            return
        # 中断现有连接的破坏性操作：默认焦点落在「否」，降低误操作概率
        if not notify.confirm(
            self.win,
            "重置 root 密码",
            "重置会临时停止并重启该版本的 MySQL 服务（会中断现有连接）。确定继续？",
            danger=True,
        ):
            return
        dlg = FormDialog(self.win, "重置 root 密码", [
            ("new", "新 root 密码：", "password"),
            ("confirm", "确认新密码：", "password"),
        ])
        dlg.exec()
        if dlg.result is None:
            return
        new = dlg.result["new"] or ""
        if not new:
            notify.error(self.win, "错误", "新密码不能为空。")
            return
        if new != dlg.result["confirm"]:
            notify.error(self.win, "错误", "两次输入的新密码不一致。")
            return
        self.run(lambda b, v, cb: mysqlsvc.reset_root_password(b, v, new, cb))

    def _action_create_user(self):
        """创建数据库用户（可选授权某个库）：单对话框一次输入，密码可切换显示。"""
        ver = self.get_ver()
        if not ver:
            return
        dlg = FormDialog(self.win, "创建用户", [
            ("user", "用户名：", "text"),
            ("host", "主机：", "text", "localhost"),
            ("pwd", "用户密码：", "password"),
            ("grant", "授权数据库名（可留空）：", "text"),
            ("root_pwd", "root 密码（用于连接执行创建）：", "password"),
        ])
        dlg.exec()
        if dlg.result is None:
            return
        user_v = (dlg.result["user"] or "").strip()
        if not user_v:
            notify.error(self.win, "错误", "用户名不能为空。")
            return
        host_v = (dlg.result["host"] or "localhost").strip()
        pwd = dlg.result["pwd"] or ""
        grant_v = (dlg.result["grant"] or "").strip()
        root_pwd = dlg.result["root_pwd"] or ""
        self.run(
            lambda b, v, cb: mysqlsvc.create_user(
                b, v, user_v, host_v, pwd, grant_v, root_pwd, cb
            )
        )
