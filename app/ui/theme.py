"""新 UI（PySide6）主题与样式：设计令牌 + QSS 生成器。

每个主题是一组「同名设计令牌」的字典（令牌语义与旧 Tk 实现保持一致），
界面所有颜色都取自当前主题令牌；切换主题即用对应令牌重新生成 QSS 并
整体套用到 QApplication，无需重建窗口。

令牌含义（与旧实现一一对应）：
  primary/primary_hover/primary_press  主色及交互态
  primary_light                        主色浅底（选中/焦点态）
  on_primary                           主色之上的文字色（主按钮/危险按钮）
  page / card                          页面背景 / 卡片控件背景
  border / border_input / border_hover 边框及交互态
  text / text_sub / text_muted         正文 / 次要 / 占位禁用
  head_bg / head_hover                 表头·状态栏·槽背景及其交互态
  btn_hover / btn_press                次要按钮交互态
  success / success_bg                 成功语义色
  danger / danger_hover / danger_press 危险语义色
  warn_bg / warn_text                  警告浅底与文字
  zebra                                表格斑马纹
"""

# 中文字体候选（首选，Qt 在缺失时自行回退系统字体）
FONT_FAMILY = "Microsoft YaHei UI"

THEMES = {
    "light": {
        "primary": "#3370ff",
        "primary_hover": "#2861e0",
        "primary_press": "#1f4fd8",
        "primary_light": "#e8f0ff",
        "on_primary": "#ffffff",
        "page": "#f5f6f8",
        "card": "#ffffff",
        "border": "#e5e7eb",
        "border_input": "#d0d5dd",
        "border_hover": "#b9bec6",
        "text": "#1f2329",
        "text_sub": "#646a73",
        "text_muted": "#8f959e",
        "head_bg": "#f2f3f5",
        "head_hover": "#e7eaef",
        "btn_hover": "#f2f4f7",
        "btn_press": "#e9ecf0",
        "success": "#2ea44f",
        "success_bg": "#eaf6ee",
        "danger": "#d83931",
        "danger_hover": "#c9322b",
        "danger_press": "#b52b24",
        "warn_bg": "#fdf5e6",
        "warn_text": "#a05000",
        "zebra": "#fafbfc",
        "thumb": "#c9cdd4",
        "thumb_hover": "#aab2bd",
        "thumb_press": "#8d97a3",
    },
    "dark": {
        "primary": "#4c8dff",
        "primary_hover": "#639bff",
        "primary_press": "#3b7bff",
        "primary_light": "#22314f",
        "on_primary": "#ffffff",
        "page": "#14161a",
        "card": "#1d2025",
        "border": "#2c313a",
        "border_input": "#3a4049",
        "border_hover": "#454c56",
        "text": "#e8eaed",
        "text_sub": "#a7adb7",
        "text_muted": "#7a828d",
        "head_bg": "#232830",
        "head_hover": "#2b313a",
        "btn_hover": "#262b32",
        "btn_press": "#2d333b",
        "success": "#4cc76a",
        "success_bg": "#17301f",
        "danger": "#f2554d",
        "danger_hover": "#ff6b63",
        "danger_press": "#e0433b",
        "warn_bg": "#33291a",
        "warn_text": "#e0a94a",
        "zebra": "#22262c",
        "thumb": "#4a515b",
        "thumb_hover": "#5a626d",
        "thumb_press": "#6b7480",
    },
}

# 主题 key -> 界面下拉展示名
THEME_LABELS = {"light": "浅色", "dark": "深色"}
DEFAULT_THEME = "light"


def resolve_theme(saved):
    """把 box.json 中保存的主题值解析为合法主题 key；非法值回退默认主题。"""
    value = str(saved or "").strip().lower()
    return value if value in THEMES else DEFAULT_THEME


class _QssVars(dict):
    """QSS 模板变量表：未知/缺失令牌回退为空串，绝不抛 ``KeyError``。"""

    def __missing__(self, key):
        return ""


