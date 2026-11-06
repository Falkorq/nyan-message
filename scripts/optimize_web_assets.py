"""Rebuild web-only subsets (requires fonttools and brotli in the build env)."""
from pathlib import Path

from fontTools import subset
from PIL import Image

ROOT = Path(__file__).resolve().parents[1] / 'business_tools' / 'web'


def main():
    # Latin, Cyrillic, punctuation, currencies, arrows and standard UI symbols.
    unicodes = set()
    for start, end in ((0x20, 0x24F), (0x400, 0x52F), (0x1C80, 0x1C8F),
                       (0x2000, 0x206F), (0x20A0, 0x20CF), (0x2100, 0x214F),
                       (0x2190, 0x21FF), (0x2200, 0x22FF), (0x2DE0, 0x2DFF),
                       (0xA640, 0xA69F), (0xFEFF, 0xFEFF), (0xFFFD, 0xFFFD)):
        unicodes.update(range(start, end + 1))
    for weight in (400, 600, 700):
        options = subset.Options()
        options.flavor = 'woff2'
        font = subset.load_font(ROOT / f'inter-{weight}.ttf', options)
        sub = subset.Subsetter(options=options)
        sub.populate(unicodes=unicodes)
        sub.subset(font)
        target = ROOT / f'inter-{weight}.woff2'
        subset.save_font(font, target, options)
        print(target.name, target.stat().st_size)
    with Image.open(ROOT / 'nyan-icon.jpg') as image:
        image.convert('RGB').resize((64, 64), Image.Resampling.LANCZOS).save(
            ROOT / 'nyan-icon.webp', quality=75, method=6)
    assert (ROOT / 'nyan-icon.webp').stat().st_size <= 3072
    print('nyan-icon.webp', (ROOT / 'nyan-icon.webp').stat().st_size)


if __name__ == '__main__':
    main()
