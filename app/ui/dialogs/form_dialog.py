"""通用表单对话框（替代旧 Tk ``_FormDialog``）。

- ``fields`` 为 ``(key, label, kind[, default])`` 列表，``kind`` 取
  ``"text"`` 或 ``"password"``（密码框默认掩码，带「显示」勾选切换）；
- 构造后调用方执行 ``exec()`` 阻塞（模态），``result`` 为
  ``{key: value}``（点确定）或 ``None``（取消 / Esc / 关闭）；
- 回车 = 确定、Esc = 取消（QDialog 内建）；首个输入框自动获得焦点；
- 表单校验一律留在调用方（与旧实现一致），本类只负责收集输入。
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QVBoxLayout,
)


class FormDialog(QDialog):
    """密码/表单输入对话框：密码可见切换、统一尺寸、回车确认。"""

    def __init__(self, parent, title, fields, ok_text="确定"):
        super().__init__(parent)
        self.result = None
        self._edits = {}

        self.setWindowTitle(title)
        self.setModal(True)
        # 自适应宽度：按最长标签计算，避免长中文标签被裁剪（上限 560）
        fm = self.fontMetrics()
        label_w = max(
            (fm.horizontalAdvance(str(spec[1])) for spec in fields), default=80
        )
        has_pwd = any(spec[2] == "password" for spec in fields)
        width = 36 + 10 + label_w + 200 + (70 if has_pwd else 0)
        self.setFixedWidth(max(380, min(560, width)))

        body = QVBoxLayout(self)
        body.setContentsMargins(18, 16, 18, 8)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(6)
        body.addLayout(form)

        for spec in fields:
            key, label, kind = spec[0], spec[1], spec[2]
            default = spec[3] if len(spec) > 3 else ""
            edit = QLineEdit(str(default))
            edit.setMinimumWidth(200)
            self._edits[key] = edit
            if kind == "password":
                edit.setEchoMode(QLineEdit.Password)
                box = QCheckBox("显示")
                box.toggled.connect(
                    lambda on, e=edit: e.setEchoMode(
                        QLineEdit.Normal if on else QLineEdit.Password
                    )
                )
                # 输入框 + 右侧「显示」勾选：水平布局保证勾选框在输入框右边垂直居中
                row = QHBoxLayout()
                row.setSpacing(6)
                row.addWidget(edit, 1)
                row.addWidget(box)
                form.addRow(label, row)
            else:
                form.addRow(label, edit)

        btns = QDialogButtonBox()
        cancel = btns.addButton("取消", QDialogButtonBox.RejectRole)
        ok = btns.addButton(ok_text, QDialogButtonBox.AcceptRole)
        ok.setProperty("class", "primary")
        btns.accepted.connect(self._ok)
        btns.rejected.connect(self._cancel)
        body.addWidget(btns)
        self._ok_btn = ok
        self._cancel_btn = cancel

        # 回车确认：确定按钮设为默认；首个输入框聚焦
        ok.setDefault(True)
        first = next(iter(self._edits.values()), None)
        if first is not None:
            first.setFocus()

    def _ok(self):
        """收集全部字段值并接受（result 为 dict）。"""
        self.result = {k: e.text() for k, e in self._edits.items()}
        self.accept()

    def _cancel(self):
        """取消并关闭（result 保持 None）。"""
        self.result = None
        self.reject()


def ask_text(parent, title, label, initial=""):
    """单行文本输入（对应旧 ``simpledialog.askstring``）。

    返回去除首尾空白后的文本；点取消或输入为空时返回 ``None``
    （与旧实现「空串视为取消」的调用方判断保持一致）。
    """
    dlg = FormDialog(parent, title, [("value", label, "text", initial)])
    dlg.exec()
    if dlg.result is None:
        return None
    value = str(dlg.result.get("value") or "").strip()
    return value or None


def ask_int(parent, title, label, initial, minvalue=1):
    """正整数输入（对应旧 ``simpledialog.askinteger``）。

    返回整数；点取消、非数字或小于 ``minvalue`` 时返回 ``None``，
    由调用方按「取消」处理（与旧实现一致，不额外弹错）。
    """
    dlg = FormDialog(parent, title, [("value", label, "text", str(initial))])
    dlg.exec()
    if dlg.result is None:
        return None
    raw = str(dlg.result.get("value") or "").strip()
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value >= minvalue else None