def build_qss(palette, font_family=FONT_FAMILY):
    """按给定主题令牌生成整套 QSS 样式表。

    覆盖范围对齐旧 Tk ``_apply_styles``：页面/卡片容器、文字层级、
    三类按钮（默认/主操作/危险）、表格、页签、输入框/下拉框、进度条、
    滚动条、列表导航与警告条。任何令牌缺失时按 ``.get`` 回退默认，
    不会抛异常（样式失败只影响观感，不影响功能）。
    """

    def c(key, fallback=""):
        return palette.get(key, fallback)

    return """
    /* ---------- 全局 ---------- */
    QWidget {{
        font-family: "{font}";
        font-size: 10pt;
        color: {text};
        background: transparent;
    }}
    QMainWindow, QDialog {{ background: {page}; }}

    /* ---------- 文字层级 ---------- */
    QLabel {{ background: transparent; color: {text}; }}
    QLabel[class="title"] {{ font-size: 16pt; font-weight: bold; }}
    QLabel[class="subtitle"] {{ color: {text_sub}; font-size: 9pt; }}
    QLabel[class="hint"] {{ color: {text_muted}; font-size: 9pt; }}
    QLabel[class="sub"] {{ color: {text_sub}; font-size: 9pt; }}
    QLabel[class="cardtitle"] {{ font-size: 11pt; font-weight: bold; }}
    QLabel[class="warn"] {{
        background: {warn_bg};
        color: {warn_text};
        font-size: 9pt;
        padding: 8px;
        border-radius: 4px;
    }}

    /* ---------- 卡片/分组容器 ---------- */
    QFrame[class="card"], QGroupBox {{
        background: {card};
        border: 1px solid {border};
        border-radius: 6px;
    }}
    QFrame[class="header"] {{ background: {card}; border-bottom: 1px solid {border}; }}
    QFrame[class="statusbar"] {{ background: {head_bg}; border-top: 1px solid {border}; }}
    QFrame[class="accent"] {{ background: {primary}; border-radius: 1px; }}

    /* ---------- 按钮（默认 / 主操作 / 危险） ---------- */
    QPushButton {{
        background: {card};
        color: {text};
        border: 1px solid {border_input};
        border-radius: 4px;
        padding: 6px 12px;
        font-size: 10pt;
    }}
    QPushButton:hover {{ background: {btn_hover}; border-color: {border_hover}; }}
    QPushButton:pressed {{ background: {btn_press}; }}
    QPushButton:disabled {{
        background: {card};
        color: {text_muted};
        border-color: {border};
    }}
    QPushButton[class="primary"] {{
        background: {primary};
        color: {on_primary};
        border: 1px solid {primary};
    }}
    QPushButton[class="primary"]:hover {{ background: {primary_hover}; }}
    QPushButton[class="primary"]:pressed {{ background: {primary_press}; }}
    QPushButton[class="primary"]:disabled {{
        background: {primary_hover};
        color: {on_primary};
        border-color: {primary_hover};
    }}
    QPushButton[class="danger"] {{
        background: {danger};
        color: {on_primary};
        border: 1px solid {danger};
    }}
    QPushButton[class="danger"]:hover {{ background: {danger_hover}; }}
    QPushButton[class="danger"]:pressed {{ background: {danger_press}; }}
    QPushButton[class="danger"]:disabled {{
        background: {danger_hover};
        color: {on_primary};
        border-color: {danger_hover};
    }}

    /* ---------- 表格 ---------- */
    QTreeWidget, QTableWidget {{
        background: {card};
        alternate-background-color: {zebra};
        border: 1px solid {border};
        border-radius: 4px;
        gridline-color: {border};
    }}
    QTreeWidget::item {{ height: 30px; padding: 2px 4px; }}
    /* 选中/当前行配色统一由 item 画刷控制（见各页 _on_current_item_changed），
       避免 QSS 选中色覆盖「当前版本」绿色高亮造成视觉割裂 */
    QHeaderView::section {{
        background: {head_bg};
        color: {text};
        border: none;
        border-bottom: 1px solid {border};
        padding: 6px;
        font-weight: bold;
    }}

    /* ---------- 页签 ---------- */
    QTabWidget::pane {{
        border: 1px solid {border};
        border-radius: 4px;
        background: {card};
        top: -1px;
    }}
    QTabBar::tab {{
        background: {head_bg};
        color: {text_sub};
        padding: 7px 14px;
        margin-right: 2px;
        border-top-left-radius: 4px;
        border-top-right-radius: 4px;
    }}
    QTabBar::tab:selected {{ background: {card}; color: {primary}; font-weight: bold; }}
    QTabBar::tab:hover:!selected {{ background: {head_hover}; }}

    /* ---------- 输入框 / 下拉框 ---------- */
    QLineEdit, QComboBox, QSpinBox {{
        background: {card};
        color: {text};
        border: 1px solid {border_input};
        border-radius: 4px;
        padding: 5px 6px;
        selection-background-color: {primary};
        selection-color: {on_primary};
    }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {primary}; }}
    QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{
        background: {head_bg};
        color: {text_muted};
    }}
    QComboBox::drop-down {{ border: none; width: 22px; }}
    QComboBox::down-arrow {{
        width: 0; height: 0;
        border-left: 4px solid transparent;
        border-right: 4px solid transparent;
        border-top: 5px solid {text_sub};
    }}
    QComboBox QAbstractItemView {{
        background: {card};
        color: {text};
        border: 1px solid {border_input};
        selection-background-color: {primary};
        selection-color: {on_primary};
    }}

    /* ---------- 进度条 ---------- */
    QProgressBar {{
        background: {head_bg};
        border: none;
        border-radius: 4px;
        height: 8px;
        text-align: center;
        color: transparent;
    }}
    QProgressBar::chunk {{ background: {primary}; border-radius: 4px; }}

    /* ---------- 滚动条 ---------- */
    QScrollBar:vertical {{
        background: {page};
        width: 8px;
        margin: 0;
        border-radius: 4px;
    }}
    QScrollBar::handle:vertical {{
        background: {thumb};
        min-height: 24px;
        border-radius: 4px;
    }}
    QScrollBar::handle:vertical:hover {{ background: {thumb_hover}; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: {page}; }}
    QScrollBar:horizontal {{
        background: {page};
        height: 8px;
        margin: 0;
        border-radius: 4px;
    }}
    QScrollBar::handle:horizontal {{
        background: {thumb};
        min-width: 24px;
        border-radius: 4px;
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}

    /* ---------- 左侧环境导航 ---------- */
    QListWidget#toolNav {{
        background: {card};
        border: 1px solid {border};
        border-radius: 6px;
        outline: 0;
        font-size: 11pt;
        padding: 4px;
    }}
    QListWidget#toolNav::item {{
        padding: 9px 12px;
        border-radius: 4px;
        margin: 2px 0px;
        color: {text};
    }}
    QListWidget#toolNav::item:hover {{ background: {btn_hover}; }}
    QListWidget#toolNav::item:selected {{
        background: {primary_light};
        color: {primary};
        font-weight: bold;
    }}

    /* ---------- 状态栏 ---------- */
    QStatusBar {{ background: {head_bg}; border-top: 1px solid {border}; }}
    QStatusBar QLabel {{ color: {text_sub}; font-size: 9pt; padding: 0 8px; }}
    """.format_map(_QssVars(font=font_family, **{k: palette.get(k, "") for k in palette}))


def apply_theme(app, name, font_family=FONT_FAMILY):
    """把指定主题的 QSS 应用到 QApplication；返回解析后的主题 key。

    非法主题名回退默认主题；生成失败只打印告警，不影响界面启动。
    """
    key = resolve_theme(name)
    try:
        app.setStyleSheet(build_qss(THEMES[key], font_family))
    except Exception as exc:  # noqa: BLE001 - 样式失败不影响功能
        print("[DevBox] 警告：界面样式未完全生效。（%s）" % exc)
    return key
