"""统一反馈弹窗封装（替代旧 Tk messagebox 系列）。

所有页面/对话框一律通过本模块的 ``info/error/warn/confirm`` 发起反馈：
- 按钮文案固定为中文（Qt 静态 ``QMessageBox.information`` 等在无 Qt 翻译器
  时会显示英文 OK/Yes/No，这里统一自定义按钮，保证中文界面一致）；
- ``parent`` 必须是主线程中的窗口控件；
- 集中封装便于单元测试时统一 monkeypatch（各页面经 ``notify.xxx`` 调用）。
"""

from PySide6.QtWidgets import QMessageBox


def _show(parent, icon, title, text, ok_text="确定"):
    """弹出带单个中文按钮的模态消息框；调用方须在主线程执行。"""
    box = QMessageBox(icon, title, text, QMessageBox.NoButton, parent)
    box.addButton(ok_text, QMessageBox.AcceptRole)
    box.exec()
    return box


def info(parent, title, text):
    """信息提示（对应旧 messagebox.showinfo）。"""
    return _show(parent, QMessageBox.Information, title, text)


def error(parent, title, text):
    """错误提示（对应旧 messagebox.showerror）。"""
    return _show(parent, QMessageBox.Critical, title, text)


def warn(parent, title, text):
    """警告提示（对应旧 messagebox.showwarning）。"""
    return _show(parent, QMessageBox.Warning, title, text)


def confirm(parent, title, text, danger=False):
    """二选一确认（对应旧 messagebox.askyesno），返回是否点「是」。

    默认按钮为「是」，与旧 Tk 行为一致；``danger=True`` 时「是」用红色
    危险样式强调，降低误操作概率。
    """
    box = QMessageBox(QMessageBox.Question, title, text, QMessageBox.NoButton, parent)
    yes = box.addButton("是", QMessageBox.YesRole)
    no = box.addButton("否", QMessageBox.NoRole)
    if danger:
        yes.setProperty("class", "danger")
        yes.style().unpolish(yes)
        yes.style().polish(yes)
    box.setDefaultButton(no if danger else yes)
    box.exec()
    return box.clickedButton() is yes
