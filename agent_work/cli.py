"""Headless project/task/session management; all writes use Store."""
import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path
from .projects import by_id, git_value, projects, resolve
from .store import BoardError, Store, CATEGORIES, STATUSES, TEXT_FIELDS, normalize_tags
from .worklists import QUEUES, is_archived, queue_bucket, status_bucket


def emit(value):
    print(json.dumps(value,ensure_ascii=False,separators=(',',':')))


def fields(value, keys):
    return {key: value[key] for key in keys}


def write_result(result, full, key='task'):
    if full:
        return result
    keys = ('id', 'version', 'queue' if key == 'task' else 'status', 'updated_at')
    keys += ('task_id',) if key == 'session' else ('is_archived',)
    return {key: fields(result[key], keys)}


def relation_view(data):
    return {**data,'items':[{k:v for k,v in item.items() if k!='status'} for item in data['items']]}


def task_view(data):
    return {**data,'task':{k:v for k,v in data['task'].items() if k not in {'category','status'}},
            'relationships':relation_view(data['relationships'])}


def search_view(data):
    return {**data,'matches':[{k:v for k,v in item.items() if k not in {'category','status'}} for item in data['matches']]}


def positive(value):
    number=int(value)
    if not 1<=number<=100:
        raise argparse.ArgumentTypeError('1~100 사이의 개수가 필요합니다.')
    return number


def offset(value):
    number=int(value)
    if number<0:raise argparse.ArgumentTypeError('0 이상의 위치가 필요합니다.')
    return number


def choices(value, allowed):
    selected = set(value.split(','))
    if not selected <= allowed:
        raise argparse.ArgumentTypeError('허용 값: ' + ', '.join(sorted(allowed)))
    return selected


def payload(path):
    value=json.loads(sys.stdin.read() if path=='-' else Path(path).read_text())
    if not isinstance(value,dict):
        raise BoardError('JSON 객체가 필요합니다.')
    return value


