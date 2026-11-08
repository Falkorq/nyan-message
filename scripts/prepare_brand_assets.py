"""Copy supplied brand artwork and transcode the supplied avatar; no bot access."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
from xml.etree import ElementTree
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir',required=True,type=Path)
    parser.add_argument('--avatar',required=True,type=Path)
    args=parser.parse_args()
    web=ROOT/'business_tools/web';brand=ROOT/'assets/branding'
    brand.mkdir(parents=True,exist_ok=True)
    originals={}
    for name in ('nyan-message-logo.svg','nyan-message-splash-mobile.svg','nyan-message-splash-desktop.svg'):
        source=args.source_dir/name
        data=source.read_bytes()
        svg=ElementTree.fromstring(data)
        for element in svg.iter():
            if element.tag.split('}')[-1] in ('script','foreignObject'):raise ValueError('Active SVG content')
            for key,value in element.attrib.items():
                if key.split('}')[-1].lower().startswith('on'):raise ValueError('SVG event handler')
                if key.split('}')[-1] in ('href','src') and not value.startswith('#'):raise ValueError('External SVG resource')
        originals[name]=hashlib.sha256(data).hexdigest()
        if name=='nyan-message-logo.svg':
            (web/name).write_bytes(data)
            # Same paths, no background: use the existing light UI ink/accent.
            light=data.replace(b'#fdf8ee',b'#322a43').replace(b'#d5befd',b'#7052a3')
            (web/'nyan-message-logo-light.svg').write_bytes(light)
        else:
            # Supplied splash canvases contain a background rectangle. Runtime
            # copies stay transparent; originals in the asset folder are intact.
            for parent in svg.iter():
                for child in list(parent):
                    if child.get('id')=='splash-bg':parent.remove(child)
            ElementTree.register_namespace('','http://www.w3.org/2000/svg')
            (web/name).write_bytes(ElementTree.tostring(svg,encoding='utf-8'))
    shutil.copyfile(args.avatar,brand/'nyan-message-avatar.png')
    with Image.open(args.avatar) as image:
        if image.width!=image.height:raise ValueError('Expected square avatar')
        image.convert('RGB').resize((512,512),Image.Resampling.LANCZOS).save(web/'nyan-icon.jpg',quality=94,optimize=True)
        image.convert('RGB').resize((64,64),Image.Resampling.LANCZOS).save(web/'nyan-icon.webp',quality=75,method=6)
    assert (web/'nyan-icon.webp').stat().st_size<=3072
    originals['nyan-message-avatar.png']=hashlib.sha256(args.avatar.read_bytes()).hexdigest()
    print(json.dumps({'original_sha256':originals,'icon_bytes':(web/'nyan-icon.webp').stat().st_size},ensure_ascii=False))


if __name__=='__main__':main()
