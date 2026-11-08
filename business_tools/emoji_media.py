"""Bounded decoding of Telegram's original custom emoji files."""
import json
import math
import zlib

MAX_EMOJI_BYTES=1024*1024


def decode_emoji(data, animated=False, video=False):
    if not isinstance(data,bytes) or not 0<len(data)<=MAX_EMOJI_BYTES:
        raise ValueError('emoji size')
    if video:
        if not data.startswith(b'\x1aE\xdf\xa3'):raise ValueError('emoji video')
        return data,'video/webm'
    if animated:
        decoder=zlib.decompressobj(16+zlib.MAX_WBITS)
        decoded=decoder.decompress(data,MAX_EMOJI_BYTES+1)
        if len(decoded)>MAX_EMOJI_BYTES or not decoder.eof:raise ValueError('emoji animation size')
        model=json.loads(decoded)
        if not isinstance(model,dict) or not isinstance(model.get('layers'),list):raise ValueError('emoji animation')
        for key in ('w','h','fr','ip','op'):
            value=model.get(key)
            if not isinstance(value,(int,float)) or not math.isfinite(value):raise ValueError('emoji bounds')
        if not (0<model['w']<=2048 and 0<model['h']<=2048 and 0<model['fr']<=120 and 0<model['op']-model['ip']<=model['fr']*60):
            raise ValueError('emoji bounds')
        # TGS is vector-only. Never resolve remote images or font URLs from a file.
        if any(asset.get('p') or asset.get('u') for asset in model.get('assets',[])):
            raise ValueError('emoji external asset')
        if any(font.get('fPath') for font in (model.get('fonts') or {}).get('list',[])):
            raise ValueError('emoji external font')
        return decoded,'application/json'
    if data.startswith(b'\x89PNG\r\n\x1a\n'):return data,'image/png'
    if data.startswith(b'\xff\xd8\xff'):return data,'image/jpeg'
    if data.startswith(b'RIFF') and data[8:12]==b'WEBP':return data,'image/webp'
    raise ValueError('emoji format')
