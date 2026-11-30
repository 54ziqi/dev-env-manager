# DevBox UI 迁移指南（Tkinter → PySide6）

> 目标读者：需要在新 UI 上继续开发、排查问题或做功能对照的开发者。
> 迁移原则：**业务层零改动**，只重写表现层与交互接线；功能 1:1 对齐旧 Tk 实现。
>
> 📌 本文记录的是 **v1.0.2 那次 Tk → Qt 迁移的历史快照**（当时 7 个环境、5 个页签）。
> 后续新增 Neo4j 后，当前为 **8 个环境、6 个页签**，并新增了业务层的
> `app/deps.py`（环境依赖建模）与 `app/neo4jsvc.py`（Neo4j 服务管理）。
> 下文中「业务层零改动」「硬约束不改」仅适用于该次迁移，不代表后续功能开发限制。

---

## 1. 技术栈变更

| 项 | 旧实现 | 新实现 |
| --- | --- | --- |
| GUI 框架 | Tkinter（ttk，已达迭代上限） | **PySide6 6.12（Qt Widgets）** |
| 主窗口 | `tk.Tk` + `App` 类 | `QMainWindow` + `MainWindow` |
| 页面组织 | `ttk.Notebook` 五页签 | `QTabWidget` 五页签 |
| 左侧工具切换 | `tk.Listbox` + `<<ListboxSelect>>` | `QListWidget` + `currentRowChanged` |
| 样式 | `_apply_styles()` 逐控件配置 ttk style | **QSS 设计令牌**（`theme.build_qss`）整体套用 |
| 线程回主线程 | `_post()` / `root.after` | `PostBridge.post()`（Qt 信号 `QueuedConnection`） |
| 弹窗 | `tk.Toplevel`（`_FormDialog` 等） | `QDialog`/`QMessageBox`（`app/ui/dialogs/`） |
| 布局 | `pack`/`grid` 混用 + 部分绝对定位 | 全量布局管理器（VBox/HBox/Form/Grid/Splitter），响应式 |
| 事件 | 命令回调 / 虚拟事件 | Signal → Slot |

依赖：`requirements.txt` 移除对 Tk 的隐式依赖说明，新增 `PySide6>=6.6`。
打包：`DevBox.spec` 的 `hiddenimports` 改为 `PySide6.QtCore/QtGui/QtWidgets`，`excludes` 增加 `tkinter`。

---

## 2. 目录结构对照

```
旧：app/gui.py（单文件 2378 行，App 类 + 全部页面与对话框）

新：app/ui/
├── __init__.py            # run_gui(box) 入口 + NOTICE_ATTR（对 devbox.py 暴露）
├── constants.py           # 纯展示常量与工具函数（原 app/gui.py 顶部函数原样迁移）
├── theme.py               # 设计令牌（浅色/深色）+ build_qss/apply_theme
├── widgets.py             # make_button / make_label 统一控件构造（含按钮分级）
├── workers.py             # PostBridge 线程桥 + start_worker（替代 _post/root.after）
├── main_window.py         # MainWindow：头部/左右分栏/状态栏/工具切换/主题/关于
├── pages/
│   ├── installed_page.py  # 已安装版本
│   ├── download_page.py   # 下载新版本
│   ├── settings_page.py   # 设置
│   ├── mysql_page.py      # MySQL 服务
│   └── redis_page.py      # Redis 服务
└── dialogs/
    ├── notify.py          # info/warn/error 统一反馈弹窗
    ├── form_dialog.py     # FormDialog / ask_text / ask_int（通用表单）
    ├── temp_password.py   # TempPasswordDialog（显示切换 + 复制）
    └── about.py           # show_about
```

**入口**：`devbox.py` 由 `from app.gui import run_gui` 改为 `from app.ui import NOTICE_ATTR, run_gui`；
`_show_fatal_error` 从 Tk 弹窗改为 `QMessageBox`（Qt 不可用时回退打印）。
`app/gui.py` **已彻底删除**，仓库内不再有任何 `tkinter` 引用。

---

## 3. 类与方法迁移映射

### 3.1 窗口骨架

| 旧 `App.*`（Tk） | 新位置（PySide6） |
| --- | --- |
| `__init__` | `MainWindow.__init__` |
| `_build_ui` | `MainWindow._build_ui` |
| `_center_window` | `MainWindow._center_window`（基于 `screen.availableGeometry`，支持多屏/DPI） |
| `_apply_styles` / `_recolor_widgets` | `theme.build_qss` + `theme.apply_theme`（令牌化，无需逐控件刷色） |
| `apply_theme(name, persist)` | `MainWindow.apply_theme`（签名一致） |
| `_set_window_icon` | `MainWindow._build_ui` 内 `setWindowIcon` |
| `_on_tool_select` / `_select_tool` | `MainWindow._on_nav_select` / `_select_tool` |
| `_refresh_status` / 状态栏写入 | `MainWindow.refresh_status` / `status_set` |
| `_update_empty_hints` | `MainWindow.refresh_empty_hints` |
| `_post(func, *args)` | `MainWindow.post` → `workers.PostBridge.post` |
| `_show_about` | `MainWindow.show_about` → `dialogs.show_about` |
| `_check_maven_java_compat` | `MainWindow.check_maven_java_compat` |
| `run` / `run_gui` | `MainWindow.run` / `app.ui.run_gui` |

