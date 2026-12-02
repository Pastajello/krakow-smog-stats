"""Wstawia data/krakow.json do web/template.html i zapisuje gotową stronę web/index.html."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
tpl = (ROOT / 'web' / 'template.html').read_text()
data = (ROOT / 'data' / 'krakow.json').read_text()
assert tpl.count('__DATA__') == 1
(ROOT / 'web' / 'index.html').write_text(tpl.replace('__DATA__', data))
print('zapisano web/index.html')
