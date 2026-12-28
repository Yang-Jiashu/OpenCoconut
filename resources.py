"""Read the curated catalog as data. No network, imports or code evaluation."""
import datetime
import json
import re
import warnings
from pathlib import Path
from urllib.parse import urlsplit

BASE = Path(__file__).resolve().parent
_SLUG = re.compile(r'[a-z][a-z0-9-]{0,63}')
_ERRORS = (ValueError, TypeError, OSError, RuntimeError, RecursionError, KeyError)


def _text(path):
    if path.resolve() != path or not path.is_file() or path.stat().st_size > 65536:
        raise ValueError('资源必须是 64 KiB 以内的普通 UTF-8 文件')
    return path.read_text(encoding='utf-8').strip()


def _string(value, limit=300):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or '\0' in value:
        raise ValueError('字段为空或超过长度限制')
    return value.strip()


def _entry(slug, title, description):
    if not _SLUG.fullmatch(slug):
        raise ValueError('资源 ID 只能使用小写英文字母、数字和连字符，且须以字母开头')
    return dict(id=slug, title=_string(title, 64), description=_string(description))


def _template(item):
    entry = _entry(item['id'], item['title'], item['description'])
    path = BASE/'templates'/entry['id']/'main.tex'
    if not _text(path):
        raise ValueError('模板主文件为空')
    return dict(entry, language=_string(item['language'], 32), layout=_string(item['layout'], 32))


def _skill(path):
    lines = [s.strip() for s in _text(path).splitlines() if s.strip()]
    header, description, section, *body = lines
    prompt = '\n'.join(body)
    if not header.startswith('# ') or section not in ('## edit', '## review'):
        raise ValueError('请参考 skills/README.md 中的 Skill 格式')
    return dict(_entry(path.stem, header[2:], description), mode=section[3:],
                prompt=_string(prompt, 8000))


def _link(value):
    value = _string(value, 2048)
    url = urlsplit(value)
    if (url.scheme != 'https' or not url.hostname or url.username is not None
            or '\\' in value or re.search(r'[\s\x00-\x1f]', value)):
        raise ValueError('请填写官网的 HTTPS 链接')
    return value


def _venue(path):
    item = json.loads(_text(path))
    entry = _entry(path.stem, item['title'], item['description'])
    checked = datetime.date.fromisoformat(item['checked'])
    rules = item['requirements']
    if not isinstance(rules, list) or not 1 <= len(rules) <= 16:
        raise ValueError('会议要求需包含 1 到 16 条要点')
    field = item.get('field', 'other')
    if field not in ('vision', 'nlp', 'ml', 'ai', 'graphics', 'data', 'other'):
        raise ValueError('不支持的会议领域')
    return dict(entry, field=field, checked=checked.isoformat(),
                requirements=[_string(s) for s in rules], url=_link(item['url']),
                cfpUrl=_link(item['cfpUrl']) if item.get('cfpUrl') is not None else None,
                templateUrl=_link(item['templateUrl']) if item.get('templateUrl') is not None else None)


def _load(inputs, parse, strict):
    entries = {}
    for item in inputs:
        try:
            entry = parse(item)
            if entry['id'] in entries:
                raise ValueError('重复的资源 ID')
            entries[entry['id']] = entry
        except _ERRORS as exc:
            if strict:
                raise ValueError(f'{item}: {exc}') from exc
            warnings.warn(f'跳过无效资源 {item}: {exc}', RuntimeWarning)
    return list(entries.values())


def _mark_archives(venues):
    """Mark older editions only when a newer record exists for the same conference."""
    latest = {}
    for item in venues:
        name, _, year = item['id'].rpartition('-')
        if re.fullmatch('[0-9]{4}', year):
            latest[name] = max(latest.get(name, ''), year)
    for item in venues:
        name, _, year = item['id'].rpartition('-')
        item['archived'] = len(year) == 4 and year.isdigit() and year < latest.get(name, '')
    return venues


def catalog(strict=False):
    """Use strict=True when validating contributions, e.g. in CI."""
    path = BASE/'templates/catalog.json'
    try:
        templates = json.loads(_text(path))
        if not isinstance(templates, list):
            raise ValueError('模板清单必须为数组')
    except _ERRORS as exc:
        if strict:
            raise ValueError(f'{path}: {exc}') from exc
        warnings.warn(f'跳过模板清单 {path}: {exc}', RuntimeWarning)
        templates = []
    folder = BASE/'skills'
    skills = sorted(p for p in folder.glob('*.md') if p.name != 'README.md')
    # Keep the existing default and put newer editions before archive records.
    def venue_order(path):
        name, _, year = path.stem.rpartition('-')
        return (name != 'acl', -int(year) if re.fullmatch('[0-9]{4}', year) else 0, path.stem)

    venues = sorted((folder/'venues').glob('*.json'), key=venue_order)
    return dict(templates=_load(templates, _template, strict),
                skills=_load(skills, _skill, strict), venues=_mark_archives(_load(venues, _venue, strict)))
