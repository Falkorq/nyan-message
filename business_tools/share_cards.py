"""Local PNG templates. Never send statistics or avatars to an image service."""
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps
from .card_text import CardText
from .m3_palette import CARD_COLORS

WIDTH, HEIGHT = 1080, 1440
# One radius for data containers; circles are reserved for photos and rank badges.
CONTAINER_RADIUS = 32
# The card-only wordmark is wide and earless, so its compact footer band stays
# shallow and centred instead of leaving a long empty strip to the right.
WORDMARK_HEIGHT = 72
WORDMARK_BOTTOM = 22
WORDMARK_ALIGN = 'center'
PALETTES = tuple(CARD_COLORS)
METRICS = {
    'messages': ('total_messages', 'сообщений'),
    'peer_messages': ('peer_messages', 'сообщений собеседника'),
    'voice': ('voice', 'голосовых собеседника'),
    'voice_seconds': ('voice_seconds', 'голосовых собеседника'),
    'deleted': ('deleted', 'удалений у собеседника'),
    'own_deleted': ('own_deleted', 'ваших удалений'),
}


def options(raw):
    if not isinstance(raw, dict):
        raise ValueError('card options')
    result = {'template': raw.get('template', 'top'), 'style': raw.get('style', 'dark'),
              'palette': raw.get('palette', 'lavender'), 'title': raw.get('title', 'Мои переписки'),
              'hide_names': raw.get('hide_names', False), 'hide_avatars': raw.get('hide_avatars', False)}
    if result['template'] not in ('top', 'summary') or result['style'] not in ('dark', 'light'):
        raise ValueError('card template')
    if result['palette'] not in PALETTES or not isinstance(result['title'], str) or len(result['title']) > 60:
        raise ValueError('card appearance')
    if any(type(result[key]) is not bool for key in ('hide_names', 'hide_avatars')):
        raise ValueError('card privacy')
    result['title'] = ' '.join(result['title'].split()) or 'Мои переписки'
    return result


def number(value):
    return f'{int(value or 0):,}'.replace(',', ' ')


def plural(value, forms):
    n = abs(int(value))
    return forms[2] if 11 <= n % 100 <= 14 else forms[0] if n % 10 == 1 else forms[1] if 2 <= n % 10 <= 4 else forms[2]


def voice_time(seconds):
    seconds = int(seconds or 0)
    if seconds < 60:
        return f'{seconds} с'
    if seconds < 3600:
        return f'{seconds // 60} мин'
    return f'{seconds // 3600} ч {seconds % 3600 // 60} мин'