def parser():
    p=argparse.ArgumentParser(prog='tack',description='프로젝트별 작업·세션 관리. Dashboard는 선택 사항입니다.')
    from . import __version__
    p.add_argument('--version',action='version',version='Tack '+__version__)
    p.add_argument('--workspace',default=str(Path.cwd()))
    p.add_argument('--project',help='전역 프로젝트 ID')
    sub=p.add_subparsers(dest='command',required=True)
    update=sub.add_parser('update',help='초기 설정을 재실행하지 않고 설치본 일괄 갱신');update.add_argument('--source',type=Path,help='개발용 로컬 Tack 소스 폴더')
    init=sub.add_parser('init'); init.add_argument('--local',action='store_true'); init.add_argument('--name'); init.add_argument('--link'); init.add_argument('--source-root',action='append')
    sub.add_parser('projects').add_argument('--all',action='store_true',help='보관 프로젝트 포함')
    project_actions=sub.add_parser('project').add_subparsers(dest='project_action',required=True)
    for action in ('show','archive','restore','delete'):
        item=project_actions.add_parser(action);item.add_argument('id',nargs='?')
        if action!='show':item.add_argument('--version',type=int,required=True)
        if action=='delete':
            item.add_argument('--confirm',required=True,help='삭제할 프로젝트 이름');item.add_argument('--include-backups',action='store_true')
    filters = sub.add_parser('filter', help='프로젝트별 빠른 필터').add_subparsers(dest='filter_action', required=True)
    filters.add_parser('list', help='현재 프로젝트의 빠른 필터 조회')
    pin = filters.add_parser('pin', help='티켓 태그를 빠른 필터에 고정')
    pin.add_argument('tag')
    pin.add_argument('--label', help='표시 이름 (생략 시 기존 이름 유지)')
    filters.add_parser('unpin', help='티켓의 태그는 유지하고 고정 해제').add_argument('tag')
    status=sub.add_parser('status'); status.add_argument('--all',action='store_true')
    status.add_argument('--full',action='store_true',help='기존 상세 목록 출력')
    status.add_argument('--api-only',action='store_true',help='API 요청 항목만 조회')
    status.add_argument('--external-requested',action='store_true',help='외부 이슈 URL이 등록된 티켓만 조회')
    status.add_argument('--tag',type=str.strip,help='이름이 정확히 일치하는 태그만 조회 (대소문자 구분 없음)')
    status.add_argument('--queue',type=lambda value: choices(value,QUEUES),help='업무 목록 · 쉼표 구분')
    status.add_argument('--status',type=lambda value: choices(value, STATUSES),help=argparse.SUPPRESS)
    status.add_argument('--category',type=lambda value: choices(value, CATEGORIES),help=argparse.SUPPRESS)
    status.add_argument('--search',help='ID·제목·작업 내용에서 대소문자 구분 없이 검색')
    status.add_argument('--limit',type=positive,default=3)
    status.add_argument('--offset',type=offset,default=0)
    search=sub.add_parser('search',help='작업·결정·검증·체크포인트 검색')
    search.add_argument('query');search.add_argument('--limit',type=positive,default=5)
    search.add_argument('--queue',type=lambda value: choices(value,QUEUES),help='업무 목록 · 쉼표 구분')
    search.add_argument('--status',type=lambda value: choices(value,STATUSES),help=argparse.SUPPRESS)
    search.add_argument('--category',type=lambda value: choices(value,CATEGORIES),help=argparse.SUPPRESS)
    from .records import KINDS
    search.add_argument('--kind',choices=sorted(KINDS));search.add_argument('--all',action='store_true',help='보관 작업 포함')
    search.add_argument('--all-projects',action='store_true',help='등록된 프로젝트 전체 검색')
    index=sub.add_parser('index',help='기존 기록을 검색 구조로 이관·재색인')
    index.add_argument('--rebuild',action='store_true');index.add_argument('--all-projects',action='store_true')
    record=sub.add_parser('record').add_subparsers(dest='record_action',required=True)
    record_add=record.add_parser('add');record_add.add_argument('task_id');record_add.add_argument('--kind',choices=['decision','verification','note'],required=True)
    body=record_add.add_mutually_exclusive_group(required=True);body.add_argument('--text');body.add_argument('--file',type=Path)
    record_list=record.add_parser('list');record_list.add_argument('task_id');record_list.add_argument('--kind',choices=sorted(KINDS));record_list.add_argument('--section')
    record_list.add_argument('--limit',type=positive,default=5);record_list.add_argument('--offset',type=offset,default=0)
    record_show=record.add_parser('show');record_show.add_argument('id');record_show.add_argument('--full',action='store_true')
    task_map = sub.add_parser('map', help='티켓의 코드 영향 범위와 화면 흐름').add_subparsers(dest='map_action', required=True)
    task_map.add_parser('show').add_argument('task_id')
    map_set = task_map.add_parser('set');map_set.add_argument('task_id');map_set.add_argument('--json',dest='input',required=True)
    qa = sub.add_parser('qa', help='QA 케이스와 실행 보고서').add_subparsers(dest='qa_action', required=True)
    qa_import = qa.add_parser('import', help='버전이 지정된 QA 결과 JSON 가져오기')
    qa_import.add_argument('path', help='QA 결과 JSON 파일 또는 표준 입력(-)')
    qa_import.add_argument('--evidence-root', type=Path, help='스크린샷 참조가 가리키는 로컬 산출물 폴더')
    qa_classify = qa.add_parser('classify', help='실행에 포함된 QA 케이스 버전의 업무 영역 기록')
    qa_classify.add_argument('run_id')
    qa_classify.add_argument('path', help='업무 영역 분류 JSON 배열 파일 또는 표준 입력(-)')
    qa_cases = qa.add_parser('cases')
    qa_cases.add_argument('--case'); qa_cases.add_argument('--ticket'); qa_cases.add_argument('--search', default='')
    qa_runs = qa.add_parser('runs')
    qa_report = qa.add_parser('report')
    qa_report.add_argument('run_id'); qa_report.add_argument('--case'); qa_report.add_argument('--detail', action='store_true')
    for field in ('area', 'status', 'kind', 'mode'):
        qa_report.add_argument(f'--{field}')
    for command in (qa_cases, qa_runs, qa_report):
        command.add_argument('--limit', type=positive, default=25)
        command.add_argument('--offset', type=offset, default=0)
    task=sub.add_parser('task').add_subparsers(dest='action',required=True)
    add=task.add_parser('add'); add.add_argument('title'); add.add_argument('--category',default='task',help=argparse.SUPPRESS); add.add_argument('--page',type=str.strip,help='UI 페이지 경로 또는 http(s) 주소'); add.add_argument('--api-request',action='store_true',help='API 요청 표식'); add.add_argument('--parent',help='상위 작업 ID'); add.add_argument('--queue',choices=sorted(QUEUES),help='업무 목록'); add.add_argument('--json',dest='input')
    add.add_argument('--tag', action='append', help='티켓 태그 (여러 번 지정 가능)')
    show=task.add_parser('show'); show.add_argument('id');show.add_argument('--full',action='store_true');show.add_argument('--section')
    update=task.add_parser('update'); update.add_argument('id'); update.add_argument('--json',dest='input',required=True)
    start=task.add_parser('start'); start.add_argument('id'); start.add_argument('--version',required=True,type=int)
    related=task.add_parser('relations',help='상위·하위·선행·중복·통합·관련 작업 조회')
    related.add_argument('id');related.add_argument('--limit',type=positive,default=10);related.add_argument('--offset',type=offset,default=0)
    from .relations import KINDS as RELATION_KINDS
    for action in ('link','unlink'):
        relation=task.add_parser(action);relation.add_argument('id');relation.add_argument('target')
        relation.add_argument('--type',dest='relation_type',choices=sorted(RELATION_KINDS),required=True)
        relation.add_argument('--version',type=int,required=True);relation.add_argument('--full',action='store_true')
    check=sub.add_parser('checkpoint'); check.add_argument('task_id'); check.add_argument('--session'); check.add_argument('--json',dest='input',required=True)
    resume=sub.add_parser('resume'); resume.add_argument('task_id'); resume.add_argument('--session')
    for command in (add, update, start, check, resume):
        command.add_argument('--full',action='store_true',help='요약 대신 전체 결과 출력')
    sessions=sub.add_parser('sessions'); sessions.add_argument('--all',action='store_true');sessions.add_argument('--full',action='store_true');sessions.add_argument('--limit',type=positive,default=10);sessions.add_argument('--offset',type=offset,default=0)
    document=sub.add_parser('document').add_subparsers(dest='document_action',required=True)
    document.add_parser('list')
    show_document=document.add_parser('show'); show_document.add_argument('key')
    import_document=document.add_parser('import'); import_document.add_argument('path'); import_document.add_argument('--kind',default='work',choices=['work','session','legacy_global'])
    allow_document=document.add_parser('allow',help='현재 프로젝트에서 외부 근거 파일 미리보기 허용')
    allow_document.add_argument('path'); allow_document.add_argument('--directory',action='store_true',help='선택한 폴더 아래의 문서 허용')
    revoke_document=document.add_parser('revoke',help='현재 프로젝트의 외부 미리보기 권한 해제')
    revoke_document.add_argument('path')
    document.add_parser('allowed',help='현재 프로젝트의 외부 미리보기 허용 경로 조회')
    sub.add_parser('backup')
    app = sub.add_parser('app', help='macOS 대시보드 앱').add_subparsers(dest='app_action', required=True)
    install = app.add_parser('install', help='현재 프로젝트를 기본값으로 Tack.app 설치')
    install.add_argument('--port', type=int, default=8788)
    install.add_argument('--no-dock', action='store_true', help='Dock에 추가하지 않음')
    dash=sub.add_parser('dashboard'); dash.add_argument('--port',type=int,default=8788)
    migrate=sub.add_parser('migrate'); migrate.add_argument('--board',type=Path,required=True)
    migrate.add_argument('--notes',type=Path,action='append',default=[]); migrate.add_argument('--active-note',type=Path,action='append',default=[])
    hook=sub.add_parser('hook');hook.add_argument('--json',dest='input',default='-')
    bind=sub.add_parser('bind');bind.add_argument('thread');bind.add_argument('task_id');bind.add_argument('--from-task',dest='expected_task')
    sub.add_parser('doctor')
    usage=sub.add_parser('usage',help='수집된 실행 사용량 조회');usage.add_argument('--goal');usage.add_argument('--role');usage.add_argument('--full',action='store_true',help='최근 100개 실행 내역 포함')
    return p


