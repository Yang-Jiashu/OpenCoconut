"""Keep the official conference links in both user guides in sync with the app."""
import argparse
import sys
import re
from pathlib import Path
from urllib.parse import quote

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.resources import BASE, catalog

START, END = '<!-- venues:begin -->', '<!-- venues:end -->'


def link(label, url):
    target = quote(url, safe=':/?#@!$&*+,;=%-._~')
    return f'[{label}]({target})'


def table(venues, english):
    headers = ('Conference', 'Call for papers', 'Template or author kit', 'Checked') if english else (
        '会议', '征稿通知', '模板或作者包', '核对日期')
    lines = ['| ' + ' | '.join(headers) + ' |', '| --- | --- | --- | --- |']
    for item in venues:
        title = re.sub(r'([\\|<>\[\]])', r'\\\1', ' '.join(item['title'].split()))
        if item['archived']:
            title += ' (archive)' if english else '（往届）'
        cfp = link('CFP', item['cfpUrl']) if item['cfpUrl'] else link(
            'Website' if english else '官网', item['url'])
        url = item['templateUrl']
        template = 'Pending' if english else '待公布'
        if url:
            label = 'LaTeX ZIP' if url.lower().endswith('.zip') else ('Template' if english else '模板入口')
            template = link(label, url)
        lines.append('| ' + ' | '.join([title, cfp, template, item['checked']]) + ' |')
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='fail if a table needs updating')
    args = parser.parse_args()
    venues = catalog(strict=True)['venues']
    venues.sort(key=lambda v: (v['archived'], v['field'] != 'vision', not v['id'].startswith('iccv-')))
    for filename in ('docs/guide.md', 'docs/guide.en.md'):
        path = BASE / filename
        old = path.read_text(encoding='utf-8')
        before, rest = old.split(START)
        _, after = rest.split(END)
        new = before + START + '\n\n' + table(venues, filename.endswith('.en.md')) + '\n\n' + END + after
        if old != new:
            if args.check:
                raise SystemExit(f'{filename} is outdated. Run python tools/sync_venues.py')
            path.write_text(new, encoding='utf-8')


if __name__ == '__main__':
    main()