### 3.2 已安装版本页

| 旧 | 新（`InstalledPage`） |
| --- | --- |
| `_build_installed_tab` | `InstalledPage._build` |
| `_refresh_installed` | `InstalledPage.refresh` |
| `_on_installed_select` / `_on_quick_switch` | `InstalledPage.selection_changed` 信号 → `MainWindow._on_installed_select` |
| `_selected_tree_ver` | `InstalledPage.selected_ver` |
| `_select_tree_ver` | `InstalledPage.select_ver`（窗口层透传 `select_installed_ver`） |
| `_set_current` | `_set_current`（槽） |
| `_import_zip` / `_scan_system`(+worker/done/failed) | 同名槽 + `start_worker` |
| `_uninstall_version` / `_uninstall_done` | 同名槽（卸载登记仍由 `app.uninstall.uninstall` 负责） |

### 3.3 下载页

| 旧 | 新（`DownloadPage`） |
| --- | --- |
| `_build_download_tab` | `DownloadPage._build` |
| `_on_version_select` | `DownloadPage._on_version_select`（信号签名扩展为 `(current, previous)`） |
| `_refresh_versions` / `_load_versions` / `_versions_loaded` | 同名方法（子线程 + `post` 回填） |
| `_download` / `_download_worker` | `_download` / `_download_worker` |
| `_progress_cb` / `_update_progress` / `_reset_progress_bar` | `_progress_cb` / `_update_progress` / `_reset_progress_bar` |
| `_download_done` / `_download_failed` | 同名回调 |
| （切换工具时的手工清理） | `reset_for_tool_switch` + `refresh_empty_hint` |

### 3.4 设置页

| 旧 | 新（`SettingsPage`） |
| --- | --- |
| `_build_settings_tab` | `SettingsPage._build` |
| `_on_theme_change` | `_on_theme_change`（防递归：`_syncing_theme` 标志） |
| `_on_mirror_change` | `_on_mirror_change` |
| `_save_settings` | `_save_settings` |

### 3.5 MySQL / Redis 服务页

两页结构对称，新实现合并为统一的「状态区 + 按钮网格 + log」骨架：

| 旧（Tk） | 新 |
| --- | --- |
| `_build_mysql_tab` / `_build_redis_tab` | `MysqlPage._build` / `RedisPage._build` |
| `_refresh_mysql_tab` / `_refresh_redis_tab` | `MysqlPage.refresh` / `RedisPage.refresh` |
| `_set_mysql_display` / `_set_redis_display` | `set_display(...)` |
| `_mysql_get_ver` / `_redis_get_ver` | `get_ver()` |
| `_mysql_run` / `_mysql_worker` / `_mysql_done` | `run()` / `_worker()` / `_done()`（Redis 同构） |
| `_mysql_initialize/install/start/stop/uninstall/refresh/show_password/change_pwd/reset_pwd/create_user` | `_action_initialize` / `_action_install_service` / … （统一 `_action_<slot>` 命名，由 `SERVICE_SPECS`/`ACCOUNT_SPECS` 表驱动） |
| `_redis_install/start/stop/uninstall/refresh/set_mem/set_pwd` | `_action_*`（`SERVICE_SPECS`/`CONFIG_SPECS` 表驱动） |
| `_mysql_restart_on_switch` / `_redis_restart_on_switch` | `restart_on_switch`（窗口层 `restart_services_on_switch` 透传） |
| 状态查询 worker | `status_worker` + `status_applied`（经 `post` 回主线程） |

### 3.6 对话框与纯函数

| 旧 | 新 |
| --- | --- |
| `_FormDialog` / `_toggle` / `_ok` / `_cancel` | `dialogs.FormDialog`（`ask_text` / `ask_int` 便捷封装） |
| `_TempPasswordDialog` | `dialogs.TempPasswordDialog` |
| `_center_on_parent` | 交给 Qt（`parent` 居中 / `QMessageBox` 自动定位） |
| `_fmt_mb` / `_java_major` / `_guess_version_from_name` / `_installed_has_marker` / `_source_label` | `app/ui/constants.py` **同名原样迁移**（行为一致，便于单测复用） |
| `_pick_font_family` / `_font` | 由 `theme.FONT_FAMILY` + QSS 字体声明取代 |

---

## 4. 行为差异说明（有意为之的升级）

