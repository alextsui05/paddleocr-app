"""Generate a mixed Chinese/Japanese/English sample image for testing."""
from PIL import Image, ImageDraw, ImageFont

FONT = "/mnt/c/Windows/Fonts/meiryo.ttc"  # covers Japanese + most Han characters
lines = ["你好，世界！欢迎使用文字识别", "日本語のテキスト認識テスト", "Hello PaddleOCR 2026"]
font = ImageFont.truetype(FONT, 40)
img = Image.new("RGB", (900, 260), "white")
d = ImageDraw.Draw(img)
for i, t in enumerate(lines):
    d.text((30, 20 + i * 75), t, font=font, fill="black")
img.save("samples/sample.png")
