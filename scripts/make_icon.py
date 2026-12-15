"""生成应用图标（app/resources/logo.ico 与 logo.png），仅打包前需要运行。"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "app" / "resources"


def render(size: int, scale: int = 4) -> Image.Image:
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    def pt(x: float, y: float) -> tuple[float, float]:
        return (x / 256.0 * s, y / 256.0 * s)

    draw.rounded_rectangle(
        [pt(10, 10), pt(246, 246)],
        radius=54 / 256.0 * s,
        fill=(23, 24, 28, 255),
        outline=(58, 61, 69, 255),
        width=max(1, int(round(2.5 / 256.0 * s))),
    )
    width = max(2, int(round(16 / 256.0 * s)))
    white = (245, 246, 247, 255)
    points = [pt(74, 90), pt(120, 128), pt(74, 166)]
    draw.line(points, fill=white, width=width, joint="curve")
    draw.line([pt(134, 166), pt(184, 166)], fill=white, width=width)
    radius = width / 2.0
    for x, y in ((74, 90), (120, 128), (74, 166), (134, 166), (184, 166)):
        cx, cy = pt(x, y)
        draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=white)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def main() -> None:
    RES.mkdir(parents=True, exist_ok=True)
    base = render(256)
    base.save(RES / "logo.png")
    base.save(
        RES / "logo.ico",
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"图标已生成：{RES / 'logo.ico'}")


if __name__ == "__main__":
    main()
