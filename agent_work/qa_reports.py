"""Versioned QA catalog and immutable, project-local test receipts."""

from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import re
from unicodedata import category
from urllib.parse import parse_qsl, unquote, urlsplit

from .project_lifecycle import state
from .store import BoardError, timestamp

KINDS = {'api', 'browser', 'visual', 'manual'}
MODES = {'mock', 'real', 'manual'}
STATUSES = {'passed', 'failed', 'flaky', 'skipped', 'not_selected', 'not_run', 'blocked', 'review_pending'}
UNCLASSIFIED = '미분류'
EVIDENCE_KINDS = {'figma', 'screenshot', 'trace', 'finding', 'reference'}
IDENTIFIER = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:@/-]{0,255}')
TICKET_ID = re.compile(r'[A-Z0-9-]{1,64}')
SENSITIVE_NAME = re.compile(r'(?:^|[-_./])(?:\.env|auth(?:entication|orization)?|credentials?|password|secrets?|storage[-_]?state|cookies?|tokens?|sessions?)(?:$|[-_./])', re.I)
SECRET_VALUE = re.compile(
    r'\bBearer\s+[A-Za-z0-9._+/=-]{8,}|'
    r'\b(?:authorization|set-cookie|cookie|password|[\w-]*(?:token|secret|api[-_]?key))'
    r'["\']?\s*[:=]\s*["\']?[^\s;"\'<>,()]{8,}',
    re.I,
)
SCHEMA = (
    """CREATE TABLE IF NOT EXISTS qa_case_versions (
       case_id TEXT NOT NULL, version TEXT NOT NULL, data TEXT NOT NULL,
       PRIMARY KEY(case_id, version))""",
    """CREATE TABLE IF NOT EXISTS qa_case_heads (
       case_id TEXT PRIMARY KEY, version TEXT NOT NULL, source TEXT NOT NULL,
       observed_at TEXT NOT NULL, observed_run TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS qa_runs (
       run_id TEXT PRIMARY KEY, started_at TEXT NOT NULL, fingerprint TEXT NOT NULL,
       data TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS qa_results (
       run_id TEXT NOT NULL, case_id TEXT NOT NULL, case_version TEXT NOT NULL,
       kind TEXT NOT NULL, mode TEXT NOT NULL, target TEXT NOT NULL, status TEXT NOT NULL, data TEXT NOT NULL,
       PRIMARY KEY(run_id, case_id, kind, mode, target))""",
    "CREATE INDEX IF NOT EXISTS qa_results_case ON qa_results(case_id, kind, mode, target)",
    "CREATE INDEX IF NOT EXISTS qa_runs_started ON qa_runs(started_at DESC, run_id DESC)",
)
ENVELOPE_LIMIT = 32 * 1024 * 1024