def run(args):
    if args.command=='update':
        from .update import update
        result=update(args.source);emit(result)
        if result.get('errors'):raise BoardError('일부 설치본 업데이트에 실패했습니다. 출력의 errors를 확인해주세요.',409)
        return
    if args.command=='hook':
        from .tracking import hook_command
        return emit(hook_command(payload(args.input)))
    if args.command=='projects':
        return emit(projects(args.all))
    if args.command=='project':
        from .project_lifecycle import preview, change
        project=by_id(args.id) if args.id else by_id(args.project) if args.project else resolve(args.workspace)
        if args.project_action=='show':return emit(preview(project))
        data={'version':args.version}
        if args.project_action=='delete':data.update(confirmation=args.confirm,include_backups=args.include_backups)
        return emit(change(project,args.project_action,data))
    if args.command in {'search','index'} and args.all_projects:
        results=[];errors=[]
        from .records import Records
        for item in projects(getattr(args,'all',False)):
            try:
                if args.command=='index':
                    if item.get('status')=='archived':
                        results.append({'project':item['id'],'status':'readonly'});continue
                    result=Records(Store(item['db_path'])).ensure(args.rebuild)
                else:
                    result=Records(Store(item['db_path'],readonly=True)).search(args.query,args.limit,args.status,args.category,args.kind,args.all,args.queue)
                results.append({'project':fields(item,('id','name')),**result})
            except (BoardError,OSError,sqlite3.Error) as error:
                errors.append({'project':item['id'],'error':str(error)})
        if args.command=='index':
            emit({'projects':results,'errors':errors})
            if errors:raise BoardError('일부 프로젝트 색인에 실패했습니다. errors를 확인해주세요.',409)
            return
        matches=[{**m,'project':r['project']} for r in results for m in search_view(r)['matches']]
        matches.sort(key=lambda m:(sum(t.casefold() in m['title'].casefold() for t in args.query.split()),m['created_at']),reverse=True)
        return emit({'query':args.query,'matches':matches[:args.limit],'has_more':len(matches)>args.limit or any(r['has_more'] for r in results),'errors':errors})
    try:
        project=by_id(args.project) if args.project else resolve(args.workspace,create=args.command in {'init','migrate'} or (args.command=='task' and args.action=='add'),
            local=getattr(args,'local',False),name=getattr(args,'name',None),link=getattr(args,'link',None),source_roots=getattr(args,'source_root',None))
    except BoardError as error:
        if args.command not in ("dashboard", "app") or args.project or error.status != 404:
            raise
        available = projects()
        if not available:
            raise
        project = available[0]
    if args.command == 'app':
        from .mac_app import install
        return emit(install(project, args.port, dock=not args.no_dock))
    if args.command=='migrate':
        from .migration import migrate
        return emit(migrate(project,args.board,args.notes,args.active_note))
    readonly=args.command in {'status','resume','sessions','doctor','usage','search'} or (args.command=='record' and args.record_action!='add') or (args.command=='document' and args.document_action in {'list','show','allowed'}) or (args.command=='task' and args.action in {'show','relations'})
    if args.command == 'filter' and args.filter_action == 'list':
        readonly = True
    if args.command == 'map' and args.map_action == 'show':readonly=True
    if args.command == 'qa' and args.qa_action not in {'import', 'classify'}:readonly=True
    from .project_lifecycle import read
    if not readonly and args.command!='dashboard' and read(project['db_path'])['status']=='archived':raise BoardError('보관 프로젝트는 읽기 전용입니다. project restore로 복원해주세요.',409)
    store=Store(project['db_path'],readonly=readonly)
    if args.command == 'filter':
        from .quick_filters import edit_filter, read_filters
        if args.filter_action == 'list':
            return emit(read_filters(store))
        return emit(edit_filter(store, args.tag, unpin=args.filter_action == 'unpin',
                                label=getattr(args, 'label', None)))
    if args.command in {'bind','doctor'}:
        from .tracking import Tracker
        tracker=Tracker(store,project['workspace'])
        if args.command=='bind':
            tracker.bind(args.thread,args.task_id,args.expected_task);return emit({'thread_id':args.thread,'task_id':args.task_id})
        return emit({'workspace':project['workspace'],'data_path':str(store.path),'received_hook_events':len(tracker.overview()['observations'])})
    if args.command=='init': return emit(project)
    if args.command == 'map':
        from .task_map import get_map, set_map
        if args.map_action == 'show':
            return emit(get_map(store, project['workspace'], args.task_id))
        return emit(set_map(store, project['workspace'], args.task_id, payload(args.input)))
    if args.command == 'qa':
        from .qa_reports import classify_cases, import_run, list_cases, list_runs, load_import, report
        if args.qa_action in {'import', 'classify'}:
            data = load_import(args.path, getattr(sys.stdin, 'buffer', sys.stdin))
            if args.qa_action == 'classify':
                return emit(classify_cases(store, args.run_id, data))
            return emit(import_run(store, data, args.evidence_root))
        if args.qa_action == 'cases':
            return emit(list_cases(store, case=args.case, ticket=args.ticket, query=args.search,
                                   limit=args.limit, offset=args.offset))
        if args.qa_action == 'runs':
            return emit(list_runs(store, limit=args.limit, offset=args.offset))
        return emit(report(store, args.run_id, case=args.case, view='detail' if args.detail else 'summary',
                           area=args.area, status=args.status, kind=args.kind, mode=args.mode,
                           limit=args.limit, offset=args.offset))
    if args.command=='document':
        if args.document_action=='list': return emit({'documents':store.documents()})
        if args.document_action=='import': return emit(store.archive_document(args.path,args.kind))
        from .documents import allowed_sources, change_source_permission, source_document
        if args.document_action=='allowed':return emit(allowed_sources(store))
        if args.document_action=='allow':return emit(change_source_permission(store,args.path,directory=args.directory))
        if args.document_action=='revoke':return emit(change_source_permission(store,args.path,revoke=True))
        return emit(source_document(store,project,args.key if not args.key.startswith('DOC-') else 'archive:'+args.key))
    if args.command=='usage':
        from .usage import Usage
        result=Usage(store).overview(args.goal,args.role)
        if not args.full:result.pop('runs')
        return emit(result)
    from .records import Records, bounded
    records=Records(store)
    if args.command=='index':return emit(records.ensure(args.rebuild))
    if args.command=='search':return emit({'project':fields(project,('id','name')),**search_view(records.search(args.query,args.limit,args.status,args.category,args.kind,args.all,args.queue))})
    if args.command=='record':
        if args.record_action=='add':
            text=args.text if args.text is not None else args.file.read_text()
            return emit(records.add(args.task_id,args.kind,text))
        if args.record_action=='list':return emit(records.list(args.task_id,args.kind,args.section,args.limit,args.offset))
        return emit(records.show(args.id,args.full))
    if args.command=='status':
        tasks=store.all() if args.full or args.search else records.heads()
        if args.queue:
            tasks=[t for t in tasks if queue_bucket(t) in args.queue]
        elif args.status:
            tasks=[t for t in tasks if status_bucket(t) in args.status]
        elif not args.all:
            tasks=[t for t in tasks if queue_bucket(t) not in {'done','archived'}]
        if args.category:
            tasks=[t for t in tasks if t['category'] in args.category]
        if args.api_only:
            tasks=[t for t in tasks if t['is_api_request']]
        if args.external_requested:
            tasks=[t for t in tasks if t['external_issue_url']]
        if args.tag is not None:
            if not args.tag:
                raise BoardError('조회할 태그 이름을 입력해주세요.')
            tag=args.tag.casefold()
            tasks=[t for t in tasks if any(value.casefold()==tag for value in t['tags'])]
        if args.search:
            term=args.search.casefold()
            tasks=[t for t in tasks if any(term in t[key].casefold() for key in TEXT_FIELDS | {'id'})]
        sessions=store.sessions(args.all)
        if args.api_only or args.external_requested or args.tag is not None or args.queue or args.status or args.category or args.search:
            ids={t['id'] for t in tasks}
            sessions=[r for r in sessions if r['task_id'] in ids]
        task_keys=('id','title','queue','is_api_request','is_archived','version','blocked_by')
        session_keys=('id','task_id','status','branch','version','updated_at')
        if args.full:
            return emit({'project':project,'tasks':[fields(t,task_keys+('page_path','external_issue_url','category','status','next_action','tags')) for t in tasks],
                         'sessions':[fields(r,('id','task_id','status','branch','next_action','updated_at')) for r in sessions]})
        buckets=[queue_bucket(task) for task in tasks]
        counts={queue:buckets.count(queue) for queue in sorted(set(buckets))}
        return emit({'project':fields(project,('id','name','version')),'counts':counts,
                     'tasks':[{**fields(t,task_keys),**({'tags':t['tags']} if t['tags'] else {}),'page_path':bounded(t['page_path'],240),'truncated_fields':['page_path'] if len(t['page_path'])>240 else []} for t in sorted(tasks,key=lambda t:(t['queue']=='in_progress',t['updated_at']),reverse=True)[args.offset:args.offset+args.limit]],'sessions':[fields(r,session_keys) for r in sessions[:args.limit]],'total_tasks':len(tasks),'total_sessions':len(sessions),'limit':args.limit,'offset':args.offset,'has_more':args.offset+args.limit<len(tasks) or args.limit<len(sessions)})
    if args.command=='task':
        if args.action=='relations':return emit(relation_view(store.relationships(args.id,args.limit,args.offset)))
        if args.action in {'link','unlink'}:return emit(write_result(store.link(args.id,args.target,args.relation_type,args.version,args.action=='unlink'),args.full))
        if args.action=='show':
            if args.section:
                rows=records.list(args.id,section=args.section,limit=1)['records']
                if not rows:raise BoardError('해당 본문 레코드가 없습니다.',404)
                return emit(records.show(rows[0]['id'],args.full))
            return emit(store.detail(args.id) if args.full else task_view(records.overview(args.id)))
        if args.action == 'add':
            data = {'title': args.title, 'category': args.category}
            if args.input:
                data.update(payload(args.input))
            if args.tag:
                data['tags'] = normalize_tags(data.get('tags', [])) + args.tag
            if args.parent:
                data['parent_id'] = args.parent
            if args.queue:
                data['queue'] = args.queue
            if args.api_request:
                data['is_api_request'] = True
            if args.page is not None:
                data['page_path'] = args.page
            return emit(write_result(store.write(data), args.full))
        if args.action=='update': return emit(write_result(store.write(payload(args.input),args.id),args.full))
        task=store.detail(args.id)['task']
        if task['status']=='done' or is_archived(task): raise BoardError('완료·보관된 작업은 명시적으로 상태를 수정한 뒤 시작하세요.')
        if any(store.detail(key)['task']['status']!='done' for key in task['blocked_by']): raise BoardError('미완료 선행 작업이 있습니다.')
        return emit(write_result(store.write({'version':args.version,**({'category':task['queue'],'status':'in_progress','is_api_request':task['is_api_request']} if task['queue'] in {'qa','issue'} else {'queue':'in_progress'}),'note':'작업 시작'},args.id),args.full))
    if args.command=='checkpoint':
        data=payload(args.input)
        data.setdefault('workspace',project['workspace'])
        data.setdefault('branch',git_value(project['workspace'],'branch','--show-current'))
        data.setdefault('thread_id',os.environ.get('CODEX_THREAD_ID',''))
        data.setdefault('agent','codex' if os.environ.get('CODEX_THREAD_ID') else 'cli')
        data['task_id']=args.task_id
        return emit(write_result(store.checkpoint(data,args.session),args.full,'session'))
    if args.command=='resume':
        if args.full:return emit(store.resume(args.task_id,args.session))
        result=task_view(records.overview(args.task_id))
        sessions=store.sessions()
        if args.session:
            selected=store.session(args.session)['session']
            if selected['task_id']!=args.task_id:raise BoardError('작업에 연결되지 않은 세션입니다.')
            sessions=[selected]
        sessions=[r for r in sessions if r['task_id']==args.task_id]
        result['sessions']=[{**fields(r,('id','task_id','version','status')), 'goal':bounded(r['goal'],240),'next_action':bounded(r['next_action'],480),'decisions':bounded(r['decisions'],480),'truncated_fields':[k for k,n in (('goal',240),('next_action',480),('decisions',480)) if len(r[k])>n]} for r in sessions[:3]]
        result['total_sessions']=len(sessions)
        heads={t['id']:t for t in records.heads()}
        result['dependencies']=[fields(heads[key],('id','title','queue','is_archived','version')) for key in result['task']['blocked_by']]
        return emit(result)
    if args.command=='sessions':
        sessions=store.sessions(args.all)
        if args.full:return emit({'sessions':sessions})
        return emit({'sessions':[{**fields(r,('id','task_id','status','version','updated_at')), 'goal':bounded(r['goal'],160),'next_action':bounded(r['next_action'],240),'truncated_fields':[k for k,n in (('goal',160),('next_action',240)) if len(r[k])>n]} for r in sessions[args.offset:args.offset+args.limit]],'total':len(sessions),'offset':args.offset,'has_more':args.offset+args.limit<len(sessions)})
    if args.command=='backup': return emit({'backup':str(store.backup())})
    if args.command=='dashboard':
        from .http import BoardServer
        try:
            server = BoardServer(('127.0.0.1', args.port), store, project)
        except OSError as error:
            import errno
            from http.client import HTTPConnection
            if error.errno != errno.EADDRINUSE:
                raise
            connection = HTTPConnection("127.0.0.1", args.port, timeout=3)
            try:
                connection.request("GET", "/api/context")
                response = connection.getresponse()
                info = json.loads(response.read(1024 * 1024))
                if response.status != 200 or not isinstance(info, dict) or "projects" not in info:
                    raise error
                url = f"http://127.0.0.1:{args.port}/"
                if any(row["id"] == project["id"] for row in info["projects"]):
                    url += "?project=" + project["id"]
                print("Tack: " + url, flush=True)
                return
            finally:
                connection.close()
        from .autonomy_bridge import attach
        try:
            attach(server)
        except (ImportError, OSError, ValueError, RuntimeError, sqlite3.Error) as error:
            print(f"Autonomy 연결 실패: {error}", file=sys.stderr)
        print(f'Tack: http://127.0.0.1:{server.server_port}/?project={project["id"]}',flush=True)
        import signal
        from threading import current_thread, main_thread
        if current_thread() is main_thread():
            signal.signal(signal.SIGTERM, signal.default_int_handler)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
        finally: server.server_close()


def main():
    try: run(parser().parse_args())
    except (BoardError,OSError,ValueError,sqlite3.Error) as error:
        print(json.dumps({'error':str(error),'status':getattr(error,'status',None)},ensure_ascii=False),file=sys.stderr)
        raise SystemExit(1)
