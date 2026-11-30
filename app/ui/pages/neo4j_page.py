# -*- coding: utf-8 -*-
"""「Neo4j 服务」页面：JVM 依赖校验、实例初始化、服务管理与密码/数据库操作。

与 MySQL / Redis 服务页保持同一套交互骨架（管理版本下拉 + 状态区 + SPEC 表驱动
按钮 + 子线程执行 + 结果回填），另外把 Neo4j 的三条特有能力做成显式入口：

- **JDK 依赖**：展示版本要求的 Java 主版本、当前 JDK 与兼容性结论；
  「同步 JDK 到服务」对应官方 ``windows-service update``（更换 JDK 后必须执行）。
- **初始化 / 密码**：首次启动前预设初始密码、已知旧密码时修改、忘记密码时按
  官方恢复流程重置。默认用户固定为 ``neo4j``。
- **建库**：社区版只允许一个 standard database，按钮在社区版下给出官方说明，
  企业版才执行 ``CREATE DATABASE``。
"""

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from app import deps, neo4jsvc
from app.providers import PROVIDERS
from app.ui.dialogs import FormDialog, notify
from app.ui.widgets import make_button, make_label
from app.ui.workers import start_worker

#: 每行动作按钮的最大列数（与 MySQL / Redis 服务页一致）
MAX_COLUMNS = 4


