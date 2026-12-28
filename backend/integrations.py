"""Explicit, project-scoped import from Zotero Desktop and GitHub synchronization."""
import hashlib
import http.client
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlencode

from . import jobs, workspace


# A confirmation authorizes a particular preview once, for this project only.
_plans = {}
_lock = threading.Lock()
_git_lock = threading.Lock()


def _remember(main, kind, plan):
    token = secrets.token_hex(16)
    with _lock:
        while len(_plans) >= 8:
            del _plans[next(iter(_plans))]
        _plans[token] = (main, kind, time.monotonic() + 600, plan)
    return token


def _consume(main, kind, data):
    token = data.get('token')
    if not isinstance(token, str) or data.get('confirmed') is not True:
        raise ValueError('请先检查变更并确认操作。')
    with _lock:
        entry = _plans.get(token)
        if not entry or entry[:2] != (main, kind) or time.monotonic() > entry[2]:
            raise ValueError('预览已失效，请重新检查。')
        return _plans.pop(token)[3]


def _digest(data):
    return hashlib.sha256(data).hexdigest()


# https://www.zotero.org/support/dev/web_api/v3/local_api
# Read-only, fixed loopback destination. HTTPConnection uses neither configured
# proxies nor redirects. Only bibliographic metadata enters the project.
def _items(**params):
    conn = http.client.HTTPConnection('127.0.0.1', 23119, timeout=6)
    try:
        conn.request('GET', '/api/users/0/items/top?' + urlencode(dict(format='json', **params)),
                     headers={'Zotero-API-Version': '3', 'Accept': 'application/json'})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError('无法读取 Zotero 文献库。请在 Zotero 设置的“高级”中允许本机应用通信。')
        raw = response.read(4 * 1024 * 1024 + 1)
        if len(raw) > 4 * 1024 * 1024:
            raise ValueError('文献数据过大，请缩小检索范围。')
        rows = json.loads(raw)
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError('Zotero 返回的数据格式不正确。')
        return rows
    except (OSError, http.client.HTTPException, json.JSONDecodeError):
        raise ValueError('请启动 Zotero 桌面版，在设置的“高级”中允许本机应用通信。') from None
    finally:
        conn.close()


_KEY = re.compile(r'[A-Z0-9]{8}')
_BLOCK = re.compile(r'(?m)^% OpenCoconut Zotero ([A-Z0-9]{8}) ([0-9a-f]{64})\r?\n'
                    r'(@\w+\{zotero_\1,\r?\n(?:  [^\r\n]*\r?\n)+\})\r?$')
_TYPES = {'journalArticle':'article', 'conferencePaper':'inproceedings', 'book':'book',
          'bookSection':'incollection', 'report':'techreport'}
_ESCAPE = {ord(c): '\\' + c for c in '%&#$_{}'}
_ESCAPE.update({92:r'\textbackslash{}', 126:r'\textasciitilde{}', 94:r'\textasciicircum{}'})


def _records(rows):
    for row in rows:
        rec, key = row.get('data'), row.get('key')
        if not isinstance(rec, dict) or not isinstance(key, str) or not _KEY.fullmatch(key):
            continue
        if not rec.get('title') or rec.get('itemType') in ('note', 'attachment', 'annotation'):
            continue
        creators = [person for person in rec.get('creators', []) if isinstance(person, dict)]
        authors = [p.get('name') or ', '.join(filter(None, [p.get('lastName'), p.get('firstName')]))
                   for p in creators if p.get('creatorType') == 'author']
        year = re.search(r'\b[12]\d{3}\b', str(rec.get('date', '')))
        yield key, rec, ' and '.join(filter(None, authors)), year[0] if year else ''


