"""新 UI 通用小控件构造工具（仅展示层，无业务逻辑）。"""

from PySide6.QtWidgets import QLabel, QPushButton, QStyle, QStyledItemDelegate


class RowSelectDelegate(QStyledItemDelegate):
    """行选中委托：去掉单元格点状焦点框，整行选中视觉统一不割裂。"""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.state &= ~QStyle.State_HasFocus


def make_button(text, slot, variant="", registry=None):
    """构造统一风格的按钮并连接槽。

    - ``variant`` 取 ``""`` / ``"primary"`` / ``"danger"``（对应 QSS class）；
    - ``registry`` 传入页面的 ``{文案: 按钮}`` 字典时登记，便于交互测试
      按文案定位按钮、校验接线；
    - 返回按钮实例，调用方可继续设置 enabled/tooltip 等。
    """
    btn = QPushButton(text)
    if variant:
        btn.setProperty("class", variant)
    btn.clicked.connect(slot)
    if registry is not None:
        registry[text] = btn
    return btn


def make_label(text="", role=""):
    """构造标签；``role`` 为 ``title/subtitle/sub/hint/cardtitle`` 等样式角色。"""
    label = QLabel(text)
    if role:
        label.setProperty("class", role)
    return label
