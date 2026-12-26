"""Render the LitMind book mark in the sizes required by Windows shells."""

from pathlib import Path

from PIL import Image, ImageDraw

image = Image.new("RGBA", (720, 720))
draw = ImageDraw.Draw(image)
draw.rounded_rectangle((20, 20, 700, 700), radius=154, fill="#103f37")
for side, fill in ((-1, "#f7f7ed"), (1, "#95d7bc")):
    points = []
    for i in range(101):
        t = i / 100
        x = 21 + 195 * t
        y = 282 - 102 * t + 53 * t * t
        points.append((360 + side * x, y))
    draw.polygon(points + [(x, y + 251) for x, y in reversed(points)], fill=fill)
draw.polygon([(360, 102), (433, 178), (360, 249), (287, 178)], fill="#e9b263")
image.save(
    Path(__file__).with_name("LitMind.ico"),
    sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)],
)