def _bib(key, rec, authors, year):
    kind = _TYPES.get(rec.get('itemType'), 'misc')
    if rec.get('itemType') == 'thesis':
        level = str(rec.get('thesisType', '')).lower()
        if 'master' in level or '硕士' in level:
            kind = 'mastersthesis'
        elif 'phd' in level or 'doctoral' in level or '博士' in level:
            kind = 'phdthesis'
    fields = dict(title=rec['title'], author=authors, year=year)
    for name in ('volume', 'pages', 'publisher', 'DOI', 'ISBN'):
        fields[name.lower()] = rec.get(name)
    fields['number'] = rec.get('issue') or rec.get('reportNumber')
    fields['journal'] = rec.get('publicationTitle')
    fields['booktitle'] = rec.get('proceedingsTitle') or rec.get('bookTitle')
    fields['school'] = rec.get('university')
    fields['institution'] = rec.get('institution')
    if str(rec.get('url', '')).startswith(('https://', 'http://')):
        fields['url'] = rec['url']
    body = []
    for name, value in fields.items():
        if value:
            text = ' '.join(str(value).split()).translate(_ESCAPE)
            body.append('  ' + name + ' = {' + text + '}')
    return '@' + kind + '{zotero_' + key + ',\n' + ',\n'.join(body) + '\n}'


def _target(main, name):
    path = workspace.location(main, name)
    if path.suffix.lower() != '.bib' or not path.parent.is_dir():
        raise ValueError('请选择项目内的 .bib 文件。')
    if not path.exists():
        return path, None
    if not workspace.editable(path):
        raise ValueError('请选择不超过 8 MiB 的 UTF-8 文献库。')
    return path, path.read_bytes()


def _zotero_preview(main, data):
    name = data.get('path')
    _, raw = _target(main, name)
    text = (raw or b'').decode('utf8')
    blocks = {m[1]: m for m in _BLOCK.finditer(text)}
    keys = list(blocks) if data.get('refresh') is True else data.get('keys')
    if not isinstance(keys, list) or not keys:
        raise ValueError('尚无已关联的文献，请先勾选并导入。')
    if len(keys) > 500 or not all(isinstance(k, str) and _KEY.fullmatch(k) for k in keys):
        raise ValueError('每次最多更新 500 条 Zotero 文献。')
    keys = list(dict.fromkeys(keys))
    newline = '\r\n' if '\r\n' in text else '\n'
    edits, skipped = {}, []
    existing = re.findall(r'(?i)@\w+\s*[{(]\s*zotero_([a-z0-9]{8})\s*,', text)
    existing = [key.upper() for key in existing]
    total = 0
    for start in range(0, len(keys), 50):
        batch = keys[start:start+50]
        items = _items(itemKey=','.join(batch), limit=len(batch))
        exported = {k: _bib(k, rec, a, y) for k, rec, a, y in _records(items) if k in batch}
        for key in batch:
            old, entry = blocks.get(key), exported.get(key)
            if (not entry or existing.count(key) != int(bool(old)) or
                    (old and _digest(old[3].replace('\r\n', '\n').encode()) != old[2])):
                skipped.append(key)
                continue
            digest = _digest(entry.encode())
            if old and old[2] == digest:
                continue
            block = ('% OpenCoconut Zotero ' + key + ' ' + digest + '\n' + entry).replace('\n', newline)
            total += len(block.encode())
            if total > 2 * 1024 * 1024:
                raise ValueError('本次导入超过 2 MiB，请分批导入。')
            edits[key] = block
    token = None
    if edits:
        token = _remember(main, 'zotero', (name, _digest(raw) if raw is not None else None, edits))
    return dict(token=token, path=name, skipped=skipped, changes=[
        dict(key='zotero_' + k, update=k in blocks, entry=v.split('\n', 1)[1]) for k, v in edits.items()])