def pack(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def object_fields(value, required, optional, field):
    if not isinstance(value, dict) or not required <= value.keys() or value.keys() - required - optional:
        raise BoardError(f'{field} 필드를 확인해주세요.')


def text(value, field, max_length=10000, *, required=False):
    if not isinstance(value, str) or len(value) > max_length or (required and not value.strip()):
        raise BoardError(f'{field} 값을 확인해주세요.')
    if SECRET_VALUE.search(value):
        raise BoardError(f'{field}에서 인증 정보에 해당하는 값을 제거해주세요.')
    return value.strip()


def identifier(value, field):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise BoardError(f'{field} 식별자를 확인해주세요.')
    return value


def option(value, allowed, field):
    if not isinstance(value, str) or value not in allowed:
        raise BoardError(f'{field} 허용 값을 확인해주세요.')
    return value


def items(value, field, maximum):
    if not isinstance(value, list) or len(value) > maximum:
        raise BoardError(f'{field} 목록을 확인해주세요.')
    return value


def date(value, field):
    value = text(value, field, 64, required=True)
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if parsed.tzinfo is None:
            raise ValueError()
        return parsed.astimezone(timezone.utc).isoformat(timespec='microseconds').replace('+00:00', 'Z')
    except (ValueError, OverflowError):
        raise BoardError(f'{field}은 시간대가 있는 ISO 8601이어야 합니다.') from None


def run_data(data):
    keys = {'runId', 'source', 'environment', 'suite', 'codeSha', 'startedAt', 'endedAt', 'sourceHash'}
    object_fields(data, keys, set(), 'run')
    result = {key: identifier(data[key], key) for key in ('runId', 'source')}
    for key in ('environment', 'suite'):
        result[key] = text(data[key], key, 200, required=True)
    for key in ('startedAt', 'endedAt'):
        result[key] = date(data[key], key)
    if result['endedAt'] < result['startedAt']:
        raise BoardError('실행 종료 시각이 시작 시각보다 이릅니다.')
    for key, pattern in (('codeSha', r'(?:[a-fA-F0-9]{7,64})?'), ('sourceHash', r'[a-fA-F0-9]{64}')):
        if not isinstance(data[key], str) or not re.fullmatch(pattern, data[key]):
            raise BoardError(f'{key} 해시를 확인해주세요.')
        result[key] = data[key].lower()
    return result


def page_path(value):
    value = text(value, 'pagePath', 1000)
    parsed = urlsplit(value)
    if value and (not value.startswith('/') or value.startswith('//') or parsed.netloc or '\\' in value
                  or any(SENSITIVE_NAME.search(key) for key, _ in parse_qsl(parsed.query))):
        raise BoardError('pagePath에는 인증 정보 없는 앱 경로를 입력해주세요.')
    return value


def area_name(value, *, allow_unclassified=False):
    area = text(value, 'area', 80, required=True)
    if (not allow_unclassified and area == UNCLASSIFIED) or any(
        category(char).startswith('C') or category(char) in {'Zl', 'Zp'} or char in '<>' for char in value
    ):
        raise BoardError('미분류 표시를 제외한 짧은 업무 영역 이름이 필요합니다.')
    return area


def case_data(data):
    keys = {'caseId', 'version', 'title', 'expected', 'source'}
    object_fields(data, keys, {'pagePath', 'ticketIds', 'area'}, 'case')
    tickets = items(data.get('ticketIds', []), 'ticketIds', 50)
    if any(not isinstance(value, str) or not TICKET_ID.fullmatch(value) for value in tickets):
        raise BoardError('티켓 ID를 확인해주세요.')
    return {
        'caseId': identifier(data['caseId'], 'caseId'),
        'version': text(data['version'], 'version', 160, required=True),
        'source': identifier(data['source'], 'case source'),
        'title': text(data['title'], 'title', 500, required=True),
        'expected': text(data['expected'], 'expected'),
        'pagePath': page_path(data.get('pagePath', '')),
        'ticketIds': sorted(set(tickets)),
        **({'area': area_name(data['area'])} if 'area' in data else {}),
    }


def evidence_ref(value, kind):
    value = text(value, 'evidence ref', 1000)
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise BoardError('근거 경로에 제어 문자를 입력할 수 없습니다.')
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc or value.startswith('//'):
        if (kind != 'figma' or parsed.scheme != 'https' or parsed.netloc not in {'figma.com', 'www.figma.com'}
                or not re.fullmatch(r'/(?:design|file|proto|board)/[A-Za-z0-9]+(?:/[^?#]*)?', parsed.path)
                or parsed.fragment or any(key != 'node-id' or not re.fullmatch(r'[0-9:-]+', val)
                                         for key, val in parse_qsl(parsed.query, keep_blank_values=True))):
            raise BoardError('근거 URL은 인증 정보 없는 HTTPS Figma 링크만 사용할 수 있습니다.')
        return value
    decoded = unquote(value)
    parts = decoded.split('/')
    if (not value or decoded.startswith('/') or '\\' in decoded or parsed.query or parsed.fragment
            or any(part in {'', '.', '..'} for part in parts)
            or ':' in decoded or SENSITIVE_NAME.search(decoded)
            or any(ord(char) < 32 for char in decoded)):
        raise BoardError('근거는 인증 정보 없는 상대 경로 또는 Figma 링크로 등록해주세요.')
    return value


def evidence_list(data):
    result = []
    for item in items(data, 'evidence', 24):
        object_fields(item, {'kind', 'label'}, {'ref'}, 'evidence')
        kind = option(item['kind'], EVIDENCE_KINDS, 'evidence kind')
        label = text(item['label'], 'evidence label', 1000, required=True)
        result.append({'kind': kind, 'label': label,
                       **({'ref': evidence_ref(item['ref'], kind)} if 'ref' in item else {})})
    return result


def attempt_data(data):
    object_fields(data, {'retry', 'status'}, {'durationMs', 'reason', 'failurePoint', 'evidence'}, 'attempt')
    retry = data['retry']
    if type(retry) is not int or not 0 <= retry <= 100:
        raise BoardError('재시도 번호를 확인해주세요.')
    result = {'retry': retry, 'status': option(data['status'], STATUSES, 'attempt status')}
    if 'durationMs' in data:
        duration = data['durationMs']
        if not isinstance(duration, (float, int)) or isinstance(duration, bool) or not 0 <= duration <= 86400000 or not math.isfinite(duration):
            raise BoardError('시도 소요 시간을 확인해주세요.')
        result['durationMs'] = duration
    for key in ('reason', 'failurePoint'):
        result[key] = text(data.get(key, ''), key, 2000)
    result['evidence'] = evidence_list(data.get('evidence', []))
    return result


def result_data(data):
    keys = {'caseId', 'caseVersion', 'kind', 'mode', 'status'}
    object_fields(data, keys, {'target', 'actual', 'reason', 'failurePoint', 'attempts', 'evidence'}, 'result')
    attempts = sorted((attempt_data(item) for item in items(data.get('attempts', []), 'attempts', 50)),
                      key=lambda item: item['retry'])
    if len({item['retry'] for item in attempts}) != len(attempts):
        raise BoardError('같은 결과에 중복된 재시도 번호가 있습니다.')
    return {
        'caseId': identifier(data['caseId'], 'caseId'),
        'caseVersion': text(data['caseVersion'], 'caseVersion', 160, required=True),
        'kind': option(data['kind'], KINDS, 'result kind'),
        'mode': option(data['mode'], MODES, 'result mode'),
        'status': option(data['status'], STATUSES, 'result status'),
        'target': text(data.get('target', ''), 'target', 250),
        'actual': text(data.get('actual', ''), 'actual'),
        'reason': text(data.get('reason', ''), 'reason', 2000),
        'failurePoint': text(data.get('failurePoint', ''), 'failurePoint', 2000),
        'attempts': attempts,
        'evidence': evidence_list(data.get('evidence', [])),
    }


def schema_exists(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='qa_runs'").fetchone() is not None


def begin_write(store, db):
    if store.readonly or state(db)['status'] == 'archived':
        raise BoardError('보관 프로젝트는 읽기 전용입니다.', 409)
    db.execute('BEGIN IMMEDIATE')
    if not schema_exists(db):
        for statement in SCHEMA:
            db.execute(statement)


def case_key(case):
    return case['caseId'], case['version']


def result_key(result):
    return tuple(result[key] for key in ('caseId', 'kind', 'mode', 'target'))


def save_version(db, case, observed_at, run_id, *, import_source=False):
    case_id, version = case_key(case)
    data = pack(case)
    head = db.execute('SELECT * FROM qa_case_heads WHERE case_id=?', (case_id,)).fetchone()
    existing = db.execute('SELECT data FROM qa_case_versions WHERE case_id=? AND version=?', (case_id, version)).fetchone()
    if import_source and case['source'] == 'manual':
        if not existing or existing['data'] != data:
            raise BoardError(f'수동 QA 케이스 {case_id}의 기존 버전과 일치해야 합니다.', 409)
        return
    if head and head['source'] != case['source']:
        raise BoardError(f'QA 케이스 {case_id}의 출처가 기존 케이스와 다릅니다.', 409)
    if existing:
        if existing['data'] != data:
            raise BoardError(f'QA 케이스 {case_id}의 동일 버전에 다른 내용이 있습니다.', 409)
    else:
        db.execute('INSERT INTO qa_case_versions VALUES (?,?,?)', (case_id, version, data))
    if head is None or not import_source or (observed_at, run_id) > (head['observed_at'], head['observed_run']):
        db.execute("""INSERT INTO qa_case_heads VALUES (?,?,?,?,?)
                      ON CONFLICT(case_id) DO UPDATE SET version=excluded.version,
                      observed_at=excluded.observed_at, observed_run=excluded.observed_run""",
                   (case_id, version, case['source'], observed_at, run_id))


def load_import(path, stdin):
    from pathlib import Path

    if path == '-':
        data = stdin.read(ENVELOPE_LIMIT + 1)
    else:
        with Path(path).open('rb') as stream:
            data = stream.read(ENVELOPE_LIMIT + 1)
    if len(data) > ENVELOPE_LIMIT:
        raise BoardError('QA 결과 JSON은 32 MiB 이하여야 합니다.', 413)
    try:
        return json.loads(data)
    except (ValueError, RecursionError):
        raise BoardError('QA 결과 JSON 형식을 확인해주세요.') from None


def import_run(store, incoming, evidence_root=None):
    object_fields(incoming, {'schemaVersion', 'run', 'cases', 'results'}, set(), 'QA 결과')
    if type(incoming['schemaVersion']) is not int or incoming['schemaVersion'] != 1:
        raise BoardError('지원하는 QA 결과 schemaVersion은 1입니다.')
    run = run_data(incoming['run'])
    cases = sorted((case_data(case) for case in items(incoming['cases'], 'cases', 20000)), key=case_key)
    results = sorted((result_data(result) for result in items(incoming['results'], 'results', 40000)), key=result_key)
    if len({case['caseId'] for case in cases}) != len(cases) or len({result_key(result) for result in results}) != len(results):
        raise BoardError('같은 실행에 중복된 QA 케이스나 검증 결과가 있습니다.')
    versions = {case['caseId']: case['version'] for case in cases}
    if any(versions.get(result['caseId']) != result['caseVersion'] for result in results):
        raise BoardError('모든 결과에 해당하는 케이스 버전을 함께 입력해주세요.')
    fingerprint = sha256(pack({'run': run, 'cases': cases, 'results': results}).encode()).hexdigest()
    run_id = run['runId']
    response = {'runId': run_id, 'cases': len(cases), 'results': len(results)}
    with store.connect() as db:
        begin_write(store, db)
        existing = db.execute('SELECT fingerprint FROM qa_runs WHERE run_id=?', (run_id,)).fetchone()
        if existing:
            if existing['fingerprint'] != fingerprint:
                raise BoardError('같은 실행 ID에 다른 QA 결과가 있습니다. 새 실행 ID를 사용해주세요.', 409)
            return {**response, 'status': 'unchanged'}
        for case in cases:
            save_version(db, case, run['startedAt'], run_id, import_source=True)
        if evidence_root is not None:
            from .qa_evidence import snapshot_images
            snapshot_images(db, results, evidence_root)
        db.execute('INSERT INTO qa_runs VALUES (?,?,?,?)', (run_id, run['startedAt'], fingerprint, pack(run)))
        db.executemany('INSERT INTO qa_results VALUES (?,?,?,?,?,?,?,?)', (
            (run_id, result['caseId'], result['caseVersion'], result['kind'], result['mode'],
             result['target'], result['status'], pack(result)) for result in results
        ))
    return {**response, 'status': 'imported'}


def has_area_overlay(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='qa_case_areas'").fetchone() is not None


def classify_cases(store, run_id, incoming):
    identifier(run_id, 'run')
    labels = {}
    for item in items(incoming, '업무 영역 분류', 20000):
        object_fields(item, {'caseId', 'caseVersion', 'area'}, set(), '업무 영역 분류')
        key = (identifier(item['caseId'], 'caseId'), text(item['caseVersion'], 'caseVersion', 160, required=True))
        if key in labels:
            raise BoardError('같은 케이스 버전의 업무 영역 분류가 중복되었습니다.')
        labels[key] = area_name(item['area'])
    with store.connect() as db:
        begin_write(store, db)
        if not db.execute('SELECT 1 FROM qa_runs WHERE run_id=?', (run_id,)).fetchone():
            raise BoardError('QA 실행 기록을 찾을 수 없습니다.', 404)
        members = {tuple(row) for row in db.execute(
            'SELECT DISTINCT case_id,case_version FROM qa_results WHERE run_id=?', (run_id,))}
        if labels.keys() - members:
            raise BoardError('이 QA 실행에 포함된 케이스 버전만 분류할 수 있습니다.', 404)
        if labels and not has_area_overlay(db):
            db.execute('''CREATE TABLE qa_case_areas (
                case_id TEXT NOT NULL, case_version TEXT NOT NULL, area TEXT NOT NULL,
                PRIMARY KEY(case_id,case_version)
            )''')
        pending = []
        for (case_id, version), area in labels.items():
            existing = db.execute('SELECT area FROM qa_case_areas WHERE case_id=? AND case_version=?',
                                  (case_id, version)).fetchone()
            if existing is None:
                pending.append((case_id, version, area))
            elif existing['area'] != area:
                raise BoardError(f'케이스 {case_id}의 이 버전에는 다른 업무 영역이 이미 기록되어 있습니다.', 409)
        if pending:
            db.executemany('INSERT INTO qa_case_areas VALUES (?,?,?)', pending)
    return {'runId': run_id, 'classified': len(pending), 'unchanged': len(labels) - len(pending)}


def save_manual_case(store, incoming):
    object_fields(incoming, {'caseId', 'title', 'expected'}, {'version', 'pagePath', 'ticketIds'}, '수동 QA 케이스')
    case_id = identifier(incoming['caseId'], 'caseId')
    with store.connect() as db:
        begin_write(store, db)
        head = db.execute('SELECT version,source FROM qa_case_heads WHERE case_id=?', (case_id,)).fetchone()
        if head and (head['source'] != 'manual' or incoming.get('version') != head['version']):
            raise BoardError('외부 케이스는 수정할 수 없으며, 수동 케이스 수정에는 최신 버전이 필요합니다.', 409)
        if not head and 'version' in incoming:
            raise BoardError('수정할 수동 QA 케이스가 없습니다.', 404)
        version = str(int(head['version']) + 1) if head else '1'
        case = case_data({**incoming, 'version': version, 'source': 'manual'})
        for ticket in case['ticketIds']:
            if not db.execute('SELECT 1 FROM tasks WHERE id=?', (ticket,)).fetchone():
                raise BoardError(f'프로젝트의 티켓 {ticket}을(를) 찾을 수 없습니다.', 404)
        save_version(db, case, timestamp(), '')
        latest = latest_results(db, [case_id]).get(case_id, [])
    return {'case': {**case, 'latestResults': latest}}


def pagination(limit, offset):
    if type(limit) is not int or type(offset) is not int or not 1 <= limit <= 100 or not 0 <= offset <= 1000000:
        raise BoardError('조회 개수는 1~100, 위치는 0~1,000,000이어야 합니다.')


def page(key, values, total, limit, offset):
    return {key: values, 'total': total, 'limit': limit, 'offset': offset, 'has_more': offset + limit < total}


def latest_results(db, case_ids):
    if not case_ids:
        return {}
    placeholders = ','.join('?' for _ in case_ids)
    rows = db.execute(f"""WITH per_channel AS (
          SELECT r.run_id,r.case_id,r.case_version,r.kind,r.mode,r.target,r.status,u.started_at,
                 json_extract(u.data,'$.environment') AS environment,
                 json_extract(r.data,'$.reason') AS reason,
                 ROW_NUMBER() OVER (
                     PARTITION BY r.case_id,r.kind,r.mode,r.target,json_extract(u.data,'$.environment')
                     ORDER BY u.started_at DESC,r.run_id DESC) AS sequence
          FROM qa_results r JOIN qa_runs u USING(run_id) WHERE r.case_id IN ({placeholders})
        ), recent AS (
          SELECT *, ROW_NUMBER() OVER (
                    PARTITION BY case_id,kind,mode ORDER BY started_at DESC,run_id DESC,target) AS channel_rank
          FROM per_channel WHERE sequence=1
        ), ranked AS (
          SELECT *, ROW_NUMBER() OVER (
                    PARTITION BY case_id ORDER BY channel_rank,started_at DESC,run_id DESC,kind,mode,target) AS rank
          FROM recent
        )
        SELECT run_id,case_id,case_version,kind,mode,target,status,started_at,environment,reason
        FROM ranked WHERE rank<=12 ORDER BY case_id,rank""", case_ids)
    by_case = defaultdict(list)
    for row in rows:
        by_case[row['case_id']].append({
            'runId': row['run_id'], 'environment': row['environment'], 'startedAt': row['started_at'],
            'caseId': row['case_id'], 'caseVersion': row['case_version'], 'kind': row['kind'],
            'mode': row['mode'], 'target': row['target'], 'status': row['status'], 'reason': row['reason'],
        })
    return by_case


def list_cases(store, *, case=None, ticket=None, query='', limit=25, offset=0):
    pagination(limit, offset)
    query = text(query, 'q', 300)
    clauses = []
    params = []
    if case:
        clauses.append('h.case_id=?')
        params.append(identifier(case, 'case'))
    if ticket:
        clauses.append("EXISTS(SELECT 1 FROM json_each(v.data,'$.ticketIds') jt WHERE jt.value=?)")
        params.append(ticket)
    if query:
        clauses.append("(instr(lower(h.case_id),lower(?)) OR instr(lower(json_extract(v.data,'$.title')),lower(?))"
                       " OR instr(lower(json_extract(v.data,'$.pagePath')),lower(?)))")
        params.extend((query,) * 3)
    where = ' WHERE ' + ' AND '.join(clauses) if clauses else ''
    base = 'FROM qa_case_heads h JOIN qa_case_versions v USING(case_id,version)' + where
    with store.connect() as db:
        db.execute('BEGIN')
        if not schema_exists(db):
            return page('cases', [], 0, limit, offset)
        total = db.execute('SELECT COUNT(*) ' + base, params).fetchone()[0]
        cases = [json.loads(row['data']) for row in db.execute(
            'SELECT v.data ' + base + ' ORDER BY h.case_id LIMIT ? OFFSET ?', (*params, limit, offset))]
        recent = latest_results(db, [item['caseId'] for item in cases])
        return page('cases', [{**item, 'latestResults': recent.get(item['caseId'], [])} for item in cases],
                    total, limit, offset)


def list_runs(store, *, limit=25, offset=0):
    pagination(limit, offset)
    with store.connect() as db:
        db.execute('BEGIN')
        if not schema_exists(db):
            return page('runs', [], 0, limit, offset)
        total = db.execute('SELECT COUNT(*) FROM qa_runs').fetchone()[0]
        values = [json.loads(row['data']) for row in db.execute(
            'SELECT data FROM qa_runs ORDER BY started_at DESC, run_id DESC LIMIT ? OFFSET ?', (limit, offset))]
        return page('runs', values, total, limit, offset)


def report(store, run_id, *, view='summary', case=None, area=None, status=None, kind=None, mode=None,
           limit=25, offset=0):
    pagination(limit, offset)
    identifier(run_id, 'run')
    option(view, {'summary', 'detail'}, 'view')
    filters = {}
    if area is not None:
        filters['area'] = area_name(area, allow_unclassified=True)
    for field, value, allowed in (('status', status, STATUSES), ('kind', kind, KINDS), ('mode', mode, MODES)):
        if value is not None:
            filters[field] = option(value, allowed, field)
    base_params = (UNCLASSIFIED, run_id, identifier(case, 'case')) if case else (UNCLASSIFIED, run_id)
    filter_params = (*base_params, *filters.values())
    selection = ' AND '.join(f'{field}=?' for field in filters) or '1'
    sort = 'case_id,kind,mode,target'
    with store.connect() as db:
        db.execute('BEGIN')
        run = db.execute('SELECT data FROM qa_runs WHERE run_id=?', (run_id,)).fetchone() if schema_exists(db) else None
        if not run:
            raise BoardError('QA 실행 기록을 찾을 수 없습니다.', 404)
        overlay = has_area_overlay(db)
        join_overlay = 'LEFT JOIN qa_case_areas a ON a.case_id=r.case_id AND a.case_version=r.case_version' if overlay else ''
        effective_area = f"COALESCE({'a.area, ' if overlay else ''}json_extract(v.data,'$.area'), ?)"
        run_rows = f"""WITH run_rows AS (
            SELECT r.case_id,r.case_version,r.kind,r.mode,r.target,r.status,
                   r.data AS result,v.data AS snapshot,{effective_area} AS area
            FROM qa_results r JOIN qa_case_versions v ON r.case_id=v.case_id AND r.case_version=v.version
            {join_overlay}
            WHERE r.run_id=? {'AND r.case_id=?' if case else ''}
        )"""
        area_counts = defaultdict(dict)
        counts = defaultdict(dict)
        total = action_total = 0
        for row in db.execute(f"{run_rows} SELECT area,kind,mode,status,COUNT(*) AS n FROM run_rows "
                              "GROUP BY area,kind,mode,status ORDER BY area,kind,mode,status", base_params):
            n = row['n']
            area_counts[(row['area'], row['kind'], row['mode'])][row['status']] = n
            if any(row[field] != selected for field, selected in filters.items()):
                continue
            channel = counts[(row['kind'], row['mode'])]
            channel[row['status']] = channel.get(row['status'], 0) + n
            total += n
            if row['status'] != 'passed':
                action_total += n
        actions = []
        for row in db.execute(f"""{run_rows}
                      SELECT case_id,case_version,kind,mode,target,status,area,
                             json_extract(result,'$.reason') AS reason, json_extract(snapshot,'$.title') AS title
                      FROM run_rows WHERE {selection} AND status!='passed'
                      ORDER BY CASE status WHEN 'failed' THEN 0 WHEN 'blocked' THEN 1 WHEN 'flaky' THEN 2
                               WHEN 'review_pending' THEN 3 ELSE 4 END,{sort} LIMIT ? OFFSET ?""",
                              (*filter_params, limit, offset if view == 'summary' else 0)):
            actions.append({
                'caseId': row['case_id'], 'caseVersion': row['case_version'], 'kind': row['kind'],
                'mode': row['mode'], 'target': row['target'], 'status': row['status'],
                'title': row['title'], 'reason': row['reason'], 'area': row['area'],
            })
        response = {
            'run': json.loads(run['data']),
            'groups': [{'kind': kind, 'mode': mode, 'counts': counts[(kind, mode)]} for kind, mode in sorted(counts)],
            'areaGroups': [{'area': area, 'kind': kind, 'mode': mode, 'counts': statuses}
                           for (area, kind, mode), statuses in area_counts.items()],
            'actions': actions,
            'actionTotal': action_total,
        }
        if view == 'summary':
            return {**response, 'total': total, 'limit': limit, 'offset': offset,
                    'has_more': offset + limit < action_total}
        results = [{**json.loads(row['result']), 'case': json.loads(row['snapshot']), 'area': row['area']}
                   for row in db.execute(f"{run_rows} SELECT result,snapshot,area FROM run_rows WHERE {selection} "
                                        f"ORDER BY {sort} LIMIT ? OFFSET ?", (*filter_params, limit, offset))]
        return {**response, **page('results', results, total, limit, offset)}
