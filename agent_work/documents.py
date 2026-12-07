"""Preview project sources, explicitly approved external files and archives."""
import html
import json
import os
from pathlib import Path
import re
import stat
from urllib.parse import quote, unquote, urlsplit
from .project_lifecycle import state
from .store import BoardError


SOURCE_FORMATS = {'.htm': 'html', '.html': 'html', '.markdown': 'markdown', '.md': 'markdown'}
SOURCE_SUFFIXES = SOURCE_FORMATS.keys() | {'.yaml', '.yml', '.ts', '.tsx', '.json', '.py', '.txt'}
SOURCE_LIMIT = 1024 * 1024
EXTERNAL_SOURCES = 'external_document_sources'


def source_format(document):
    return SOURCE_FORMATS.get(Path(document['source']).suffix.lower(), 'text')


def external_sources(db):
    row = db.execute('SELECT value FROM metadata WHERE key=?', (EXTERNAL_SOURCES,)).fetchone()
    return json.loads(row['value']) if row else {}


def allowed_sources(store):
    with store.connect() as db:
        return {'allowed': [{'path': path, 'type': kind} for path, kind in sorted(external_sources(db).items())]}


def change_source_permission(store, path, *, directory=False, revoke=False):
    try:
        given = Path(path).expanduser().absolute()
    except (OSError, RuntimeError, ValueError):
        raise BoardError('미리보기 권한의 경로를 확인해주세요.', 404) from None
    canonical = given
    try:
        # Resolve aliases of parents such as /tmp, while retaining the selected entry itself.
        canonical = (given.resolve(strict=not revoke) if given.name == '..'
                     else given.parent.resolve(strict=not revoke) / given.name)
        if not revoke:
            info = canonical.lstat()
            if directory and not stat.S_ISDIR(info.st_mode):
                raise BoardError('--directory에는 실제 폴더 경로가 필요합니다.')
            if directory and canonical in {Path(canonical.anchor), Path.home().resolve()}:
                raise BoardError('파일시스템 루트나 홈 전체 대신 필요한 문서 폴더를 지정해주세요.')
            if not directory and (not stat.S_ISREG(info.st_mode) or canonical.suffix.lower() not in SOURCE_SUFFIXES):
                raise BoardError('미리보기를 지원하는 일반 파일을 지정해주세요.')
            if not directory and info.st_size > SOURCE_LIMIT:
                raise BoardError('1MB를 초과하는 근거 파일은 열 수 없습니다.')
    except (OSError, RuntimeError, ValueError):
        if not revoke:
            raise BoardError('미리보기 권한의 경로를 확인해주세요.', 404) from None
    with store.connect() as db:
        if store.readonly or state(db)['status'] != 'active':
            raise BoardError('보관 프로젝트는 읽기 전용입니다.', 409)
        db.execute('BEGIN IMMEDIATE')
        sources = external_sources(db)
        key = str(canonical)
        if revoke:
            if str(given) in sources:
                key = str(given)
            if key not in sources:
                raise BoardError('이 프로젝트에 등록된 미리보기 권한을 찾을 수 없습니다.', 404)
            kind = sources.pop(key)
        else:
            kind = 'directory' if directory else 'file'
            sources[key] = kind
        db.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)',
                   (EXTERNAL_SOURCES, json.dumps(sources, ensure_ascii=False, sort_keys=True)))
    return {'path': key, 'type': kind}


def requested_under_root(requested, target, root):
    tail = target.relative_to(root)
    if len(tail.parts) >= len(requested.parts):
        return False
    entry = requested.parents[len(tail.parts) - 1] if tail.parts else requested
    # An alias may precede the permission root, but cannot replace it or a child.
    try:
        return requested.relative_to(entry) == tail and entry.parent.resolve() / entry.name == root
    except (OSError, RuntimeError):
        return False


def external_target_allowed(store, requested, target):
    if not requested.is_absolute() or '..' in requested.parts:
        return False
    with store.connect() as db:
        sources = external_sources(db)
    for path, kind in sources.items():
        root = Path(path)
        if (target == root or (kind == 'directory' and target.is_relative_to(root))) and requested_under_root(requested, target, root):
            return True
    return False


