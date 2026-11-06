"""Export the current numbered public documents without loading .env or storage."""
import argparse
from html.parser import HTMLParser
from pathlib import Path
import sys

if __package__ in (None, ''):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from public_pages import render_public_page


class DocumentMarkdown(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.main = False
        self.skip = 0
        self.block = None
        self.parts = []
        self.lines = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == 'main':
            self.main = True
        if not self.main:
            return
        if tag == 'details':
            self.skip += 1
        if self.skip:
            return
        if tag in ('h1','h2','h3','p'):
            self.block = tag
            self.parts = []
        elif tag == 'a' and self.block:
            self.parts.append('[')
            self.links.append(dict(attrs).get('href',''))
        elif tag == 'br' and self.block:
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag == 'details' and self.skip:
            self.skip -= 1
            return
        if not self.main or self.skip:
            return
        if tag == 'a' and self.block and self.links:
            self.parts.append('](' + self.links.pop() + ')')
        elif tag == self.block:
            prefix = {'h1':'# ', 'h2':'## ', 'h3':'### ', 'p':''}[tag]
            self.lines.append(prefix + ''.join(self.parts).strip())
            self.block = None
        if tag == 'main':
            self.main = False

    def handle_data(self, data):
        if self.main and not self.skip and self.block:
            self.parts.append(data)


def export_documents(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for page, name in [('privacy','Политика конфиденциальности.md'),('terms','Пользовательское соглашение.md')]:
        parser = DocumentMarkdown()
        parser.feed(render_public_page(page))
        parser.close()
        (folder / name).write_text('\n\n'.join(parser.lines) + '\n', encoding='utf-8')


if __name__ == '__main__':
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('--output',type=Path,default=Path(__file__).resolve().parents[1]/'outputs/legal-documents')
    export_documents(args.parse_args().output)
