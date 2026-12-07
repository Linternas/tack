from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import copy
from http.client import HTTPConnection
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
import unittest
from urllib.parse import urlencode

from agent_work.http import BoardServer
from agent_work.project_lifecycle import change
from agent_work.qa_reports import classify_cases, import_run, list_cases, list_runs, report, save_manual_case
from agent_work.store import BoardError, Store

PNG = b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLbtAAAAABJRU5ErkJggg==')


def receipt(run_id='ctms-ci-1', *, case_version='v1', expected='상태가 저장된다.', case_source='ctms', day=1):
    return {
        'schemaVersion': 1,
        'run': {
            'runId': run_id, 'source': 'ctms-reporter', 'environment': 'local', 'suite': 'smoke',
            'codeSha': 'd57fbb4', 'startedAt': f'2026-11-{day:02d}T00:00:00Z',
            'endedAt': f'2026-11-{day:02d}T00:01:00Z', 'sourceHash': '2' * 64,
        },
        'cases': [{'caseId': 'ctms.inbox.save', 'version': case_version, 'source': case_source,
                   'title': '결재함 저장', 'expected': expected, 'pagePath': '/ctms/review-inbox',
                   'ticketIds': ['QA-001']}],
        'results': [
            {'caseId': 'ctms.inbox.save', 'caseVersion': case_version, 'kind': 'browser', 'mode': 'mock',
             'status': 'flaky', 'attempts': [{'retry': 0, 'status': 'failed'}, {'retry': 1, 'status': 'passed'}]},
            {'caseId': 'ctms.inbox.save', 'caseVersion': case_version, 'kind': 'api', 'mode': 'real',
             'status': 'blocked', 'reason': '실 데이터 준비 대기'},
            {'caseId': 'ctms.inbox.save', 'caseVersion': case_version, 'kind': 'visual', 'mode': 'mock',
             'status': 'review_pending', 'evidence': [{'kind': 'figma', 'label': 'Figma 노드',
                  'ref': 'https://www.figma.com/design/LbR3/CTMS?node-id=32-123'},
                  {'kind': 'screenshot', 'label': '화면', 'ref': 'runtime/capture.png'}]},
        ],
    }


class QaReportTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.store = Store(self.root / 'tack.sqlite3')
        self.task = self.store.write({'title': '결재함 수동 QA', 'category': 'qa'})['task']

    def test_old_database_is_readable_without_changing_ticket_or_history(self):
        before = self.store.detail(self.task['id'])
        readonly = Store(self.store.path, readonly=True)
        self.assertEqual(list_cases(readonly)['cases'], [])
        self.assertEqual(list_runs(readonly)['runs'], [])
        self.assertEqual(import_run(self.store, receipt())['status'], 'imported')
        self.assertEqual(self.store.detail(self.task['id']), before)

    def test_area_grid_reads_old_database_without_creating_overlay(self):
        import_run(self.store, receipt())
        readonly = Store(self.store.path, readonly=True)
        filtered = report(readonly, 'ctms-ci-1', view='detail', area='미분류')
        self.assertEqual(filtered['total'], 3)
        self.assertEqual({row['area'] for row in filtered['results']}, {'미분류'})
        self.assertEqual({group['area'] for group in filtered['areaGroups']}, {'미분류'})
        with self.store.connect() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='qa_case_areas'").fetchone())

    def test_area_overlay_is_versioned_atomic_and_does_not_change_run_receipts(self):
        initial = receipt()
        definition = initial['cases'][0]
        definition['area'] = '결재함'
        extra = {**definition, 'caseId': 'ctms.inbox.list'}
        initial['cases'].append(extra)
        initial['results'].append({**initial['results'][0], 'caseId': extra['caseId']})
        import_run(self.store, initial)

        with self.store.connect() as db:
            before = db.execute('SELECT fingerprint, data FROM qa_runs').fetchall()
            snapshots = db.execute('SELECT data FROM qa_case_versions ORDER BY case_id').fetchall()
        first = {'caseId': definition['caseId'], 'caseVersion': definition['version'], 'area': ' Scope 1 '}
        second = {'caseId': extra['caseId'], 'caseVersion': extra['version'], 'area': '결재 정책'}
        self.assertEqual(classify_cases(self.store, 'ctms-ci-1', [first]),
                         {'runId': 'ctms-ci-1', 'classified': 1, 'unchanged': 0})
        self.assertEqual(classify_cases(self.store, 'ctms-ci-1', [first])['unchanged'], 1)
        for invalid, status in (([first, first], 400), ([second, {**first, 'caseVersion': 'v99'}], 404),
                                ([second, {**first, 'area': '수정 영역'}], 409),
                                ([second, {**first, 'area': '미분류'}], 400),
                                ([second, {**first, 'area': '인증\n헤더'}], 400)):
            with self.subTest(invalid=invalid), self.assertRaises(BoardError) as error:
                classify_cases(self.store, 'ctms-ci-1', invalid)
            self.assertEqual(error.exception.status, status)
        current = report(self.store, 'ctms-ci-1', view='detail')
        overrides = {row['caseId']: (row['area'], row['case'].get('area')) for row in current['results']}
        self.assertEqual(overrides, {'ctms.inbox.save': ('Scope 1', '결재함'), 'ctms.inbox.list': ('결재함', '결재함')})
        self.assertEqual(import_run(self.store, initial)['status'], 'unchanged')
        with self.store.connect() as db:
            self.assertEqual(db.execute('SELECT fingerprint, data FROM qa_runs').fetchall(), before)
            self.assertEqual(db.execute('SELECT data FROM qa_case_versions ORDER BY case_id').fetchall(), snapshots)

        for run_id, version in (('same-version', 'v1'), ('new-version', 'v2')):
            next_run = receipt(run_id, case_version=version, day=2)
            next_run['cases'][0]['area'] = '결재함'
            import_run(self.store, next_run)
        self.assertEqual(report(self.store, 'same-version', view='detail')['results'][0]['area'], 'Scope 1')
        self.assertEqual(report(self.store, 'new-version', view='detail')['results'][0]['area'], '결재함')

    def test_area_grid_and_four_filters_count_results_independently(self):
        payload = receipt()
        payload['cases'][0]['area'] = 'Scope 1'
        template = payload['results'][0]
        extra = {'caseId': 'ctms.inbox-settings', 'version': 'v1', 'source': 'ctms', 'title': '설정',
                 'expected': '', 'area': '설정'}
        payload['cases'].append(extra)
        for target, kind, mode, status, case_id in (
            ('browser-2', 'browser', 'mock', 'flaky', template['caseId']),
            ('browser-3', 'browser', 'mock', 'passed', template['caseId']),
            ('real-browser', 'browser', 'real', 'flaky', template['caseId']),
            ('settings-browser', 'browser', 'mock', 'flaky', extra['caseId']),
        ):
            payload['results'].append({**template, 'caseId': case_id, 'target': target, 'kind': kind,
                                       'mode': mode, 'status': status})
        import_run(self.store, payload)
        full = report(self.store, 'ctms-ci-1')
        selected = dict(area='Scope 1', status='flaky', kind='browser', mode='mock', limit=1)
        first = report(self.store, 'ctms-ci-1', view='detail', **selected)
        second = report(self.store, 'ctms-ci-1', view='detail', offset=1, **selected)
        summary = report(self.store, 'ctms-ci-1', offset=1, **selected)
        self.assertEqual(first['total'], 2)
        self.assertTrue(first['has_more'])
        self.assertFalse(second['has_more'])
        self.assertEqual(first['results'][0]['target'], '')
        self.assertEqual(second['results'][0]['target'], 'browser-2')
        self.assertEqual(summary['actions'][0]['target'], 'browser-2')
        self.assertEqual(summary['actions'][0]['area'], 'Scope 1')
        self.assertEqual(summary['groups'], [{'kind': 'browser', 'mode': 'mock', 'counts': {'flaky': 2}}])
        self.assertEqual(summary['actionTotal'], 2)
        self.assertEqual(summary['areaGroups'], full['areaGroups'])
        self.assertIn({'area': 'Scope 1', 'kind': 'api', 'mode': 'real', 'counts': {'blocked': 1}}, full['areaGroups'])
        self.assertIn({'area': 'Scope 1', 'kind': 'browser', 'mode': 'mock', 'counts': {'flaky': 2, 'passed': 1}}, full['areaGroups'])
        case_grid = report(self.store, 'ctms-ci-1', case=extra['caseId'], area='Scope 1')
        self.assertEqual(case_grid['total'], 0)
        self.assertEqual({group['area'] for group in case_grid['areaGroups']}, {'설정'})
        with self.assertRaises(BoardError):
            report(self.store, 'ctms-ci-1', status='unknown')

    def test_replays_are_order_independent_and_conflicts_do_not_replace_evidence(self):
        payload = receipt()
        with ThreadPoolExecutor(max_workers=2) as threads:
            outcomes = list(threads.map(lambda _: import_run(self.store, payload)['status'], range(2)))
        self.assertCountEqual(outcomes, ['imported', 'unchanged'])
        reserialized = copy.deepcopy(payload)
        reserialized['results'].reverse()
        reserialized['results'][2]['attempts'].reverse()
        self.assertEqual(import_run(self.store, reserialized)['status'], 'unchanged')
        reserialized['results'][0]['status'] = 'passed'
        with self.assertRaises(BoardError) as conflict:
            import_run(self.store, reserialized)
        self.assertEqual(conflict.exception.status, 409)
        detailed = report(self.store, 'ctms-ci-1', view='detail')
        self.assertEqual(detailed['total'], 3)
        self.assertEqual(detailed['groups'], [
            {'kind': 'api', 'mode': 'real', 'counts': {'blocked': 1}},
            {'kind': 'browser', 'mode': 'mock', 'counts': {'flaky': 1}},
            {'kind': 'visual', 'mode': 'mock', 'counts': {'review_pending': 1}},
        ])
        self.assertEqual([item['retry'] for item in detailed['results'][1]['attempts']], [0, 1])
        self.assertEqual(detailed['results'][2]['evidence'][0]['kind'], 'figma')
        self.assertEqual(len(report(self.store, 'ctms-ci-1', limit=1)['actions']), 1)
        self.assertEqual(report(self.store, 'ctms-ci-1', limit=1, offset=2)['has_more'], False)

    def test_later_versions_do_not_change_historical_expectation_or_rewind_catalog(self):
        import_run(self.store, receipt('A', day=3, case_version='v2', expected='새 기대'))
        import_run(self.store, receipt('B', day=2, case_version='v1', expected='이전 기대'))
        self.assertEqual(list_cases(self.store, case='ctms.inbox.save')['cases'][0]['expected'], '새 기대')
        self.assertEqual(report(self.store, 'B', view='detail')['results'][0]['case']['expected'], '이전 기대')
        conflicting = receipt('C', day=4, case_version='v2', expected='같은 버전의 변경')
        conflicting['cases'].insert(0, {'caseId': 'a-other', 'version': '1', 'source': 'ctms',
                                       'title': '별도 케이스', 'expected': ''})
        with self.assertRaises(BoardError) as conflict:
            import_run(self.store, conflicting)
        self.assertEqual(conflict.exception.status, 409)
        self.assertEqual(list_cases(self.store)['total'], 1)
        self.assertEqual(list_runs(self.store)['total'], 2)

    def test_missing_identity_is_an_error_and_result_channels_stay_visible(self):
        invalid = receipt()
        invalid['results'][0]['caseVersion'] = 'unknown'
        with self.assertRaises(BoardError):
            import_run(self.store, invalid)
        old = receipt('old')
        import_run(self.store, old)
        later = receipt('new', day=2)
        later['results'] = [{**later['results'][0], 'target': f'target-{index}', 'status': 'passed'}
                           for index in range(20)]
        import_run(self.store, later)
        case = list_cases(self.store)['cases'][0]
        self.assertEqual(len(case['latestResults']), 12)
        self.assertTrue(any(item['kind'] == 'api' and item['mode'] == 'real' and item['status'] == 'blocked'
                            for item in case['latestResults']))

    def test_manual_case_can_only_edit_own_current_version(self):
        data = {'caseId': 'manual.inbox', 'title': '결재함 육안 확인', 'expected': '대기 건만 표시',
                'ticketIds': [self.task['id']]}
        v1 = save_manual_case(self.store, data)['case']
        self.assertEqual(v1['version'], '1')
        self.assertEqual(list_cases(self.store, ticket=self.task['id'])['cases'][0]['caseId'], 'manual.inbox')
        v2 = save_manual_case(self.store, {**data, 'version': '1', 'expected': '새 기대'})['case']
        self.assertEqual(v2['version'], '2')
        with self.assertRaises(BoardError) as conflict:
            save_manual_case(self.store, {**data, 'version': '1'})
        self.assertEqual(conflict.exception.status, 409)
        payload = receipt(case_source='manual')
        with self.assertRaises(BoardError):
            import_run(self.store, payload)
        import_run(self.store, receipt())
        with self.assertRaises(BoardError):
            save_manual_case(self.store, {**data, 'caseId': 'ctms.inbox.save', 'version': 'v1'})

    def test_credentials_or_arbitrary_paths_are_never_persisted(self):
        for ref in ('../outside.png', 'runtime/.auth/cache.png', '/etc/outside.png', 'runtime/../outside.png',
                    'https://example.test/outside.png', 'runtime/user%2F..%2Foutside.png', 'runtime/storageState.json'):
            with self.subTest(ref=ref):
                payload = receipt()
                payload['results'][0]['evidence'] = [{'kind': 'screenshot', 'label': '화면', 'ref': ref}]
                with self.assertRaises(BoardError):
                    import_run(self.store, payload)
        payload = receipt()
        payload['results'][0]['actual'] = 'Authorization: Bearer signed-credential-fake'
        with self.assertRaises(BoardError):
            import_run(self.store, payload)
        self.assertEqual(list_runs(self.store)['total'], 0)

    def test_archive_remains_readable_and_rejects_new_imports(self):
        workspace = self.root / 'workspace'
        store = Store(workspace / '.agent-work' / 'work.sqlite3')
        project = {'id': 'local-qa', 'name': 'QA', 'workspace': str(workspace), 'db_path': str(store.path)}
        import_run(store, receipt())
        change(project, 'archive', {'version': 1})
        self.assertEqual(list_runs(store)['total'], 1)
        with self.assertRaises(BoardError) as readonly:
            import_run(store, receipt('new'))
        self.assertEqual(readonly.exception.status, 409)
        with self.assertRaises(BoardError) as readonly:
            save_manual_case(store, {'caseId': 'manual-qa', 'title': '새 케이스', 'expected': ''})
        self.assertEqual(readonly.exception.status, 409)

    def test_cli_import_file_and_stdin(self):
        def run_cli(*arguments, data=None):
            return subprocess.run([sys.executable, '-m', 'agent_work', '--workspace', str(self.root), *arguments],
                                  input=data, capture_output=True, text=True, check=True)
        run_cli('init', '--local')
        path = self.root / 'input.json'
        path.write_text(json.dumps(receipt()))
        self.assertEqual(json.loads(run_cli('qa', 'import', str(path)).stdout)['status'], 'imported')
        self.assertEqual(json.loads(run_cli('qa', 'import', '-', data=path.read_text()).stdout)['status'], 'unchanged')
        self.assertEqual(json.loads(run_cli('qa', 'runs').stdout)['total'], 1)
        self.assertEqual(json.loads(run_cli('qa', 'report', 'ctms-ci-1', '--detail').stdout)['total'], 3)
        labels = [{'caseId': 'ctms.inbox.save', 'caseVersion': 'v1', 'area': 'Scope 1'}]
        self.assertEqual(json.loads(run_cli('qa', 'classify', 'ctms-ci-1', '-', data=json.dumps(labels)).stdout)['classified'], 1)
        filtered = run_cli('qa', 'report', 'ctms-ci-1', '--detail', '--area', 'Scope 1', '--status', 'blocked',
                           '--kind', 'api', '--mode', 'real')
        self.assertEqual(json.loads(filtered.stdout)['results'][0]['area'], 'Scope 1')

    def test_http_project_scoped_read_and_versioned_manual_save(self):
        server = BoardServer(('127.0.0.1', 0), self.store)
        self.addCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)

        def send(method, path, body=None, *, as_image=False, **headers):
            with closing(HTTPConnection('127.0.0.1', server.server_port, timeout=4)) as connection:
                data = json.dumps(body) if body is not None else None
                connection.request(method, path, data, {'Content-Type': 'application/json', **headers})
                response = connection.getresponse()
                result = (response.getheader('Content-Type'), response.read()) if as_image else json.load(response)
                return response.status, result

        payload = {'caseId': 'manual.web', 'title': '수동 QA 케이스', 'expected': '버튼 유지',
                   'ticketIds': [self.task['id']]}
        self.assertEqual(send('POST', '/api/qa/cases', payload, Origin='http://untrusted.test')[0], 403)
        status, created = send('POST', '/api/qa/cases', payload)
        self.assertEqual(status, 201)
        status, updated = send('POST', '/api/qa/cases', {**payload, 'version': created['case']['version']})
        self.assertEqual(status, 200)
        self.assertEqual(updated['case']['version'], '2')
        status, found = send('GET', '/api/qa/cases?' + urlencode({'ticket': self.task['id']}))
        self.assertEqual(status, 200)
        self.assertEqual(found['cases'][0]['caseId'], 'manual.web')
        artifact = self.root / 'runtime' / 'capture.png'
        artifact.parent.mkdir()
        artifact.write_bytes(PNG)
        import_run(self.store, receipt(), self.root)
        artifact.unlink()
        self.assertEqual(send('GET', '/api/qa/runs')[1]['total'], 1)
        status, detailed = send('GET', '/api/qa/report?run=ctms-ci-1&view=detail&limit=1')
        self.assertEqual(status, 200)
        self.assertEqual(detailed['results'][0]['case']['caseId'], 'ctms.inbox.save')
        self.assertTrue(detailed['has_more'])
        status, detailed = send('GET', '/api/qa/report?run=ctms-ci-1&view=detail&limit=1&offset=2')
        self.assertEqual(status, 200)
        url = detailed['results'][0]['evidence'][1]['url']
        self.assertEqual(send('GET', url, as_image=True), (200, ('image/png', PNG)))
        query = urlencode({'run': 'ctms-ci-1', 'view': 'detail', 'area': '미분류', 'status': 'flaky', 'kind': 'browser', 'mode': 'mock'})
        status, filtered = send('GET', '/api/qa/report?' + query)
        self.assertEqual(status, 200)
        self.assertEqual(filtered['total'], 1)
        self.assertEqual(filtered['results'][0]['area'], '미분류')
        self.assertEqual(len(filtered['areaGroups']), 3)
