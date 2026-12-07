import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from agent_work.projects import resolve
from agent_work.store import Store


class CliOutputTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.workspace = self.root / 'project'
        self.workspace.mkdir()
        self.env = patch.dict(os.environ, AGENT_WORK_HOME=str(self.root / 'state'))
        self.env.start()
        self.store = Store(resolve(self.workspace, create=True)['db_path'])
        self.dep = self.store.write({'title': 'API contract', 'category': 'api', 'status': 'waiting_api', 'detail': 'dependency-secret-detail', 'next_action': 'next-contract'})['task']
        self.task = self.store.write({'title': '수자원 MixedCase', 'category': 'task', 'status': 'in_progress', 'blocked_by': [self.dep['id']], 'next_action': 'long-next-action', 'acceptance': 'target acceptance'})['task']
        self.done = self.store.write({'title': 'Finished', 'status': 'done', 'resolution': 'verified'})['task']
        self.session = self.store.checkpoint({'task_id': self.task['id'], 'goal': 'current goal', 'next_action': 'current next', 'decisions': 'important decision'})['session']

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def cli(self, *args, data=None, ok=True):
        run = subprocess.run(['python3', '-m', 'agent_work', '--workspace', str(self.workspace), *args], input=json.dumps(data) if data else None, capture_output=True, text=True)
        self.assertEqual(run.returncode == 0, ok, run.stderr)
        return json.loads(run.stdout) if ok else run.stderr

    def test_status_default_index_and_full_compatibility(self):
        result = self.cli('status')
        self.assertEqual(result['counts'], {'in_progress': 1, 'waiting': 1})
        self.assertEqual({t['id'] for t in result['tasks']}, {self.task['id'], self.dep['id']})
        selected = next(t for t in result['tasks'] if t['id'] == self.task['id'])
        self.assertEqual(selected['blocked_by'], [self.dep['id']])
        self.assertNotIn('next_action', selected)
        self.assertNotIn('tags', selected)
        self.assertEqual(result['sessions'][0]['version'], 1)
        self.assertNotIn('next_action', result['sessions'][0])
        full = self.cli('status', '--full')
        self.assertEqual(full['tasks'][0].keys(), {'id','title','page_path','external_issue_url','queue','is_api_request','is_archived','category','status','version','blocked_by','next_action','tags'})
        self.assertIn('next_action', full['sessions'][0])
        self.assertEqual(len(self.cli('status', '--all')['tasks']), 3)

    def test_external_issue_link_filters_without_changing_ticket_state(self):
        url = 'https://tracker.example.org/issues/REQ-124'
        original = self.store.write({'version': self.task['version'], 'sources': [{'label': 'Reference', 'url': url}]}, self.task['id'])['task']
        self.assertEqual(self.cli('status', '--external-requested')['total_tasks'], 0)
        for unsafe in ('http://tracker.example.org/REQ-124', 'https://user:pass@tracker.example.org/REQ-124',
                       'https://tracker.example.org/REQ-124?access_token=sensitive', 'https:\\tracker.example.org/REQ-124'):
            self.cli('task', 'update', self.dep['id'], '--json', '-', ok=False,
                     data={'version': self.dep['version'], 'external_issue_url': unsafe})
        saved = self.store.write({'version': self.dep['version'], 'external_issue_url': url}, self.dep['id'])['task']
        self.assertEqual((saved['queue'], saved['status'], saved['is_api_request']), ('waiting', 'waiting_api', True))
        self.assertEqual(self.cli('task', 'show', self.dep['id'])['task']['external_issue_url'], url)
        filtered = self.cli('status', '--external-requested', '--api-only')
        self.assertEqual([task['id'] for task in filtered['tasks']], [self.dep['id']])
        self.assertEqual(filtered['sessions'], [])
        self.assertEqual(self.cli('task', 'show', original['id'])['task']['external_issue_url'], '')
        self.store.write({'version': saved['version'], 'external_issue_url': ''}, self.dep['id'])
        self.assertEqual(self.cli('status', '--external-requested')['total_tasks'], 0)

    def test_ticket_tags_normalize_and_filter_independently(self):
        self.store.write({'version':self.task['version'],'tags':['Regression follow-up']}, self.task['id'])
        saved=self.store.write({'version':self.dep['version'], 'external_issue_url':'https://tracker.example.org/REQ-124',
                               'tags':[' Regression ', 'regression', '회귀 QA']},self.dep['id'])['task']
        self.assertEqual(saved['tags'],['Regression','회귀 QA'])
        self.assertEqual(self.cli('task','show',saved['id'])['task']['tags'],saved['tags'])
        session=self.store.checkpoint({'task_id':saved['id'],'goal':'tagged','next_action':'verify'})['session']
        filtered=self.cli('status','--tag','REGRESSION','--api-only','--external-requested')
        self.assertEqual([task['id'] for task in filtered['tasks']],[saved['id']])
        self.assertEqual(filtered['tasks'][0]['tags'],saved['tags'])
        self.assertEqual([row['id'] for row in filtered['sessions']],[session['id']])
        self.assertEqual(self.cli('status','--tag','gress')['total_tasks'],0)
        self.cli('status','--tag',' ',ok=False)

        for invalid in ('Regression', [''], ['has,comma'], ['line\nbreak'], [1], ['tag']*21, ['t'*49]):
            self.cli('task','update',saved['id'],'--json','-',data={'version':saved['version'],'tags':invalid},ok=False)
        changed=self.store.write({'version':saved['version'],'queue':'todo','is_archived':True},saved['id'])['task']
        self.assertEqual(changed['tags'],saved['tags'])
        self.assertEqual(self.cli('status','--tag','regression')['total_tasks'],0)
        self.assertEqual(self.cli('status','--tag','regression','--queue','archived')['total_tasks'],1)
        cleared=self.store.write({'version':changed['version'],'is_archived':False,'tags':[]},saved['id'])['task']
        self.assertEqual(cleared['tags'],[])
        self.assertEqual(self.cli('status','--tag','regression','--all')['total_tasks'],0)

    def test_old_ticket_and_head_have_empty_tags_without_writing(self):
        with self.store.connect() as db:
            db.execute("UPDATE tasks SET data=json_remove(data,'$.tags') WHERE id=?", (self.task['id'],))
            db.execute("UPDATE task_heads SET data=json_remove(data,'$.tags') WHERE id=?", (self.dep['id'],))
        before=self.store.path.read_bytes()
        for task in (self.task, self.dep):
            self.assertEqual(self.cli('task','show',task['id'])['task']['tags'],[])
        self.assertEqual(self.cli('task','show',self.task['id'],'--full')['task']['tags'],[])
        self.assertEqual(self.store.path.read_bytes(),before)

    def test_filters_explicit_completed_status_and_sessions(self):
        result = self.cli('status', '--status', 'in_progress,todo', '--category', 'task', '--search', 'mixedcase')
        self.assertEqual([t['id'] for t in result['tasks']], [self.task['id']])
        self.assertEqual(len(result['sessions']), 1)
        self.assertEqual(self.cli('status', '--status', 'done')['tasks'][0]['id'], self.done['id'])
        self.assertEqual(self.cli('status', '--search', 'next-contract')['tasks'][0]['id'], self.dep['id'])
        self.assertEqual(self.cli('status', '--category', 'qa')['counts'], {})
        self.assertEqual(self.cli('status', '--category', 'qa')['sessions'], [])
        self.cli('status', '--status', 'typo', ok=False)
        self.cli('status', '--category', 'typo', ok=False)

    def test_write_receipts_full_results_and_conflicts(self):
        created = self.cli('task', 'add', 'New')['task']
        self.assertEqual(set(created), {'id','version','queue','is_archived','updated_at'})
        started = self.cli('task', 'start', created['id'], '--version', '1')['task']
        self.assertEqual(started['version'], 2)
        self.cli('task', 'start', created['id'], '--version', '1', ok=False)
        updated = self.cli('task', 'update', created['id'], '--json', '-', data={'version': 2, 'next_action': 'later'})
        self.assertNotIn('history', updated)
        full = self.cli('task', 'update', created['id'], '--full', '--json', '-', data={'version': 3, 'next_action': 'again'})
        self.assertEqual(len(full['history']), 4)
        self.assertEqual(full['task']['next_action'], 'again')
        self.cli('task', 'update', created['id'], '--json', '-', data={'version': 4, 'status': 'done'}, ok=False)
        session = self.cli('checkpoint', created['id'], '--json', '-', data={'goal': 'work', 'next_action': 'verify'})
        self.assertEqual(set(session['session']), {'id','task_id','status','version','updated_at'})
        run_id = session['session']['id']
        full = self.cli('checkpoint', created['id'], '--session', run_id, '--full', '--json', '-', data={'version': 1, 'status': 'completed'})
        self.assertEqual(len(full['checkpoints']), 2)
        self.assertEqual(self.store.detail(created['id'])['task']['status'], 'in_progress')
        self.cli('checkpoint', created['id'], '--session', run_id, '--json', '-', data={'version': 1, 'status': 'completed'}, ok=False)
        self.assertIn('history', self.cli('task', 'add', 'Full add', '--full'))

    def test_resume_preserves_target_and_current_session_and_full_dependency(self):
        result = self.cli('resume', self.task['id'])
        self.assertEqual(result['task']['id'],self.task['id'])
        self.assertEqual(result['task']['acceptance'],'target acceptance')
        self.assertNotIn('qa',result['task'])
        self.assertIn('record_counts',result)
        self.assertEqual(result['sessions'][0]['decisions'], 'important decision')
        dependency = result['dependencies'][0]
        self.assertEqual(dependency['queue'],'waiting')
        self.assertNotIn('detail', dependency)
        self.assertNotIn('qa', dependency)
        full = self.cli('resume', self.task['id'], '--full', '--session', self.session['id'])
        self.assertEqual(full['dependencies'][0]['detail'], 'dependency-secret-detail')
        self.assertEqual(self.store.resume(self.task['id'])['dependencies'][0]['detail'], 'dependency-secret-detail')

    def test_large_status_sessions_and_resume_are_bounded(self):
        for i in range(15):
            extra=self.store.write({'title':'extra '+str(i)})['task']
            if i<3:
                self.store.checkpoint({'task_id':extra['id'],'goal':'extra goal','next_action':'verify'})
        big='실제 검증 원문\n'*1800
        self.store.write({'version':self.task['version'],'verification':big,'qa':{**self.task['qa'],'actual':big}},self.task['id'])
        result=self.cli('status')
        self.assertEqual(result['limit'],3)
        self.assertEqual(len(result['tasks']),3)
        self.assertEqual(len(result['sessions']),3)
        self.assertTrue(result['has_more'])
        self.assertEqual(result['total_tasks'],17)
        self.assertEqual(result['total_sessions'],4)
        self.assertEqual(result['counts'],{'in_progress':1,'issue':15,'waiting':1})
        full=self.cli('status','--full')
        self.assertEqual((len(full['tasks']),len(full['sessions'])),(17,4))
        next_page=self.cli('status','--offset','3')
        self.assertFalse({task['id'] for task in result['tasks']} & {task['id'] for task in next_page['tasks']})
        self.assertEqual(len(self.cli('search','extra')['matches']),5)
        resumed=self.cli('resume',self.task['id'])
        self.assertNotIn('verification',resumed['task']);self.assertNotIn('qa',resumed['task'])
        self.assertLess(len(json.dumps(resumed,ensure_ascii=False).encode()),5000)
        self.assertEqual(self.cli('task','show',self.task['id'],'--full')['task']['verification'],big)
        section=self.cli('task','show',self.task['id'],'--section','verification','--full')
        self.assertEqual(section['text'],big)
        limited=self.cli('status','--limit','2')
        self.assertEqual((limited['limit'],len(limited['tasks']),len(limited['sessions'])),(2,2,2))
        self.cli('status','--limit','0',ok=False)
        self.cli('status','--offset','-1',ok=False)

    def test_search_and_explicit_record_append(self):
        receipt=self.cli('record','add',self.task['id'],'--kind','verification','--text','로그인 재시도 검증 성공')
        result=self.cli('search','재시도')
        self.assertEqual(result['matches'][0]['task_id'],self.task['id'])
        self.assertEqual(self.cli('record','show',receipt['record_ids'][0])['text'],'로그인 재시도 검증 성공')
        self.assertEqual(self.cli('record','list',self.task['id'],'--kind','verification')['total'],1)

    def test_cross_project_search_returns_project_identity_and_filters(self):
        other=self.root/'other';other.mkdir()
        project=resolve(other,create=True)
        store=Store(project['db_path'])
        task=store.write({'title':'수자원 다른 프로젝트','category':'qa','status':'in_progress'})['task']
        matches=self.cli('search','수자원','--all-projects')['matches']
        self.assertEqual(len(matches),2)
        self.assertEqual(len({m['project']['id'] for m in matches}),2)
        filtered=self.cli('search','수자원','--all-projects','--category','qa')['matches']
        self.assertEqual(len(filtered),1)
        self.assertEqual(filtered[0]['project']['id'],project['id'])
        self.assertEqual(filtered[0]['task_id'],task['id'])


    def test_subtask_and_versioned_links_are_available_without_orchestration(self):
        child=self.cli('task','add','FE 구현','--parent',self.task['id'])['task']
        info=self.cli('task','show',child['id'])
        self.assertEqual(info['task']['parent_id'],self.task['id'])
        self.assertEqual(info['relationships']['items'][0]['type'],'parent')
        self.cli('task','link',child['id'],self.dep['id'],'--type','superseded_by','--version','1')
        links=self.cli('task','relations',self.dep['id'])
        self.assertTrue(any(item['type']=='supersedes' and item['id']==child['id'] for item in links['items']))
        self.cli('task','unlink',child['id'],self.dep['id'],'--type','superseded_by','--version','2')
        self.assertFalse(any(item['type']=='superseded_by' for item in self.cli('resume',child['id'])['relationships']['items']))
        self.cli('task','link',child['id'],child['id'],'--type','parent','--version','3',ok=False)


    def test_relations_command_uses_a_readonly_store(self):
        from agent_work import cli
        args=cli.parser().parse_args(['--workspace',str(self.workspace),'task','relations',self.task['id']])
        with patch('agent_work.cli.Store',wraps=Store) as constructor,patch('agent_work.cli.emit'):
            cli.run(args)
        self.assertTrue(constructor.call_args.kwargs['readonly'])