def _zotero_apply(main, data):
    name, expected, edits = _consume(main, 'zotero', data)
    path, raw = _target(main, name)
    if (_digest(raw) if raw is not None else None) != expected:
        raise ValueError('文献库已变化，请重新预览。')
    text = (raw or b'').decode('utf8')
    newline = '\r\n' if '\r\n' in text else '\n'

    def replace(m):
        block = edits.pop(m[1], None)
        return block + ('\r' if m[0].endswith('\r') else '') if block else m[0]

    text = _BLOCK.sub(replace, text)
    if edits:
        if text:
            text += newline if text.endswith('\n') else newline * 2
        text += (newline * 2).join(edits.values()) + newline
    result = text.encode('utf8')
    if len(result) > workspace.MAX_TEXT:
        raise ValueError('更新后文献库会超过 8 MiB。')
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.opencoconut-', delete=False) as tmp:
        staged = Path(tmp.name)
    try:
        staged.write_bytes(result)
        if raw is None:
            workspace.publish(staged, path)
        else:
            shutil.copymode(path, staged)
            os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)
    jobs.invalidate(main)
    return dict(changed=True, path=name)


# Only standard GitHub clones. Never use a repository's URL as a command,
# credential helper, ssh invocation or upload-pack command.
_REMOTE = re.compile(r'(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)'
                     r'([A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9._-]{0,99})/?')
_CONFIG = re.compile(r'core\.(?:repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|'
                     r'precomposeunicode|symlinks|autocrlf|eol|hookspath|fsmonitor)|'
                     r'branch\..+\.(?:remote|merge|vscode-merge-base|rebase)|remote\.origin\.(?:url|fetch)|'
                     r'user\.(?:name|email)|pull\.(?:rebase|ff)|push\.default|init\.defaultbranch')
_SUFFIXES = set('.tex .bib .bbl .cls .sty .bst .bbx .cbx .clo .ltx .tikz .pgf .txt .md .csv .tsv '
                '.pdf .eps .svg .png .jpg .jpeg .webp .gif .tif .tiff'.split())
_PRIVATE = re.compile(r'(?i)secret|password|credential|private[._ -]?key|api[._ -]?key|'
                      r'(?:^|[/._ -])(?:token|passwd|id_rsa|id_ed25519|env|private)(?:$|[/._ -])')
_SECRET = re.compile(rb'-----BEGIN [^-\r\n]*PRIVATE KEY-----|github_pat_[\w]{20,}|gh[pours]_[\w]{20,}|'
                     rb'sk-(?:proj-)?[a-zA-Z0-9_-]{20,}|AKIA[A-Z0-9]{16}')


def _allowed(name):
    return (len(name) <= 500 and '\\' not in name and not _PRIVATE.search(name) and
            Path(name).suffix.lower() in _SUFFIXES and
            not any(workspace._bad_name(part, True) for part in name.split('/')))


def _exe(name, root):
    found = shutil.which(name)
    if found:
        path = Path(found).resolve()
        if root not in path.parents and (os.name != 'nt' or path.suffix.lower() == '.exe'):
            return str(path)
    raise ValueError('请安装 Git。' if name == 'git' else '请安装 GitHub CLI，并通过 gh auth login 登录 GitHub。')