class Neo4jPage(QWidget):
    """Neo4j 服务端实例与依赖管理。"""

    SERVICE_SPECS = [
        ("初始化并设初始密码", "initialize", "primary"),
        ("安装服务", "install_service", ""),
        ("启动", "start_service", ""),
        ("停止", "stop_service", ""),
        ("重启", "restart_service", ""),
        ("卸载服务", "uninstall_service", "danger"),
        ("同步 JDK 到服务", "update_service", ""),
        ("刷新状态", "refresh_status", ""),
        ("检查 JDK 依赖", "check_jdk", ""),
    ]
    ACCOUNT_SPECS = [
        ("修改密码", "change_pwd", ""),
        ("重置密码", "reset_pwd", "danger"),
        ("创建数据库", "create_db", ""),
        ("查看数据库", "list_db", ""),
        ("打开浏览器", "open_browser", ""),
    ]

    def __init__(self, window):
        super().__init__()
        self.win = window
        self.buttons = {}  # 文案 -> 按钮，供交互测试定位
        self._busy = False
        self._user_picked = False
        self._build()

    # ------------------------------------------------------------------ #
    # 界面搭建
    # ------------------------------------------------------------------ #

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        warn = make_label(
            "Neo4j 是 Java 应用，运行前必须有兼容的 JDK（左侧 Java 设为当前）；"
            "官方 Windows 服务名固定为 neo4j，同一时间只能有一个版本注册服务。"
            "社区版仅能使用默认的 neo4j 数据库。",
            "warn",
        )
        warn.setWordWrap(True)
        root.addWidget(warn)

        ver_row = QHBoxLayout()
        ver_row.setSpacing(6)
        ver_row.addWidget(make_label("管理版本："))
        self.ver_combo = QComboBox()
        self.ver_combo.setMinimumWidth(190)
        self.ver_combo.currentIndexChanged.connect(self._on_ver_changed)
        ver_row.addWidget(self.ver_combo)
        ver_row.addStretch(1)
        root.addLayout(ver_row)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(6)
        root.addLayout(form)

        self.value_labels = {}
        for key, text in (
            ("edition", "版本类型："),
            ("required", "所需 JDK："),
            ("current", "当前 JDK："),
            ("compat", "依赖校验："),
            ("state", "服务状态："),
            ("bolt", "Bolt 端口："),
            ("http", "HTTP 端口："),
            ("user", "默认用户："),
            ("instance", "实例目录："),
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
        """按固定列数排布一组动作按钮。"""
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        for i, (text, slot_name, variant) in enumerate(specs):
            row, column = divmod(i, MAX_COLUMNS)
            slot = getattr(self, "_action_%s" % slot_name)
            btn = make_button(text, slot, variant, self.buttons)
            grid.addWidget(btn, row, column)
        for column in range(MAX_COLUMNS):
            grid.setColumnStretch(column, 1)
        return grid

    # ------------------------------------------------------------------ #
    # 刷新
    # ------------------------------------------------------------------ #

    def refresh(self):
        """刷新版本下拉框、JDK 依赖信息与控件状态。

        状态查询（``neo4j status`` / ``sc query``）需启动子进程，只在用户进入
        页签或点「刷新状态」时执行，避免每次切换左侧工具都触发外部命令。
        """
        win = self.win
        enabled = win.tool == "neo4j" and not self._busy
        for button in self.buttons.values():
            button.setEnabled(enabled)

        vers = [str(r.get("ver", "")) for r in win.box.installed_list("neo4j")]
        prev_text = self.ver_combo.currentText()
        self.ver_combo.blockSignals(True)
        try:
            self.ver_combo.clear()
            self.ver_combo.addItems(vers)
            if self._user_picked and prev_text in vers:
                target = prev_text
            else:
                current = win.box.current("neo4j")
                target = str(current) if current in vers else (vers[0] if vers else "")
            if target:
                self.ver_combo.setCurrentText(target)
        finally:
            self.ver_combo.blockSignals(False)
        self.ver_combo.setEnabled(enabled and bool(vers))

        if win.tool != "neo4j":
            self._clear_display()
            self.log.setText("请先在左侧选中 Neo4j。")
            return
        if not vers:
            self._clear_display()
            self.log.setText("暂无已安装的 Neo4j 版本，请先下载或导入本地 zip。")
            return
        self.log.setText("")
        self._show_ver(self.current_ver())

    def _clear_display(self):
        for label in self.value_labels.values():
            label.setText("-")

    def set_display(self, **values):
        """一次性设置本页各显示值（未给出的键保持不变）。"""
        for key, text in values.items():
            if key in self.value_labels:
                self.value_labels[key].setText(str(text))

    def current_ver(self):
        """返回本页当前管理的版本；空列表返回 None。"""
        return self.ver_combo.currentText() or None

    def on_shown(self):
        """进入页签时查询一次服务状态（子线程，不阻塞界面）。"""
        self._user_picked = False
        self.refresh()
        ver = self.current_ver()
        if ver and self.win.tool == "neo4j":
            start_worker(self._query_status_worker, ver)

    def reset_auto_pick(self):
        """切换工具时重置自动关联标记。"""
        self._user_picked = False

    def _on_ver_changed(self, _index):
        """手动切换管理版本：只影响本页操作目标，不改客户端当前版本。"""
        self._user_picked = True
        ver = self.current_ver()
        if ver and not self._busy:
            self._show_ver(ver)

    def _show_ver(self, ver):
        """回填该版本的静态信息（含 JDK 依赖校验，纯本地计算）。"""
        box = self.win.box
        provider = PROVIDERS["neo4j"]
        req = deps.java_requirement("neo4j", ver)
        status = neo4jsvc.check_dependency(box, ver)
        record = box.find_installed("neo4j", ver) or {}

        edition_text = "企业版（支持多库）" if provider.edition(ver) == "enterprise" \
            else "社区版（仅默认 neo4j 库）"
        compat_text = {
            "ok": "兼容",
            "warn": "需人工确认",
            "error": "不兼容",
        }.get(status.get("level"), "未知")

        self.set_display(
            edition=edition_text,
            required=req.get("label", "-") if req else "-",
            current="%s（Java %s）" % (status.get("java_ver") or "未设置",
                                      status.get("java_major") or "?"),
            compat=compat_text,
            state="点击「刷新状态」查询",
            bolt=str(neo4jsvc.instance_port(box, ver)),
            http=str(neo4jsvc.http_port(box, ver)),
            user=neo4jsvc.DEFAULT_USER,
            instance=str(neo4jsvc.instance_dir(box, ver)) if record else "-",
        )
        if status.get("level") == "error":
            self.log.setText(status.get("message", ""))

    # ------------------------------------------------------------------ #
    # 状态查询与动作执行骨架
    # ------------------------------------------------------------------ #

    def _query_status_worker(self, ver):
        """子线程：查询服务状态。"""
        try:
            status = neo4jsvc.service_status(self.win.box, ver)
        except Exception as exc:  # noqa: BLE001
            status = "未知（%s）" % exc
        self.win.post(self._apply_status, ver, status)

    def _apply_status(self, ver, status):
        """主线程：回填服务状态（校验工具与管理版本未被切换）。"""
        if self.win.tool != "neo4j" or self.current_ver() != ver:
            return
        self.value_labels["state"].setText(status)

    def get_ver(self):
        """获取当前应操作的 Neo4j 版本；不可用时弹窗提示并返回 None。"""
        win = self.win
        if win.tool != "neo4j":
            notify.info(win, "提示", "请先在左侧选中 Neo4j。")
            return None
        ver = self.current_ver()
        if not ver or not win.box.find_installed("neo4j", ver):
            notify.info(win, "提示", "暂无已安装的 Neo4j 版本，请先下载或导入。")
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
        """子线程：执行 neo4jsvc 动作，过程文本经 post 回主线程。"""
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
        if result.get("level") == "info" and not result.get("ok"):
            # 例如社区版建库：属于能力限制说明，不是故障
            notify.info(self.win, "Neo4j 服务", message)
        elif result.get("ok"):
            notify.info(self.win, "Neo4j 服务", message)
        else:
            notify.error(self.win, "Neo4j 服务", message)

    def restart_on_switch(self, old_ver, new_ver):
        """切换当前版本：停旧卸旧 → 装新启新（官方服务名固定）。"""
        self._user_picked = False
        self._busy = True
        self.refresh()
        self.log.setText("切换 Neo4j 版本：正在停旧启新...")

        def worker():
            def log_cb(text):
                self.win.post(self.log.setText, str(text))

            try:
                result = neo4jsvc.switch_active(self.win.box, old_ver, new_ver, log_cb)
            except Exception as exc:  # noqa: BLE001
                result = {"ok": False, "message": "切换 Neo4j 服务失败：%s" % exc}
            self.win.post(self._done, new_ver, result)

        start_worker(worker)

    # ------------------------------------------------------------------ #
    # 具体动作
    # ------------------------------------------------------------------ #

    def _action_initialize(self):
        """首次启动前预设 neo4j 用户初始密码（官方 set-initial-password）。"""
        ver = self.get_ver()
        if not ver:
            return
        dlg = FormDialog(self.win, "初始化 Neo4j", [
            ("new", "初始密码（至少 8 位）：", "password"),
            ("confirm", "确认初始密码：", "password"),
        ])
        dlg.exec()
        if dlg.result is None:
            return
        pwd = dlg.result["new"] or ""
        if pwd != dlg.result["confirm"]:
            notify.error(self.win, "错误", "两次输入的密码不一致。")
            return
        err = neo4jsvc.validate_password(pwd)
        if err:
            notify.error(self.win, "错误", err)
            return
        self.run(lambda b, v, cb: neo4jsvc.initialize(b, v, pwd, cb))

    def _action_install_service(self):
        self.run(neo4jsvc.install_service)

    def _action_start_service(self):
        self.run(neo4jsvc.start_service)

    def _action_stop_service(self):
        self.run(neo4jsvc.stop_service)

    def _action_restart_service(self):
        self.run(neo4jsvc.restart_service)

    def _action_uninstall_service(self):
        self.run(neo4jsvc.uninstall_service)

    def _action_update_service(self):
        """更换 JDK 后把新 JVM 路径固化到服务并重启（官方 windows-service update）。"""
        self.run(neo4jsvc.update_service)

    def _action_refresh_status(self):
        """刷新本页显示并在子线程查询服务状态。"""
        self.refresh()
        ver = self.current_ver()
        if ver and self.win.tool == "neo4j":
            start_worker(self._query_status_worker, ver)

    def _action_check_jdk(self):
        """展示该 Neo4j 版本与当前 JDK 的官方兼容性结论。"""
        ver = self.get_ver()
        if not ver:
            return
        result = neo4jsvc.check_dependency(self.win.box, ver)
        self.log.setText(result.get("message", ""))
        if result.get("level") == "ok":
            notify.info(self.win, "JDK 依赖检查", result.get("message", ""))
        elif result.get("level") == "warn":
            notify.warn(self.win, "JDK 依赖检查", result.get("message", ""))
        else:
            notify.error(self.win, "JDK 依赖检查", result.get("message", ""))

    def _action_change_pwd(self):
        """已知旧密码：ALTER CURRENT USER SET PASSWORD FROM ... TO ..."""
        ver = self.get_ver()
        if not ver:
            return
        dlg = FormDialog(self.win, "修改 neo4j 密码", [
            ("old", "当前密码：", "password"),
            ("new", "新密码（至少 8 位）：", "password"),
            ("confirm", "确认新密码：", "password"),
        ])
        dlg.exec()
        if dlg.result is None:
            return
        old = dlg.result["old"] or ""
        new = dlg.result["new"] or ""
        if new != dlg.result["confirm"]:
            notify.error(self.win, "错误", "两次输入的新密码不一致。")
            return
        err = neo4jsvc.validate_password(new)
        if err:
            notify.error(self.win, "错误", err)
            return
        self.run(lambda b, v, cb: neo4jsvc.change_password(b, v, old, new, cb))

    def _action_reset_pwd(self):
        """忘记密码：按官方流程临时禁用认证、仅 localhost、还原配置。"""
        ver = self.get_ver()
        if not ver:
            return
        if not notify.confirm(
            self.win,
            "重置 neo4j 密码",
            "重置会临时停止服务、禁用认证（仅允许 localhost 连接）并在完成后还原配置与重启服务。\n"
            "该操作会中断现有连接，确定继续？",
            danger=True,
        ):
            return
        dlg = FormDialog(self.win, "重置 neo4j 密码", [
            ("new", "新密码（至少 8 位）：", "password"),
            ("confirm", "确认新密码：", "password"),
        ])
        dlg.exec()
        if dlg.result is None:
            return
        new = dlg.result["new"] or ""
        if new != dlg.result["confirm"]:
            notify.error(self.win, "错误", "两次输入的新密码不一致。")
            return
        err = neo4jsvc.validate_password(new)
        if err:
            notify.error(self.win, "错误", err)
            return
        self.run(lambda b, v, cb: neo4jsvc.reset_password(b, v, new, cb))

    def _action_create_db(self):
        """企业版 CREATE DATABASE；社区版给出官方限制说明。"""
        ver = self.get_ver()
        if not ver:
            return
        if neo4jsvc.edition(ver) == "community":
            notify.info(
                self.win,
                "社区版不支持建库",
                "按 Neo4j 官方手册，Community Edition 只能有 1 个 standard database"
                "（默认名为 neo4j），另有内置的 system 库。\n"
                "CREATE DATABASE 属于 Enterprise Edition 功能，请直接使用默认的 neo4j 库；"
                "如需多库请安装企业版（版本号带 -enterprise 后缀）。",
            )
            return
        dlg = FormDialog(self.win, "创建数据库", [
            ("name", "数据库名：", "text", "mydb"),
            ("pwd", "neo4j 用户密码：", "password"),
        ])
        dlg.exec()
        if dlg.result is None:
            return
        name = (dlg.result["name"] or "").strip()
        err = neo4jsvc.validate_db_name(name)
        if err:
            notify.error(self.win, "错误", err)
            return
        pwd = dlg.result["pwd"] or ""
        self.run(lambda b, v, cb: neo4jsvc.create_database(b, v, name, pwd, cb))

    def _action_list_db(self):
        """在 system 库执行 SHOW DATABASES。"""
        ver = self.get_ver()
        if not ver:
            return
        dlg = FormDialog(self.win, "查看数据库", [
            ("pwd", "neo4j 用户密码：", "password"),
        ])
        dlg.exec()
        if dlg.result is None:
            return
        pwd = dlg.result["pwd"] or ""
        self.run(lambda b, v, cb: neo4jsvc.list_databases(b, v, pwd, cb))

    def _action_open_browser(self):
        """用默认浏览器打开该版本的 Neo4j Browser。"""
        ver = self.get_ver()
        if not ver:
            return
        url = neo4jsvc.browser_url(self.win.box, ver)
        QDesktopServices.openUrl(QUrl(url))
        self.log.setText("已打开 %s（连接用户固定为 neo4j）。" % url)
