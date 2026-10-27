"""Font fallback and grapheme-safe PNG text, including color emoji without system fonts."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path
import unicodedata

import regex
import uharfbuzz as hb
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'business_tools' / 'web'
FALLBACKS = tuple(ROOT / 'assets' / 'fonts' / name for name in (
    'NotoSansTaiViet-Regular.ttf', 'NotoSansNewTaiLue-Regular.ttf',
    'NotoSansMath-Regular.ttf', 'NotoSansSymbols2-Regular.ttf',
    'NotoSansEgyptianHieroglyphs-Regular.ttf', 'NotoSansJP.ttf'))
EMOJI = ROOT / 'assets' / 'fonts' / 'NotoColorEmoji.ttf'


@lru_cache(maxsize=10)
def cmap(path):
    with TTFont(path, lazy=True) as font:
        return frozenset(font.getBestCmap())


@lru_cache(maxsize=1)
def emoji_font():
    source = EMOJI.read_bytes()
    return TTFont(BytesIO(source)), hb.Font(hb.Face(source))


@lru_cache(maxsize=256)
def emoji_image(cluster):
    tt, font = emoji_font()
    buffer = hb.Buffer();buffer.add_str(cluster);buffer.guess_segment_properties()
    hb.shape(font, buffer)
    if len(buffer.glyph_infos) != 1 or buffer.glyph_infos[0].codepoint == 0:
        return None
    glyph = tt.getGlyphOrder()[buffer.glyph_infos[0].codepoint]
    bitmap = tt['CBDT'].strikeData[0].get(glyph)
    if bitmap is None:
        return None
    return Image.open(BytesIO(bitmap.imageData)).convert('RGBA')


class CardText:
    def __init__(self, image):
        self.image = image
        self.draw = ImageDraw.Draw(image)
        self.fonts = {}

    def font(self, path, size):
        key = str(path), size
        if key not in self.fonts:
            self.fonts[key] = ImageFont.truetype(str(path), size)
        return self.fonts[key]

    def clusters(self, value, bold=False):
        primary = WEB / ('inter-700.ttf' if bold else 'inter-400.ttf')
        for cluster in regex.findall(r'\X', ' '.join(str(value).split())):
            if regex.search(r'\p{Extended_Pictographic}|\p{Regional_Indicator}|\u20e3', cluster):
                if emoji_image(cluster) is not None:
                    yield cluster, EMOJI
                    continue
            points = {ord(c) for c in cluster if c not in '\ufe0e\ufe0f\u200d'}
            path = next((p for p in (primary, *FALLBACKS) if points <= cmap(p)), None)
            if path is None:
                normalized = unicodedata.normalize('NFKC', cluster)
                if all(ord(c) in cmap(primary) for c in normalized):
                    yield normalized, primary
                else:
                    yield '·', primary
            else:
                yield cluster.replace('\ufe0f','').replace('\ufe0e',''), path

    def width(self, value, size, bold=False):
        return sum(size*1.15 if path == EMOJI else self.font(path,size).getlength(cluster)
                   for cluster,path in self.clusters(value,bold))

    def bounds(self, value, size, bold=False):
        """Visible ink relative to a shared baseline, including fallback fonts."""
        x, boxes = 0, []
        for cluster, path in self.clusters(value, bold):
            if path == EMOJI:
                side = round(size*1.15)
                boxes.append((x, -side, x+side, 0))
                x += size*1.15
            else:
                font = self.font(path, size)
                left, top, right, bottom = font.getbbox(cluster, anchor='ls')
                if right > left and bottom > top:
                    boxes.append((x+left, top, x+right, bottom))
                x += font.getlength(cluster)
        return (min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes)) if boxes else (0, 0, 0, 0)

    def box(self, value, rect, size, color, bold=False, *, min_size=None, align='left', baseline=None):
        """Fit and center actual glyph ink inside a bounded one-line label."""
        left, top, right, bottom = rect
        value = ' '.join(str(value).split())
        minimum = min_size if min_size is not None else max(18, round(size*.65))
        def fits():
            a, b, c, d = self.bounds(value, size, bold)
            vertical = d-b <= bottom-top if baseline is None else top <= baseline+b and baseline+d <= bottom
            return c-a <= right-left and vertical
        while size > minimum and not fits():
            size = max(minimum, size-2)
        if not fits():
            clusters = regex.findall(r'\X', value)
            while clusters and not fits():
                clusters.pop()
                value = ''.join(clusters)+'…'
        a, b, c, d = self.bounds(value, size, bold)
        x = left if align == 'left' else right-(c-a) if align == 'right' else left+(right-left-(c-a))/2
        y = top+(bottom-top-(d-b))/2 if baseline is None else baseline+b
        self.text(value, (x-a, y-b-size), size, color, bold)
        return x, y, x+c-a, y+d-b

    def text(self, value, xy, size, color, bold=False, width=None):
        clusters = list(self.clusters(value,bold))
        lengths = [size*1.15 if path==EMOJI else self.font(path,size).getlength(c) for c,path in clusters]
        if width and sum(lengths)>width:
            ellipsis = ('…',WEB/'inter-400.ttf')
            limit = width-self.font(ellipsis[1],size).getlength('…')
            while clusters and sum(lengths)>limit:
                clusters.pop();lengths.pop()
            clusters.append(ellipsis)
        x,y=xy
        for cluster,path in clusters:
            if path==EMOJI:
                source=emoji_image(cluster)
                side=round(size*1.15)
                tile=source.resize((side,side),Image.Resampling.LANCZOS)
                self.image.paste(tile,(round(x),round(y+size-side)),tile)
                x+=size*1.15
            else:
                f=self.font(path,size)
                self.draw.text((x,y+size),cluster,font=f,fill=color,anchor='ls')
                x+=f.getlength(cluster)
