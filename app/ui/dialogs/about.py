"""「关于」对话框（替代旧 ``App._show_about``）。"""

from app.ui.constants import (
    APP_AUTHOR,
    APP_COPYRIGHT,
    APP_LICENSE,
    APP_NAME,
    APP_VERSION,
)
from app.ui.dialogs import notify


def show_about(parent):
    """弹出「关于」：展示版本号、开发者与 MIT 许可/版权信息。"""
    notify.info(
        parent,
        "关于",
        "%s\n\n版本：%s\n开发者：%s\n许可证：%s\n%s\n\n"
        "数据目录：D:\\环境管理\\data\n本程序开源，欢迎在 MIT 许可下使用与分发。"
        % (APP_NAME, APP_VERSION, APP_AUTHOR, APP_LICENSE, APP_COPYRIGHT),
    )
