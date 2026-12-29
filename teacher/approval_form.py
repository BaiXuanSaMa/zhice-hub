"""生成独立的工作量核算记录 PDF。"""
from __future__ import annotations

import os
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def _font_path() -> str:
    configured = os.getenv("APPROVAL_FONT")
    if configured:
        return configured
    windows_fonts = Path(os.getenv("WINDIR", "C:/Windows")) / "Fonts"
    candidates = (
        windows_fonts / "msyh.ttc",
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/System/Library/Fonts/PingFang.ttc"),
    )
    for path in candidates:
        if path.is_file():
            return str(path)
    raise ValueError("未找到中文字体，请将 APPROVAL_FONT 指向已安装的中文字体文件")


def approval_pdf(*, college, title, teacher_id, occurred, work_key, base, percent, points):
    image = Image.new("RGB", (1240, 1754), "white")
    draw = ImageDraw.Draw(image)
    font_path = _font_path()
    heading = ImageFont.truetype(font_path, 45)
    body = ImageFont.truetype(font_path, 28)
    ink = "#192831"
    draw.text((96, 100), "指导工作量核算记录", font=heading, fill=ink)
    draw.text((96, 170), "智策中枢 · 系统导出", font=body, fill="#475968")

    fields = (
        ("单位", college), ("项目名称", title), ("经办账号", teacher_id),
        ("成果日期", occurred), ("作品编号", work_key),
        ("项目基准分", f"{base:g} 分"), ("指导比例", f"{percent:g}%"),
        ("本人工作量", f"{points:g} 分"),
    )
    y = 264
    for label, value in fields:
        draw.line((96, y, 1144, y), fill="#B7C3CA", width=2)
        draw.text((104, y + 28), label, font=body, fill=ink)
        line = ""
        y += 28
        for character in " ".join(str(value).split()):
            if draw.textlength(line + character, font=body) > 830:
                draw.text((306, y), line, font=body, fill=ink)
                line = ""
                y += 42
            line += character
        draw.text((306, y), line, font=body, fill=ink)
        y += 70
    draw.line((96, y, 1144, y), fill="#B7C3CA", width=2)
    draw.text((96, 1575), "记录供核对与归档使用。", font=body, fill="#475968")

    output = BytesIO()
    image.save(output, format="PDF", resolution=150.0, quality=95)
    return output.getvalue()

