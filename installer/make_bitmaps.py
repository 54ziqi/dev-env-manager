# -*- coding: utf-8 -*-
"""生成 NSIS MUI2 安装向导使用的品牌位图。

产物（与 DevBox.nsi 同目录，会被 build.py 一并复制到 _nsi_staging）：

    wizard.bmp  164 x 314  -> MUI_WELCOMEFINISHPAGE_BITMAP（欢迎页 / 完成页左侧）
    header.bmp  150 x 57   -> MUI_HEADERIMAGE_BITMAP（目录页 / 安装页 / 卸载页页头）

尺寸是 MUI2 的硬性约定，改动会触发 ``!pragma verifyloadimage`` 警告或显示裁切。
使用 Pillow 输出 24 位 BMP；中文字体取 Windows 自带微软雅黑，缺失时自动降级。

运行：``python installer/make_bitmaps.py``
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
_FONT = r"C:\Windows\Fonts\msyh.ttc"
_FONT_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"

TOP = (8, 22, 48)
BOTTOM = (26, 92, 172)
WHITE = (255, 255, 255)
SOFT = (188, 216, 250)
FAINT = (126, 166, 222)


def _font(size: int, bold: bool = False):
    try:
        return ImageFont.truetype(_FONT_BOLD if bold else _FONT, size)
    except OSError:
        return ImageFont.load_default()


def _gradient(width: int, height: int) -> Image.Image:
    img = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(img)
    for y in range(height):
        t = y / max(height - 1, 1)
        color = tuple(int(TOP[i] + (BOTTOM[i] - TOP[i]) * t) for i in range(3))
        draw.line([(0, y), (width, y)], fill=color)
    return img


def _badge(draw: ImageDraw.ImageDraw, cx: int, cy: int, radius: int) -> None:
    draw.ellipse(
        [cx - radius, cy - radius, cx + radius, cy + radius],
        outline=(150, 200, 255), width=2,
    )
    inner = radius - 5
    draw.ellipse(
        [cx - inner, cy - inner, cx + inner, cy + inner],
        fill=(32, 104, 194),
    )
    draw.text(
        (cx, cy), "D", anchor="mm",
        font=_font(int(radius * 1.25), bold=True), fill=WHITE,
    )


def _wizard() -> Image.Image:
    width, height = 164, 314
    img = _gradient(width, height)
    draw = ImageDraw.Draw(img)

    # 背景斜纹：只做很淡的层次，避免干扰左侧品牌文字
    for i in range(7):
        draw.line(
            [(0, 74 + i * 40), (width, 24 + i * 40)],
            fill=(34, 74, 132), width=1,
        )

    _badge(draw, 82, 62, 27)
    draw.text((82, 118), "DevBox", anchor="mm", font=_font(26, bold=True), fill=WHITE)
    draw.text((82, 146), "多版本开发环境管理器", anchor="mm", font=_font(11), fill=SOFT)

    # 8 个点代表 v2.0.0 起支持的 8 种环境
    for row, y in enumerate((186, 207)):
        for col, x in enumerate((52, 72, 92, 112)):
            r = 4 if (row + col) % 2 == 0 else 3
            fill = SOFT if (row + col) % 3 else WHITE
            draw.ellipse([x - r, y - r, x + r, y + r], fill=fill)

    draw.line([(34, 240), (130, 240)], fill=(70, 122, 190), width=1)
    draw.text((82, 262), "8 种环境 · 一键切换", anchor="mm", font=_font(11), fill=SOFT)
    draw.text((82, 288), "© 2026 子柒  ·  MIT", anchor="mm", font=_font(9), fill=FAINT)
    return img


def _header() -> Image.Image:
    width, height = 150, 57
    img = _gradient(width, height)
    draw = ImageDraw.Draw(img)
    for i in range(4):
        draw.line(
            [(0, 18 + i * 16), (width, -6 + i * 16)],
            fill=(34, 74, 132), width=1,
        )
    _badge(draw, 25, 28, 15)
    draw.text((47, 21), "DevBox", anchor="lm", font=_font(15, bold=True), fill=WHITE)
    draw.text((47, 40), "环境管理器", anchor="lm", font=_font(9), fill=SOFT)
    return img


def main() -> None:
    for name, maker in (("wizard.bmp", _wizard), ("header.bmp", _header)):
        image = maker()
        target = HERE / name
        image.save(target, format="BMP")
        print(f"  -> {target}  {image.width}x{image.height}  {target.stat().st_size} bytes")


if __name__ == "__main__":
    main()