class _Git:
    def __init__(self, main, tmp):
        self.main, self.root, self.tmp = main, main.parent, Path(tmp)
        meta = self.root / '.git'
        if not meta.is_dir() or workspace.is_link(meta) or self.root.resolve() != self.root:
            raise ValueError('请打开现有本地 Git 克隆根目录中的主 .tex 文件。')
        for child in ['config','HEAD','index','objects','refs','refs/heads','packed-refs','logs']:
            if workspace.is_link(meta / child):
                raise ValueError('不支持链接的 Git 元数据。')
        if any((meta / f).exists() for f in ('MERGE_HEAD','CHERRY_PICK_HEAD','REVERT_HEAD',
                                               'rebase-apply','rebase-merge','objects/info/alternates')):
            raise ValueError('请先在 Git 中完成合并、变基或检查共享对象目录。')
        self.git = _exe('git', self.root)
        self.env = {k:v for k,v in os.environ.items() if not k.upper().startswith(('GIT_', 'GH_'))}
        self.env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_OPTIONAL_LOCKS='0',
                        GIT_LITERAL_PATHSPECS='1', GIT_NO_REPLACE_OBJECTS='1', GIT_ALLOW_PROTOCOL='https',
                        GIT_TERMINAL_PROMPT='0', GH_PROMPT_DISABLED='1', LC_ALL='C')
        # Inspect the local config as a file, from outside the repo, before
        # running anything in it. Reject includes, filters and custom commands.
        conf = meta / 'config'
        if not conf.is_file() or conf.stat().st_size > 128*1024:
            raise ValueError('无法读取本地 Git 配置。')
        raw = self._run(['config','--file',str(conf),'--no-includes','--null','--list'])
        values = {}
        for record in raw.rstrip('\0').split('\0'):
            key, _, val = record.partition('\n')
            if not _CONFIG.fullmatch(key) or key == 'remote.origin.url' and key in values:
                raise ValueError('该仓库有额外 Git 配置，请在外部 Git 客户端中同步。')
            values[key] = val
        match = _REMOTE.fullmatch(values.get('remote.origin.url',''))
        if not match:
            raise ValueError('origin 需为不含令牌的标准 github.com HTTPS 或 SSH 地址。')
        self.repo = re.sub(r'\.git$', '', match[1])
        self.url = 'https://github.com/' + self.repo + '.git'
        self.options = ['-C',str(self.root),'-c','core.hooksPath=' + str(self.tmp/'disabled-hooks'),
                        '-c','core.fsmonitor=false','-c','core.untrackedCache=false',
                        '-c','submodule.recurse=false','-c','gc.auto=0','-c','http.followRedirects=false']
        self.branch = self.run('symbolic-ref','--short','HEAD').strip()
        if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_./-]{0,149}', self.branch):
            raise ValueError('请先切换到常规本地分支。')
        self.ref = 'refs/heads/' + self.branch
        if self.run('symbolic-ref','HEAD').strip() != self.ref or workspace.is_link(meta/self.ref):
            raise ValueError('请先检查本地 Git 分支。')
        self.head = self.run('rev-parse','--verify','HEAD^{commit}').strip()
        self.identity = values

    def _run(self, args, stdin=None, env=None, binary=False):
        try:
            proc = subprocess.run([self.git, *args], cwd=self.tmp, env=env or self.env, timeout=60,
                                  input=stdin or b'', stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except (OSError, subprocess.TimeoutExpired):
            raise ValueError('Git 执行超时或不可用，请检查仓库状态。') from None
        if proc.returncode or len(proc.stdout) > (50 if binary else 4)*1024*1024:
            # Never echo credential-helper diagnostics or arbitrary remote text.
            raise ValueError('Git 操作失败，请检查分支、冲突、网络及 GitHub CLI 登录权限。')
        return proc.stdout if binary else proc.stdout.decode('utf8')

    def run(self, *args, **kwargs):
        return self._run([*self.options, *args], **kwargs)

    def network(self, push=None):
        if shutil.which('gh'):
            gh = Path(_exe('gh', self.root)).as_posix()
            helper = '!' + shlex.quote(gh) + ' auth git-credential'
        else:
            tools = Path(self._run(['--exec-path']).strip())
            helper = next((name for name in ('osxkeychain','manager','libsecret')
                           if (tools/('git-credential-'+name+('.exe' if os.name == 'nt' else ''))).is_file()), '')
            if not helper:
                raise ValueError('请安装 GitHub CLI 并运行 gh auth login，或安装系统 Git 凭证助手。')
        auth = ['-c', 'credential.helper=' + helper, '-c', 'credential.interactive=false']
        if push:
            # Pin the reviewed commit. No force, tags, mirrors or additional refs.
            self.run(*auth, 'push','--no-verify','--no-follow-tags','--recurse-submodules=no',
                     '--', self.url, push + ':' + self.ref)
            return
        self.run(*auth, 'fetch','--no-tags','--no-recurse-submodules','--no-auto-maintenance',
                 '--', self.url, self.ref)
        return self.run('rev-parse','--verify','FETCH_HEAD^{commit}').strip()

    def status(self):
        if (self.run('symbolic-ref','HEAD').strip() != self.ref or
                self.run('rev-parse','--verify','HEAD^{commit}').strip() != self.head):
            raise ValueError('当前分支或提交已变化，请重新检查。')
        raw = self.run('status','--porcelain=v1','-z','--untracked-files=all',
                       '--no-renames','--ignore-submodules=all')
        changes, blocked, staged, tracked = [], 0, False, False
        for row in raw.split('\0'):
            if not row:
                continue
            code, name = row[:2], row[3:]
            tracked |= code != '??'
            if code[0] not in (' ', '?'):
                staged = True
            if (not _allowed(name) or code not in (' M',' D','??') or
                    workspace.is_link(self.root/name) or name == self.main.name and code == ' D'):
                blocked += 1
                continue
            path = workspace.location(self.main, name)
            if code != ' D' and (not path.is_file() or path.stat().st_size > 50*1024*1024):
                blocked += 1
                continue
            changes.append(dict(name=name, status=code.strip()))
        return dict(repo=self.repo, branch=self.branch, head=self.head, files=changes,
                    blocked=blocked, staged=staged, tracked=tracked)

    def changed_paths(self, base, tip, outgoing=False):
        files = self.run('diff','--no-ext-diff','--no-renames','--name-only','-z',base,tip,'--')
        names = [name for name in files.split('\0') if name]
        if not names or len(names) > 500 or not all(_allowed(name) for name in names):
            raise ValueError('提交涉及隐藏、敏感、过大或不支持的变更，请在外部 Git 客户端中核对。')
        for name in names:
            workspace.location(self.main, name)
        entries = self.run('ls-tree','-rz','--long',tip,'--',*names)
        remaining = set(names)
        for row in entries.split('\0'):
            if not row:
                continue
            meta, name = row.split('\t',1)
            mode, kind, _, size = meta.split()
            if mode != '100644' or kind != 'blob' or int(size) > 50*1024*1024:
                raise ValueError('不支持同步链接、可执行文件、子模块或超过 50 MiB 的文件。')
            if name == self.main.name and int(size) > workspace.MAX_TEXT:
                raise ValueError('远端主文件超过编辑器上限。')
            if not outgoing and name == self.main.name:
                self.run('cat-file','blob',tip+':'+name,binary=True).decode('utf8')
            if outgoing and _SECRET.search(self.run('cat-file','blob',tip+':'+name,binary=True)):
                raise ValueError('检测到可能的密钥，请移除敏感内容后再同步。')
            remaining.discard(name)
        if self.main.name in remaining:
            raise ValueError('不能同步会删除主文件的变更。')
        return sorted(names)

    def fingerprint(self, files):
        result, total = {}, 0
        for item in files:
            name = item['name']
            if item['status'] == 'D':
                result[name] = None
                continue
            path = workspace.location(self.main, name)
            total += path.stat().st_size
            if total > 256*1024*1024:
                raise ValueError('待提交文件超过 256 MiB，请分批在外部 Git 中处理。')
            content = path.read_bytes()
            result[name] = _digest(content)
        return result

    def commit(self, names, message):
        # A temporary index includes only the explicitly selected paths.
        idx = dict(self.env, GIT_INDEX_FILE=str(self.tmp/'selected.index'))
        self.run('read-tree',self.head,env=idx)
        self.run('add','-A','--',*names,env=idx)
        tree = self.run('write-tree',env=idx).strip()
        if self.changed_paths(self.head, tree, outgoing=True) != sorted(names):
            raise ValueError('候选变更发生变化，请重新检查。')
        for key in ('name','email'):
            value = self.identity.get('user.'+key)
            if not value:
                trusted = dict(self.env)
                trusted.pop('GIT_CONFIG_GLOBAL')
                try:
                    value = self._run(['config','--global','--no-includes','--get','user.'+key],env=trusted).strip()
                except ValueError:
                    raise ValueError('请先在 Git 中配置 user.name 和 user.email。') from None
            self.env['GIT_AUTHOR_'+key.upper()] = self.env['GIT_COMMITTER_'+key.upper()] = value
        oid = self.run('commit-tree',tree,'-p',self.head,stdin=message.encode('utf8')).strip()
        self.run('update-ref','-m','OpenCoconut commit',self.ref,oid,self.head)
        self.run('reset','--quiet',oid,'--',*names)
        return oid


def _review(repo):
    state = repo.status()
    if state['staged']:
        raise ValueError('暂存区有改动或冲突，请先在 Git 客户端中处理。')
    remote = repo.network()
    plan = dict(state=state, remote=remote)
    view = dict(state, remote=remote, paths=[])
    if remote == repo.head:
        mode = 'push' if state['files'] else 'clean'
        plan['versions'] = repo.fingerprint(state['files'])
    elif repo.run('merge-base',repo.head,remote).strip() == repo.head:
        if state['files'] or state['tracked']:
            raise ValueError('远端有更新，请先在 Git 客户端中保存本地改动并清理工作区。')
        mode = 'pull'
        view['paths'] = repo.changed_paths(repo.head, remote)
    elif repo.run('rev-list','--parents','-n','1',repo.head).strip().split() == [repo.head,remote]:
        # A previous network failure may have left a local commit. Show its
        # exact contents separately; never publish an unreviewed commit chain.
        mode = 'retry'
        view['paths'] = repo.changed_paths(remote, repo.head, outgoing=True)
        view['subject'] = repo.run('log','-1','--format=%s',repo.head).strip()[:300]
    else:
        raise ValueError('分支已分叉或有多条本地提交，请先在外部 Git 客户端中同步。')
    plan['mode'] = view['mode'] = mode
    if mode != 'clean':
        view['token'] = _remember(repo.main, mode, plan)
    return view


def _apply_git(repo, data, file_lock):
    mode = data['kind']
    plan = _consume(repo.main, mode, data)
    if repo.status() != plan['state'] or repo.network() != plan['remote']:
        raise ValueError('本地或远端状态已变化，请重新检查。')
    with file_lock:
        if repo.status() != plan['state']:
            raise ValueError('工作区已变化，请重新检查。')
        if mode == 'pull':
            repo.run('merge','--ff-only','--no-overwrite-ignore','--no-stat',plan['remote'])
            jobs.invalidate(repo.main)
            return dict(changed=True)
        oid = repo.head
        if mode == 'push':
            message, names = data.get('message'), data.get('names')
            if not isinstance(message, str) or not 1 <= len(message.strip()) <= 200:
                raise ValueError('请填写不超过 200 字的提交说明。')
            if (not isinstance(names, list) or not 1 <= len(names) <= 100 or
                    not all(isinstance(n, str) and n in plan['versions'] for n in names)
                    or len(set(names)) != len(names)):
                raise ValueError('请明确选择 1 至 100 个已检查的文件。')
            if repo.fingerprint(plan['state']['files']) != plan['versions']:
                raise ValueError('文件内容已变化，请重新检查。')
            oid = repo.commit(names, message.strip())
    try:
        repo.network(oid)
    except ValueError:
        raise ValueError('本地提交已保留，推送未确认。请检查登录与远端状态后重新检查。') from None
    return dict(changed=False, commit=oid)


def action(main, data, file_lock):
    kind = data.get('kind')
    if kind == 'search':
        q, start = data.get('q', ''), data.get('start', 0)
        if not isinstance(q, str) or len(q) > 200 or type(start) is not int or not 0 <= start <= 100000:
            raise ValueError('检索参数无效。')
        rows = _items(q=q, start=start, limit=25, qmode='titleCreatorYear')
        return dict(more=len(rows) == 25, items=[
            dict(key=k, title=str(r['title'])[:500], author=a[:200], year=y) for k,r,a,y in _records(rows)])
    if kind == 'preview':
        return _zotero_preview(main, data)
    if kind == 'zotero':
        with file_lock:
            return _zotero_apply(main, data)
    if kind not in ('status','review','pull','push','retry'):
        raise ValueError('未知同步操作。')
    with _git_lock, tempfile.TemporaryDirectory() as tmp:
        repo = _Git(main, tmp)
        if kind == 'status':
            return repo.status()
        if kind == 'review':
            return _review(repo)
        return _apply_git(repo, data, file_lock)
