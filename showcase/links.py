"""Check every link of the website: files, anchors, stylesheets and scripts. Addresses on other sites are only listed.

python -B -X utf8 showcase/links.py"""
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent


class Page(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.ids, self.links, self.dead = [], [], []
        self.feed(path.read_text('utf-8'))

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if 'id' in a:
            self.ids.append(a['id'])
        if tag == 'a' and not a.get('href'):
            self.dead.append(self.getpos()[0])
        self.links += [a[k] for k in ('href', 'src') if a.get(k)]


def check(site=HERE):
    pages, wrong, other, n = {p: Page(p) for p in sorted(site.rglob('*.html'))}, [], set(), 0
    for p, x in pages.items():
        name = p.relative_to(site).as_posix()
        wrong += [(name, 'link without a target', f'line {i}') for i in x.dead]
        wrong += [(name, 'id used twice', i) for i in sorted({i for i in x.ids if x.ids.count(i) > 1})]
        for link in x.links:
            n += 1
            if link.startswith(('http:', 'https:')):
                other.add(link)
                continue
            path, _, anchor = link.partition('#')
            target = (p.parent / unquote(path.split('?')[0])).resolve() if path else p
            if not target.is_file() or not target.is_relative_to(site):
                wrong.append((name, 'missing file', link))
            elif anchor and target in pages and unquote(anchor) not in pages[target].ids:
                wrong.append((name, 'missing anchor', link))
    return len(pages), n, wrong, sorted(other)


if __name__ == '__main__':
    count, n, wrong, other = check()
    print(f'{count} pages, {n} links, {len(wrong)} wrong', *wrong, *(f'other site: {x}' for x in other), sep='\n')
    sys.exit(1 if wrong else 0)
