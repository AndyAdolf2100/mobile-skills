"""Draw numbered red rings on a new copy of a reviewed screenshot."""

import argparse
import io
import re
from pathlib import Path

RED = "#d82832"


def overlaps(a, b):
    # Boxes use half-open pixel ranges until drawing.
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def layout(size, marks):
    """Validate all bounds before writing anything. This runs without Pillow."""
    width, height = size
    scale = max(1, round(width / 390))
    gap = 6 * scale
    rings = {}
    for number, x, y, w, h, side in marks:
        if not re.fullmatch(r"[1-9][0-9]*\.[1-9][0-9]*", number) or number in rings:
            raise ValueError(f"子项编号格式错误或重复，请核对 {number}")
        x, y, w, h = map(int, (x, y, w, h))
        if min(w, h) <= 6 * scale or min(x, y) < 0 or x + w > width or y + h > height:
            raise ValueError(f"{number} 的圈太小或超出截图边界")
        box = (x, y, x + w, y + h)
        if any(overlaps(box, other) for other, _ in rings.values()):
            raise ValueError(f"{number} 的圈与其他标注重叠，请调整或分图")
        rings[number] = (box, side)
    if not rings:
        raise ValueError("请至少提供一个标注")

    occupied = [box for box, _ in rings.values()]
    result = []
    for number, (box, side) in rings.items():
        x, y, right, bottom = box
        w, h = (12 + 10 * len(number)) * scale, 26 * scale
        cx, cy = (x + right - w) // 2, (y + bottom - h) // 2
        positions = {
            "right": (right + gap, cy),
            "left": (x - w - gap, cy),
            "top": (cx, y - h - gap),
            "bottom": (cx, bottom + gap),
        }
        if side != "auto" and side not in positions:
            raise ValueError(f"{number} 的编号位置无效")
        for pos in positions if side == "auto" else [side]:
            a, b = positions[pos]
            badge = (a, b, a + w, b + h)
            if a < 0 or b < 0 or badge[2] > width or badge[3] > height:
                continue
            if any(overlaps(badge, existing) for existing in occupied):
                continue
            occupied.append(badge)
            result.append((number, box, badge))
            break
        else:
            raise ValueError(f"{number} 的编号越界或重叠，请换边或分图")
    return scale, result


def pixels(box):
    left, top, right, bottom = box
    return left, top, right - 1, bottom - 1


def annotate(source, output, marks):
    source, output = Path(source), Path(output)
    if output.suffix.lower() != ".png":
        raise ValueError("请使用新的 .png 文件名")
    if output.exists() or output.is_symlink():
        raise FileExistsError("拒绝覆盖原图或已有文件，请指定新文件名")
    try:
        from PIL import Image, ImageDraw, ImageFont, ImageOps
    except ImportError as exc:
        raise ValueError("画圈需要可选依赖 Pillow >= 10.1") from exc

    with Image.open(source, formats=["PNG", "JPEG"]) as original:
        if getattr(original, "is_animated", False):
            raise ValueError("请先选择要标注的静态截图")
        image = ImageOps.exif_transpose(original).convert("RGBA")
    image.info.clear()
    scale, plan = layout(image.size, marks)
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.load_default(size=15 * scale)
    except TypeError as exc:
        raise ValueError("请使用 Pillow >= 10.1") from exc
    for number, ring, badge in plan:
        draw.ellipse(pixels(ring), outline=RED, width=3 * scale)
        draw.rounded_rectangle(pixels(badge), radius=13 * scale, fill=RED)
        left, top, right, bottom = draw.textbbox((0, 0), number, font=font)
        x = (badge[0] + badge[2] - left - right) // 2
        y = (badge[1] + badge[3] - top - bottom) // 2
        draw.text((x, y), number, fill="white", font=font)
    encoded = io.BytesIO()
    image.save(encoded, format="PNG")
    with output.open("xb") as stream:
        stream.write(encoded.getbuffer())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--mark",
        required=True,
        action="append",
        nargs=6,
        metavar=("N.N", "X", "Y", "WIDTH", "HEIGHT", "SIDE"),
        help="编号、椭圆外框像素及编号位置 (left/right/top/bottom/auto)，可重复",
    )
    args = parser.parse_args()
    try:
        annotate(args.source, args.output, args.mark)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"已生成 {args.output}，请放大检查 {len(args.mark)} 处标注")