| 差异点 | 旧 | 新 |
| --- | --- | --- |
| 主题切换 | 逐控件 `style`/`configure` 刷色，部分控件漏刷 | 令牌化 QSS 全局替换，任何控件自动跟随 |
| 忙碌态 | 各按钮手工启停，易遗漏 | 页面级 `_busy` 统一禁用/恢复整组按钮 |
| 窗口尺寸 | 固定居中 | `availableGeometry` 适配多屏与任务栏，最小 600×400 |
| 响应式 | 固定列宽，小屏截断 | 布局管理器 + 按钮网格自动换行 + 文本自动换行 |
| 危险操作 | `messagebox.askyesno` | 统一 `notify.confirm`，危险按钮红色视觉 |
| 密码输入 | 明文或简单掩码 | 表单内显示/隐藏切换 + 复制；日志仍强制掩码 |
| 线程回跳 | `root.after`（窗口销毁后可能抛异常） | `PostBridge` 销毁后静默忽略（等价旧 TclError 兜底） |
| 非当前页签 | Tk 直接可见性判断 | **注意**：Qt 非当前页签 `isVisible()` 恒为 False，断言前先 `setCurrentWidget` |

**未改动（硬约束）**：`app/config|mysqlsvc|redissvc|providers|shim|env|downloader|uninstall|systemscan.py`
全部业务逻辑、配置格式（`box.json`）、数据目录、shim 机制、安全红线（密码掩码、最终提交由用户点击、my.ini finally 恢复）。

---

## 5. 测试迁移

| 项 | 说明 |
| --- | --- |
| 环境 | `QT_QPA_PLATFORM=offscreen` **必须在导入任何 Qt 模块前**设置 |
| QApplication | `tests/test_ui.py` 通过 `setUpModule()` 创建唯一 `qapp()`——先有 app 再建控件，否则 Qt fail-fast（0xC0000409） |
| 业务副作用 | 全部 monkeypatch 到 `app.*` 业务模块（下载/卸载/服务操作），不碰真实磁盘与服务 |
| 按钮定位 | 页面统一维护 `self.buttons = {文案: 按钮}`，测试按中文文案定位 |
| 用例规模 | `tests/test_ui.py` 80+ 个交互用例；全量 `unittest discover tests` 共 141 个（含业务回归）全部通过 |

运行：

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
D:\python3.13.15\python.exe -m unittest discover tests
```

---

## 6. 打包迁移

- `DevBox.spec`：`hiddenimports` 增 `PySide6.QtCore/QtGui/QtWidgets`；`excludes` 增 `tkinter`（保留 `dis`/`marshal`，PyInstaller 运行时依赖不可剔除）。
- `build.py` 流水线不变：`step_pyinstaller → step_docs → step_sign_binary → step_zip [→ step_nsis]`。
- 验证命令与产物：

```powershell
D:\python3.13.15\python.exe build.py --clean --no-nsis
# 产物：dist\DevBox\DevBox.exe（已签名）/ dist\DevBox.zip
```

- 首次打包后务必做 **EXE 冒烟**：启动 `dist\DevBox\DevBox.exe`（无沙箱），确认窗口标题
  「环境管理 - 多版本开发环境管理器」、五页签可切换、状态栏随工具刷新。

---

## 7. 常见开发问答

- **新增一个动作按钮？** 在对应页面的 `*_SPECS` 表加一行 `("按钮文案", "slot 后缀", variant)`，再实现 `_action_slot后缀` 即可——按钮网格、忙碌态禁用、测试登记全部自动生效。
- **新增页面？** `app/ui/pages/` 建类 → `MainWindow._build_ui` 加页签 → 在 `TAB_TITLES` 同步标题 → `tests/test_ui.py` 补入口用例。
- **调颜色？** 只改 `app/ui/theme.py` 的 `THEMES` 令牌，不要在控件处硬编码颜色。
- **子线程要更新界面？** 一律 `self.win.post(回调, 参数)`，绝不直接触碰控件。

---

## 8. v1.0.2 交互与服务注册增强（迁移后的迭代）

迁移完成后的 1.0.2 版本在表现层与服务层做了以下增强（业务层其余硬约束仍不变）：

| 变更 | 说明 |
| --- | --- |
| 服务页「管理版本」下拉 | `MysqlPage/RedisPage.ver_combo` 独立于左侧列表；`on_shown()`/`reset_auto_pick()` 在进入页签/切换工具时重置手动标记，`_detect_running_worker` 子线程探测运行中版本并经 `_apply_running` 自动关联（`_detect_seq` 丢弃过期结果） |
| 全链路停旧启新 | `DownloadPage._download_done` 补调 `win.restart_services_on_switch(prev, ver)`，下载安装不再绕过切换链路 |
| Redis 服务注册修复 | `redissvc.install_service` 社区构建改 `sc create <名> binpath="RedisService.exe -c <conf>"`（包装器不认 install 子命令）；卸载改 `sc delete`；`mysqlsvc/redissvc` 启停对未安装服务返回友好中文提示（不再抛 2185） |
| 行选中视觉统一 | `widgets.RowSelectDelegate` 去点状焦点框；选中/当前行配色改由 item 画刷控制（QSS 移除 `::item:selected` 覆盖）；`installed_page` 刷新保留选中行 |
| FormDialog 布局修复 | 「显示」勾选改 `QHBoxLayout` 置于输入框右侧；宽度按最长标签自适应（380–560） |
| 其他 | QSS 补 `QComboBox::down-arrow` 三角箭头；服务页成功路径清空旧指引 log |
