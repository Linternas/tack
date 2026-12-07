"""One public work queue, with compatibility for existing execution metadata."""
QUEUES = {'todo', 'in_progress', 'issue', 'qa', 'waiting', 'done', 'archived'}
LABELS = {'todo':'할 일', 'in_progress':'진행 중', 'issue':'문제', 'qa':'QA',
          'waiting':'대기', 'done':'완료', 'archived':'보관'}


def queue_of(task):
    status = task.get('status', 'todo')
    category = task.get('category', 'task')
    if status in {'done', 'archived'}:
        return status
    if category == 'qa':
        return 'qa'
    if category == 'issue' or status == 'needs_recheck':
        return 'issue'
    if status == 'in_progress':
        return 'in_progress'
    if status in {'blocked', 'waiting_api', 'waiting_decision'} or category in {'api', 'decision'}:
        return 'waiting'
    return 'todo'


def is_archived(task):
    return task.get('is_archived') is True or task.get('status') == 'archived'


def queue_bucket(task):
    return 'archived' if is_archived(task) else queue_of(task)


def status_bucket(task):
    return 'archived' if is_archived(task) else task.get('status')


def legacy_archive_fallback(task):
    if task['category'] == 'qa':
        return {'category': 'qa', 'status': 'todo'}
    return {'category': 'issue', 'status': 'needs_recheck'}


def normalize(task, payload, previous=None):
    from .store import BoardError
    requested = payload.get('queue')
    archive_requested = requested == 'archived' or payload.get('status') == 'archived'
    if 'queue' in payload and (not isinstance(requested,str) or requested not in QUEUES):
        raise BoardError('업무 목록은 todo, in_progress, issue, qa, waiting, done, archived 중 하나여야 합니다.')
    if 'is_archived' in payload and type(payload['is_archived']) is not bool:
        raise BoardError('보관 표식은 true 또는 false여야 합니다.')
    if archive_requested and payload.get('is_archived') is False:
        raise BoardError('보관과 보관 해제를 함께 요청할 수 없습니다.')
    if 'is_api_request' in payload:
        task['is_api_request'] = payload['is_api_request']
    elif previous:
        task['is_api_request'] = previous['is_api_request']
        if not archive_requested and 'category' in payload and payload['category'] != previous['category']:
            task['is_api_request'] = payload['category'] == 'api'
    else:
        task['is_api_request'] = task.get('category') == 'api'
    if archive_requested:
        if previous:
            task.update(status=previous['status'], category=previous['category'])
        elif task['status'] == 'archived':
            task.update(legacy_archive_fallback(task))
        task['is_archived'] = True
    legacy_change = 'category' in payload or 'status' in payload
    explicit = not archive_requested and 'queue' in payload and (not previous or requested != previous['queue'] or not legacy_change)
    if explicit and queue_of(task) != requested:
        if requested == 'done':
            task['status'] = requested
            if previous is None and 'category' not in payload:
                task['category'] = 'task'
        elif requested == 'qa':
            task['status'] = task['status'] if task['category'] == 'qa' and task['status'] not in {'done','archived'} else 'todo'
            task['category'] = 'qa'
        elif requested == 'issue':
            task['category'], task['status'] = 'issue', 'needs_recheck'
        else:
            task['category'] = 'task'
            task['status'] = 'blocked' if requested == 'waiting' else requested
    task['is_archived'] = is_archived(task)
    task['queue'] = queue_of(task)
    return task
