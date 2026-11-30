"""新 UI 线程桥：子线程回调 → 主线程执行（替代旧 ``_post``/``root.after``）。

约定（与旧 Tk 实现等价）：
- 耗时操作（服务管理 subprocess、网络下载、扫描）放守护子线程执行；
- 子线程绝不直接触碰控件，一律经 ``PostBridge.post`` 投递回主线程；
- 投递通过 Qt 信号的 QueuedConnection 完成：``emit`` 发生在子线程，
  槽在信号接收者（主线程创建）的线程中被执行。
"""

import threading

from PySide6.QtCore import QObject, Qt, Signal, Slot


class PostBridge(QObject):
    """把回调从子线程投递到主线程执行；窗口销毁后静默忽略。"""

    _invoke = Signal(object, object)  # (callable, args 元组)

    def __init__(self, parent=None):
        super().__init__(parent)
        # 显式 QueuedConnection：无论 emit 来自哪个线程都排入主线程事件队列
        self._invoke.connect(self._run, Qt.ConnectionType.QueuedConnection)

    @Slot(object, object)
    def _run(self, func, args):
        func(*args)

    def post(self, func, *args):
        """线程安全：把 ``func(*args)`` 排入主线程执行（等价旧 ``_post``）。"""
        try:
            self._invoke.emit(func, tuple(args))
        except RuntimeError:
            # Qt 对象已被销毁（窗口关闭）：静默忽略，与旧 TclError 兜底一致
            pass


def start_worker(target, *args):
    """启动守护子线程执行 ``target(*args)``（耗时操作统一入口）。"""
    threading.Thread(target=target, args=args, daemon=True).start()
