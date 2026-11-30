"""临时密码展示对话框（替代旧 Tk ``_TempPasswordDialog``）。

展示初始化生成的 root 临时密码：默认明文可选中、可隐藏、一键复制到剪贴板。
Qt 中文本直接存于 QLineEdit（控件自身由父对话框持有，无旧 Tk StringVar
被 GC 回收导致清空的问题，历史回归风险点不再存在）。
"""

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)


class TempPasswordDialog(QDialog):
    """展示初始化生成的临时密码：明文可选中、可隐藏、可复制。"""

    def __init__(self, parent, password):
        super().__init__(parent)
        self._pwd = str(password or "")
        self.setWindowTitle("临时密码")
        self.setModal(True)
        self.setFixedWidth(400)

        body = QVBoxLayout(self)
        body.setContentsMargins(18, 16, 18, 12)

        label = QLabel("root@localhost 临时密码（首次登录后请修改）：")
        label.setProperty("class", "cardtitle")
        body.addWidget(label)

        row = QHBoxLayout()
        self.edit = QLineEdit(self._pwd)   # 保留属性引用，供测试与后续读取
        self.edit.setReadOnly(False)       # 允许选中复制
        row.addWidget(self.edit, 1)

        self.show_check = QCheckBox("显示")
        self.show_check.setChecked(True)
        self.show_check.toggled.connect(
            lambda on: self.edit.setEchoMode(
                QLineEdit.Normal if on else QLineEdit.Password
            )
        )
        row.addWidget(self.show_check)

        copy_btn = QPushButton("复制")
        copy_btn.setProperty("class", "primary")
        copy_btn.clicked.connect(self._copy)
        row.addWidget(copy_btn)
        body.addLayout(row)

        self.status = QLabel("")
        self.status.setProperty("class", "sub")
        body.addWidget(self.status)

        self.edit.setFocus()
        self.edit.selectAll()

    def _copy(self):
        """把密码复制到系统剪贴板并给出状态反馈。"""
        try:
            from PySide6.QtWidgets import QApplication

            QApplication.clipboard().setText(self._pwd)
            self.status.setText("已复制到剪贴板")
        except Exception:  # noqa: BLE001 - 剪贴板不可用时静默（与旧实现一致）
            pass
