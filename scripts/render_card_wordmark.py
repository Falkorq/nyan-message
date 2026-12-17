"""Render the card-only earless wordmark from the canonical logo SVG.

The cat ears are separate subpaths above the lettering. Removing those subpaths
keeps every main glyph, counter and hole intact; cropping the canvas would cut
the flat tops of the n letters and leave detached ear-base fragments. Only the
generated card PNGs are written. The canonical web logo is never modified.
"""
import argparse
import re
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'business_tools' / 'web' / 'nyan-message-logo.svg'
BRAND = ROOT / 'assets' / 'branding'
PREVIEW = ROOT / 'outputs' / 'tester-feedback-20261109'
WORDMARK_TOP = 250
VIEWBOX = '190 240 1360 670'
COLORS = {'dark': {}, 'light': {'#fdf8ee': '#322a43', '#d5befd': '#7052a3'}}


def earless_path(page, source):
    d = re.search(r'<path id="nyan-and-ears"[^>]* d="([^"]+)"', source).group(1)
    parts = re.split(r'(?=M )', d)
    html = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="190 25 1360 890" '
            'width="1360" height="890">' +
            ''.join(f'<path id="part{i}" d="{part}" fill="black" fill-rule="evenodd"/>'
                    for i, part in enumerate(parts)) +
            '</svg>')
    page.set_content(html)
    kept = []
    for i, part in enumerate(parts):
        bbox = page.evaluate(
            f"()=>{{const b=document.getElementById('part{i}').getBBox();"
            "return [b.x,b.y,b.width,b.height]}")
        if bbox[3] > 0 and bbox[1] >= WORDMARK_TOP:
            kept.append(part)
    if not kept:
        raise ValueError('wordmark subpaths not found')
    return d, ' '.join(kept)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--chrome', default=r'C:\Program Files\Google\Chrome\Application\chrome.exe')
    args = parser.parse_args()
    canonical = SOURCE.read_text(encoding='utf-8')
    BRAND.mkdir(parents=True, exist_ok=True)
    PREVIEW.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chrome, headless=True)
        page = browser.new_page(viewport={'width': 1360, 'height': 670}, device_scale_factor=2)
        try:
            original_d, clean_d = earless_path(page, canonical)
            for name, replacements in COLORS.items():
                svg = canonical.replace(original_d, clean_d)
                svg = svg.replace('viewBox="190 25 1360 890"', f'viewBox="{VIEWBOX}"')
                svg = re.sub(r'width="1360" height="890"', 'width="1360" height="670"', svg, count=1)
                for old, new in replacements.items():
                    svg = svg.replace(old, new)
                (PREVIEW / f'nyan-message-wordmark-card-{name}.svg').write_text(svg, encoding='utf-8')
                page.set_content(
                    '<!doctype html><html><head><style>'
                    'html,body{margin:0;padding:0;background:transparent;width:1360px;height:670px;overflow:hidden}'
                    'svg{display:block;width:1360px;height:670px}'
                    '</style></head><body>' + svg + '</body></html>')
                raw = BRAND / f'nyan-message-wordmark-card-{name}.raw.png'
                page.locator('svg').screenshot(path=str(raw), omit_background=True)
                with Image.open(raw) as image:
                    bbox = image.getchannel('A').getbbox()
                    if not bbox:
                        raise ValueError('empty wordmark')
                    left, top, right, bottom = bbox
                    pad = 2
                    cropped = image.crop((max(0, left-pad), max(0, top-pad),
                                          min(image.width, right+pad), min(image.height, bottom+pad)))
                    target = BRAND / f'nyan-message-wordmark-card-{name}.png'
                    cropped.save(target, optimize=True)
                    print(target.relative_to(ROOT).as_posix(), cropped.size, flush=True)
                raw.unlink()
        finally:
            browser.close()


if __name__ == '__main__':
    main()
