"""Repair the three reviewed footer assets with Pillow (no other artwork changes)."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]

def repair(path):
    image = Image.open(path).convert('RGBA')
    assert image.size == (1350, 720)
    # The footer lies on the bottom blue wash. Reconstruct its vertical gradient
    # from clean scanlines immediately above and below the lettering, per column.
    left, top, right, bottom = 8, 625, 505, 706
    for x in range(left, right):
        upper, lower = image.getpixel((x, top-1)), image.getpixel((x, bottom))
        for y in range(top, bottom):
            t = (y-top+1)/(bottom-top+1)
            image.putpixel((x, y), tuple(round(a+(b-a)*t) for a,b in zip(upper, lower)))
    # Match the original condensed footer's 488x73 footprint, baseline and white.
    font = ImageFont.truetype(str(ROOT/'assets/fonts/Inter-Bold.ttf'), 96)
    text = '@NYAN MESSAGE'
    bounds = font.getbbox(text)
    layer = Image.new('RGBA', (bounds[2]-bounds[0]+32, bounds[3]-bounds[1]), (0,0,0,0))
    draw = ImageDraw.Draw(layer)
    cursor = -bounds[0]
    for letter in text:
        draw.text((cursor, -bounds[1]), letter, font=font, fill=(255,255,255,255))
        cursor += font.getlength(letter)+1  # Slight tracking like the original.
    layer = layer.crop(layer.getbbox()).resize((488,73), Image.Resampling.LANCZOS)
    image.alpha_composite(layer, (12,630))
    image.save(path)

if __name__ == '__main__':
    for name in ('menu', 'data', 'notifications'):
        repair(ROOT/f'assets/banners/{name}.png')