def read_source(target):
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory_fd = os.open(target.anchor, directory_flags)
    try:
        for part in target.parts[1:-1]:
            child = os.open(part, directory_flags, dir_fd=directory_fd)
            os.close(directory_fd)
            directory_fd = child
        fd = os.open(target.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise BoardError('근거 파일을 찾을 수 없습니다.', 404)
            if info.st_size > SOURCE_LIMIT:
                raise BoardError('1MB를 초과하는 근거 파일은 열 수 없습니다.', 404)
            with os.fdopen(fd, 'rb', closefd=False) as stream:
                raw = stream.read(SOURCE_LIMIT + 1)
                if len(raw) > SOURCE_LIMIT:
                    raise BoardError('1MB를 초과하는 근거 파일은 열 수 없습니다.', 404)
        finally:
            os.close(fd)
        return raw.decode('utf-8')
    finally:
        os.close(directory_fd)


def project_source_roots(workspace, project):
    roots = [(workspace / root).resolve() for root in project['source_roots']]
    return [root for root in roots if root.is_relative_to(workspace)]


def source_document(store, project, key):
    workspace=Path(project['workspace']).resolve()
    if key.startswith('archive:'):
        return store.document(key.removeprefix('archive:'))
    requested=Path(key)
    try:
        target=(workspace/requested).resolve()
    except (OSError, RuntimeError, ValueError):
        raise BoardError('근거 경로를 확인해주세요.', 404) from None
    allowed = project_source_roots(workspace, project)
    local = any(target.is_relative_to(root) for root in allowed)
    if local and requested.is_absolute() and not requested.is_relative_to(workspace):
        local = requested_under_root(requested, target, workspace)
    external = not local and external_target_allowed(store, requested, target)
    if not local and not external:
        reason='이 파일은 프로젝트에 허용된 근거 경로 밖에 있습니다.'
        if requested.is_absolute():
            reason += ' 외부 파일은 tack document allow PATH로 허용할 수 있습니다.'
    elif target.suffix.lower() not in SOURCE_SUFFIXES and (not local or target not in allowed):
        reason='이 형식의 근거 파일은 열 수 없습니다.'
    else:
        try:
            return {'id':None,'source':str(target),'title':target.name,'text':read_source(target)}
        except BoardError as error:
            reason=str(error)
        except FileNotFoundError:
            reason='근거 파일을 찾을 수 없습니다.'
        except (OSError, UnicodeError):
            reason='근거 파일을 읽을 수 없습니다.'
    try:
        return store.document(str(target))
    except BoardError:
        raise BoardError(reason,404) from None


def reference_links(store, project, document):
    links=[]
    workspace=Path(project['workspace']).resolve()
    local_roots=project_source_roots(workspace, project)
    targets=re.findall(r'\[[^\]\n]*\]\(([^)\n]+)\)',document['text'])
    targets.extend(match+'.md' if not match.endswith('.md') else match for match in re.findall(r'\[\[([^\]|#]+)(?:[^\]]*)\]\]',document['text']))
    for raw in dict.fromkeys(targets):
        raw=raw.strip('<>')
        parsed=urlsplit(raw)
        if parsed.scheme in {'http','https'}:
            links.append((raw,raw));continue
        if parsed.scheme or not parsed.path:continue
        target=os.path.normpath(Path(document['source']).parent / unquote(parsed.path))
        try:
            item=source_document(store,project,str(target))
        except (BoardError,OSError):
            continue
        target=Path(item['source'])
        key=target.relative_to(workspace) if any(target.is_relative_to(root) for root in local_roots) else target
        url=(f'/documents/{item["id"]}' if item['id'] else '/source?path='+quote(str(key)))
        url+=('&' if '?' in url else '?')+'project='+quote(project['id'])
        links.append((raw,url))
    return links


def render_document(store,project,document):
    escape=html.escape
    project_id=quote(project['id'])
    links=reference_links(store,project,document)
    related='<h2>참조 문서</h2><ul>'+''.join(f'<li><a href="{escape(url,quote=True)}">{escape(label)}</a></li>' for label,url in links)+'</ul>' if links else ''
    command=f'<p>CLI: <code>tack document show {escape(document["id"])}</code></p>' if document['id'] else ''
    return ('<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{escape(document["title"])}</title><link rel="icon" href="/favicon.svg" type="image/svg+xml" sizes="any"><script src="/theme.js"></script><link rel="stylesheet" href="/dashboard.css"><script src="/common.js" defer></script></head><body><main class="session-layout">'
        f'<nav><a href="/?project={project_id}">작업 보드</a><a href="/documents?project={project_id}">보관 문서</a></nav>'
        f'<h1>{escape(document["title"])}</h1><p>원래 경로: {escape(document["source"])}</p>{command}'
        f'<p>원문 기록입니다. 과거 진행·검증 표시는 현재 상태를 의미하지 않습니다.</p>{related}<pre>{escape(document["text"])}</pre></main></body></html>').encode()


def render_index(store,project):
    escape=html.escape
    rows=''.join(f'<li><a href="/documents/{d["id"]}?project={quote(project["id"])}">{escape(d["title"])}</a> · {escape(d["kind"])}<p>{escape(d["source"])}</p></li>' for d in store.documents())
    return ('<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>보관 문서</title><link rel="icon" href="/favicon.svg" type="image/svg+xml" sizes="any"><script src="/theme.js"></script><link rel="stylesheet" href="/dashboard.css"><script src="/common.js" defer></script></head><body><main class="session-layout">'
        f'<a href="/?project={quote(project["id"])}">작업 보드</a><h1>보관 문서</h1><p>이관한 원문과 과거 기록. 현재 작업 상태는 작업 보드에서 확인하세요.</p><ul>{rows}</ul></main></body></html>').encode()


def rewrite_references(text, source, archived, project_id, workspace):
    """Replace references to explicitly selected originals, preserving unrelated text."""
    source=Path(source).resolve()
    workspace=Path(workspace).resolve()
    by_name={}
    for path,doc_id in archived.items():
        by_name.setdefault(Path(path).name,[]).append(doc_id)
    def resolve(raw, wiki=False):
        raw=raw.strip('<>')
        parsed=urlsplit(raw)
        if parsed.scheme not in {'','file'} or not parsed.path:
            return None
        value=unquote(parsed.path)
        if wiki and not value.endswith('.md'):value+='.md'
        for target in ((source.parent/value).resolve(),(workspace/value).resolve()):
            if str(target) in archived:return archived[str(target)]
        candidates=by_name.get(Path(value).name,[])
        return candidates[0] if wiki and len(candidates)==1 else None
    def url(doc_id):return f'http://127.0.0.1:8788/documents/{doc_id}?project={quote(project_id)}'
    def link(match):
        target=match[2]
        doc_id=resolve(target)
        return match[1]+url(doc_id)+match[3] if doc_id else match[0]
    text=re.sub(r'(\[[^\]\n]*\]\()([^\)\n]+)(\))',link,text)
    def definition(match):
        doc_id=resolve(match[2])
        return match[1]+url(doc_id) if doc_id else match[0]
    text=re.sub(r'(?m)^(\s*\[[^\]\n]+\]:\s*)(\S+)',definition,text)
    def wiki(match):
        parts=match[1].split('|',1);doc_id=resolve(parts[0].split('#',1)[0],True)
        return '['+(parts[-1] if len(parts)>1 else parts[0])+']('+url(doc_id)+')' if doc_id else match[0]
    text=re.sub(r'\[\[([^\]\n]+)\]\]',wiki,text)
    def code(match):
        doc_id=resolve(match[1])
        return '`archive:'+doc_id+'`' if doc_id else match[0]
    text=re.sub(r'`([^`\n]+)`',code,text)
    def attribute(match):
        doc_id=resolve(html.unescape(match[2]))
        return match[1]+html.escape(url(doc_id),quote=True)+match[3] if doc_id else match[0]
    return re.sub(r'''(?i)(\b(?:href|src)\s*=\s*["'])([^"']+)(["'])''',attribute,text)