def render_card(data, config, photos):
    """Material 3 Expressive composition; every label has a measured ink box."""
    colors = CARD_COLORS[config['palette']][config['style']]
    dark = config['style'] == 'dark'
    bg, fg, muted = colors['surface'], colors['onSurface'], colors['onSurfaceVariant']
    surface = colors['surfaceContainer']
    accent = ink = primary = colors['primary']
    on_primary = colors['onPrimary']
    image = Image.new('RGB', (WIDTH, HEIGHT), bg)
    draw = ImageDraw.Draw(image)
    lettering = CardText(image)

    def label(value, rect, size=32, color=None, bold=False, **kwargs):
        return lettering.box(value, rect, size, color or fg, bold, **kwargs)

    def shape(rect, radius, color):
        draw.rounded_rectangle(rect, radius=radius, fill=color)

    def avatar(row, index, x, y, size, fill=surface, text_color=None):
        photo = None if config['hide_names'] or config['hide_avatars'] else photos.get((row['avatar_account_id'], row['chat_id']))
        tile = None
        if photo:
            try:
                with Image.open(BytesIO(photo)) as source:
                    if source.width * source.height <= 4_000_000:
                        tile = ImageOps.fit(source.convert('RGB'), (size, size))
            except (OSError, ValueError, Image.DecompressionBombError):
                pass
        mask = Image.new('L', (size, size))
        ImageDraw.Draw(mask).ellipse((0, 0, size-1, size-1), fill=255)
        if tile is None:
            tile = Image.new('RGB', (size, size), fill)
            initial = str(index+1) if config['hide_names'] else (row.get('display_name') or row.get('username') or '?').lstrip('@')[:1].upper()
            CardText(tile).box(initial, (size*.12,size*.12,size*.88,size*.88), round(size*.42),
                               text_color or (accent if dark else ink), True, align='center')
        image.paste(tile, (x, y), mask)

    def name(row, index):
        return f'Собеседник {index+1}' if config['hide_names'] else row.get('display_name') or ('@'+row['username'] if row.get('username') else 'Без имени')

    label(config['title'], (48,40,1032,112), 64, bold=True, min_size=36)
    shape((48,136,1032,200), CONTAINER_RADIUS, surface)
    label(data['period_label'], (80,148,1000,188), 27, muted, min_size=27,baseline=178)
    contacts = data['contacts']
    metric, _ = METRICS[data['metric']]
    if config['template'] == 'top':
        shape((48,224,1032,338), CONTAINER_RADIUS, primary)
        label('Топ собеседников', (80,248,1000,312), 44, on_primary, True,baseline=298)
        for i, row in enumerate(contacts[:10]):
            y=364+i*96
            winner=i==0
            row_bg=primary if winner else surface
            row_fg=on_primary if winner else fg
            row_muted=on_primary if winner else muted
            shape((48,y,1032,y+88),CONTAINER_RADIUS,row_bg)
            rank=row.get('rankings',{}).get(metric,{})
            label('#'+str(rank.get('position') or i+1), (64,y+20,132,y+68),30,row_fg,True,align='center')
            avatar(row,i,148,y+12,64,fill=bg,text_color=accent if dark else ink)
            label(name(row,i),(232,y,744,y+48),32,row_fg,True,min_size=32,baseline=y+38)
            forms=('голосовое','голосовых','голосовых') if metric=='voice' else ('удаление','удаления','удалений') if metric in ('deleted','own_deleted') else ('сообщение','сообщения','сообщений')
            caption='голосовых собеседника' if metric=='voice_seconds' else plural(row[metric],forms)
            if metric in ('peer_messages','voice'):caption+=' собеседника'
            if metric=='deleted':caption+=' у собеседника'
            if metric=='own_deleted':caption+=' у вас'
            label(caption,(232,y+50,744,y+78),22,row_muted,min_size=22,baseline=y+72)
            value=voice_time(row[metric]) if metric=='voice_seconds' else number(row[metric])
            label(value,(768,y+16,1000,y+72),36,row_fg,True,min_size=22,align='right',baseline=y+57)
        if not contacts:
            label('История ещё впереди', (80,540,1000,620),48,muted)
    else:
        shape((48,224,1032,548),CONTAINER_RADIUS,primary)
        label('Мои итоги',(80,252,1000,292),30,on_primary,True,baseline=284)
        label(number(data['summary']['messages']),(80,308,1000,464),160,on_primary,True,min_size=66,baseline=452)
        label(plural(data['summary']['messages'],('сообщение','сообщения','сообщений'))+' в ваших переписках',
              (80,480,1000,524),29,on_primary,min_size=29,baseline=514)
        label('Больше всего общались',(48,584,1032,624),34,bold=True)
        # Compact horizontal contact rows use the available width even for one peer.
        shown=contacts[:3]
        for i,row in enumerate(shown):
            y=648+i*104
            shape((48,y,1032,y+96),CONTAINER_RADIUS,surface)
            avatar(row,i,68,y+12,72)
            label('#'+str(i+1),(160,y+28,224,y+68),28,muted,True,baseline=y+59)
            label(name(row,i),(240,y+16,1000,y+80),36,bold=True,min_size=30,baseline=y+62)
        if not contacts:
            label('История ещё впереди',(80,648,1000,744),40,muted)
        metrics_top=648+max(1,len(shown))*104+24
        metric_height=(1324-metrics_top-24)//2
        summary=data['summary']
        total=summary['messages']
        detailed=data['coverage']['detailed']
        night=sum(data['hours'][:6])
        peak=max(range(24),key=lambda h:data['hours'][h]) if sum(data['hours']) else None
        chips=[(f'{round(100*summary["own"]/total)}%' if total else '—','сообщений от вас'),
               (f'{round(100*night/detailed)}%' if detailed else '—','ночью · с 00 до 06 МСК'),
               (voice_time(data['mine']['voice_seconds']),'ваши голосовые'),
               (f'{peak:02d}:00–{(peak+1)%24:02d}:00' if peak is not None else '—','пик общения · МСК')]
        for i,(value,caption) in enumerate(chips):
            x,y=48+(i%2)*504,metrics_top+(i//2)*(metric_height+24)
            shape((x,y,x+480,y+metric_height),CONTAINER_RADIUS,surface)
            text_y=y+(metric_height-124)//2
            label(value,(x+32,text_y+16,x+448,text_y+80),54,accent if dark else ink,True,min_size=30,baseline=text_y+68)
            label(caption,(x+32,text_y+88,x+448,text_y+124),25,muted,min_size=25,baseline=text_y+116)
    logo_path=Path(__file__).resolve().parents[1]/'assets'/'branding'/('nyan-message-wordmark-card-dark.png' if dark else 'nyan-message-wordmark-card-light.png')
    with Image.open(logo_path) as source:
        logo=ImageOps.contain(source.convert('RGBA'),(320,WORDMARK_HEIGHT),Image.Resampling.LANCZOS)
        x=48 if WORDMARK_ALIGN=='left' else (WIDTH-logo.width)//2
        image.paste(logo,(x,HEIGHT-WORDMARK_BOTTOM-logo.height),logo)
    out=BytesIO()
    image.save(out,format='PNG',optimize=False)
    return out.getvalue()
