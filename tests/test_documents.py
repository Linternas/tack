from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import http.client
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from urllib.parse import urlencode
from agent_work.store import Store,BoardError
from agent_work.documents import allowed_sources,change_source_permission,source_document,render_document,source_format
from agent_work.http import BoardServer

class DocumentTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name).resolve()
        self.store=Store(self.root/'work.sqlite3')
        self.project={'id':'test','name':'Test','workspace':str(self.root),'source_roots':['docs']}
        (self.root/'docs').mkdir()
    def tearDown(self):self.temp.cleanup()
    def test_original_bytes_survive_deletion_and_alias_resolution(self):
        source=self.root/'docs/old.md';raw='# 원문\r\n내용 <script>bad()</script>\r\n'.encode();source.write_bytes(raw)
        doc=self.store.archive_document(source,'work');source.unlink()
        self.assertEqual(doc['text'].encode(),raw)
        self.assertEqual(doc['digest'],hashlib.sha256(raw).hexdigest())
        self.assertEqual(source_document(self.store,self.project,'docs/old.md')['id'],doc['id'])
        self.assertEqual(source_document(self.store,self.project,'archive:'+doc['id'])['text'].encode(),raw)
        rendered=render_document(self.store,self.project,doc).decode()
        self.assertNotIn('<script>',rendered);self.assertIn('&lt;script&gt;',rendered)
    def test_import_is_idempotent_and_new_version_does_not_overwrite_old(self):
        source=self.root/'docs/repeated.md';source.write_text('first')
        first=self.store.archive_document(source);again=self.store.archive_document(source)
        self.assertEqual(first['id'],again['id']);self.assertEqual(len(self.store.documents()),1)
        source.write_text('second');second=self.store.archive_document(source)
        self.assertNotEqual(first['id'],second['id']);self.assertEqual(self.store.document(first['id'])['text'],'first')
    def test_archive_links_resolve_without_arbitrary_filesystem_access(self):
        first=self.root/'docs/first.md';second=self.root/'docs/second.md'
        first.write_text('# First\n[second](second.md)\n[[second]]\n[javascript](javascript:alert(1))')
        second.write_text('# Second')
        a=self.store.archive_document(first);b=self.store.archive_document(second)
        first.unlink();second.unlink()
        rendered=render_document(self.store,self.project,a).decode()
        self.assertIn('/documents/'+b['id'],rendered)
        self.assertNotIn('href="javascript:',rendered)
        for key in ('../outside.md','.env','archive:DOC-MISSING'):
            with self.assertRaises(BoardError):source_document(self.store,self.project,key)
        other=Store(self.root/'other.sqlite3')
        with self.assertRaises(BoardError):source_document(other,self.project,'archive:'+a['id'])
    def test_http_reads_archived_sources_after_original_deletion(self):
        source=self.root/'docs/old.md';source.write_text('# HTTP <b>escaped</b>')
        doc=self.store.archive_document(source);source.unlink()
        html_source=self.root/'docs/design.HTM'
        html_body=b'<style>h1{color:blue}</style><h1>Design</h1><script>window.bad()</script>'
        html_source.write_bytes(html_body)
        html_doc=self.store.archive_document(html_source)
        (self.root/'other.html').write_text('<h1>outside root</h1>')
        server=BoardServer(('127.0.0.1',0),self.store,self.project)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def get(path):
            c=http.client.HTTPConnection('127.0.0.1',server.server_port)
            c.request('GET',path);r=c.getresponse();result=r.status,r.read(),r.headers;c.close();return result
        try:
            self.assertEqual(get('/api/source?path=docs/old.md')[0],200)
            md_key='archive:'+doc['id']
            self.assertEqual(json.loads(get('/api/source?path='+md_key)[1]),
                             {'path':md_key,'text':doc['text'],'format':'markdown'})
            status,body,_=get('/documents/'+doc['id']);self.assertEqual(status,200);self.assertIn(b'&lt;b&gt;',body)
            self.assertEqual(len(json.loads(get('/api/documents')[1])['documents']),2)
            index_status,index_body,_=get('/documents')
            self.assertEqual(index_status,200)
            for page in (body,index_body,get('/source?path='+md_key)[1]):
                self.assertLess(page.index(b'<script src="/theme.js"></script>'),
                                page.index(b'<link rel="stylesheet" href="/dashboard.css">'))
            self.assertEqual(get('/api/source?path=../../etc/passwd')[0],404)
            html_key='docs/design.HTM'
            self.assertEqual(json.loads(get('/api/source?path='+html_key)[1]),
                             {'path':html_key,'text':html_body.decode(),'format':'html'})
            self.assertIn(b'&lt;h1&gt;Design&lt;/h1&gt;',get('/source?path='+html_key)[1])
            status,body,headers=get('/source?path='+html_key+'&preview=1')
            self.assertEqual((status,body),(200,html_body))
            self.assertEqual(headers['Content-Type'],'text/html; charset=utf-8')
            policy=headers['Content-Security-Policy'].split('; ')
            for directive in ('sandbox', "default-src 'none'", "style-src 'unsafe-inline'", "frame-ancestors 'self'",
                              "form-action 'none'", "base-uri 'none'"):
                self.assertIn(directive,policy)
            self.assertFalse(any(directive.startswith('script-src') for directive in policy))
            self.assertEqual(headers['Referrer-Policy'],'no-referrer')
            self.assertEqual(headers['X-Content-Type-Options'],'nosniff')
            html_source.unlink()
            self.assertEqual(get('/source?path=archive:'+html_doc['id']+'&preview=1')[:2],(200,html_body))
            self.assertEqual(get('/source?path='+md_key+'&preview=1')[0],415)
            self.assertEqual(get('/source?path=other.html&preview=1')[0],404)
            self.assertEqual(get('/source?path=../outside.html&preview=1')[0],404)
        finally:server.shutdown();server.server_close();thread.join()

if __name__=='__main__':unittest.main()

class ReferenceRewriteTests(unittest.TestCase):
    def test_only_selected_references_change_and_retained_planning_is_preserved(self):
        from agent_work.documents import rewrite_references
        repo=Path('/tmp/project').resolve()
        old=str(repo/'.vscode/working/work.md')
        text='[old](../working/work.md)\n[spec](../working/spec.md)\n[[work|작업]]\n`.vscode/working/work.md`\n[id]: ../working/work.md\n'
        result=rewrite_references(text,repo/'.vscode/plans/index.md',{old:'DOC-ABC'},'project-id',repo)
        self.assertEqual(result.count('/documents/DOC-ABC'),3)
        self.assertIn('[spec](../working/spec.md)',result)
        self.assertIn('`archive:DOC-ABC`',result)
        self.assertNotIn('[[work',result)


class ExtendedSourceTests(unittest.TestCase):
    def test_source_formats_use_actual_and_archived_filenames(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve();(root/'docs').mkdir();store=Store(root/'test.sqlite3')
            project={'id':'test','workspace':str(root),'source_roots':['docs']}
            for filename,format_name in [('API.MARKDOWN','markdown'),('API.HTML','html'),('request.json','text')]:
                with self.subTest(filename=filename):
                    path=root/'docs'/filename;path.write_text('body')
                    doc=store.archive_document(path)
                    self.assertEqual(source_format(source_document(store,project,f'docs/{filename}')),format_name)
                    path.unlink()
                    self.assertEqual(source_format(source_document(store,project,'archive:'+doc['id'])),format_name)

    def test_html_sources_are_text_and_extensionless_files_need_explicit_permission(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder).resolve();(root/'docs').mkdir();store=Store(root/'test.sqlite3')
            html=root/'docs/design.html';html.write_text('<script>bad()</script><h1>API</h1>')
            api=root/'docs/api_contract';api.write_text('# API')
            project={'id':'test','workspace':str(root),'source_roots':['docs']}
            view=source_document(store,project,'docs/design.html')
            self.assertNotIn('<script>',render_document(store,project,view).decode())
            with self.assertRaisesRegex(BoardError,'이 형식의'):
                source_document(store,project,'docs/api_contract')
            with self.assertRaisesRegex(BoardError,'허용된 근거 경로 밖'):
                source_document(store,project,'other.html')
            with self.assertRaisesRegex(BoardError,'근거 파일을 찾을 수 없습니다'):
                source_document(store,project,'docs/missing.html')
            project['source_roots'].append('docs/api_contract')
            self.assertEqual(source_document(store,project,'docs/api_contract')['text'],'# API')
    def test_deleted_html_targets_are_rewritten_without_changing_other_assets(self):
        from agent_work.documents import rewrite_references
        root=Path('/tmp/project').resolve();old=str(root/'old.html')
        text='<a href="old.html">old</a><img src="image.png"><a href="#api">API</a>'
        result=rewrite_references(text,root/'index.html',{old:'DOC-ABC'},'test',root)
        self.assertIn('/documents/DOC-ABC',result)
        self.assertIn('src="image.png"',result)
        self.assertIn('href="#api"',result)


class ExternalSourceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.workspace = self.root / 'workspace'
        self.workspace.mkdir()
        self.external = self.root / 'sources'
        self.external.mkdir()
        self.store = Store(self.root / 'test.sqlite3')
        self.project = {'id': 'external', 'workspace': str(self.workspace), 'source_roots': []}

    def read(self, key, store=None):
        return source_document(store or self.store, self.project, str(key))

    def test_file_permission_is_explicit_absolute_and_scoped_to_project(self):
        filename = self.external / 'contract.yaml'
        filename.write_text('openapi: 3.1.0')
        sibling = self.external / 'sibling.md'
        sibling.write_text('sibling text')
        self.project['source_roots'] = [str(self.external)]
        with self.assertRaisesRegex(BoardError, 'tack document allow'):
            self.read(filename)
        self.assertEqual(allowed_sources(self.store), {'allowed': []})
        grant = change_source_permission(self.store, filename)
        self.assertEqual(grant, {'path': str(filename), 'type': 'file'})
        self.assertEqual(self.read(filename)['text'], 'openapi: 3.1.0')
        alias = self.root / 'alias'
        alias.symlink_to(self.root, target_is_directory=True)
        self.assertEqual(self.read(alias / 'sources' / 'contract.yaml')['text'], 'openapi: 3.1.0')
        for denied in (sibling, '../sources/contract.yaml'):
            with self.assertRaises(BoardError):
                self.read(denied)
        with self.assertRaises(BoardError):
            self.read(filename, Store(self.root / 'different.sqlite3'))
        archived = self.store.archive_document(filename)
        filename.unlink()
        self.assertEqual(change_source_permission(self.store, filename, revoke=True), grant)
        self.assertEqual(self.read(filename)['id'], archived['id'])
        self.assertEqual(allowed_sources(self.store), {'allowed': []})

    def test_directory_guards_symlinks_replacement_suffix_size_and_file_kind(self):
        inside = self.external / 'work.md'
        inside.write_text('inside')
        large = self.external / 'large.md'
        large.write_bytes(b'x' * (1024 * 1024 + 1))
        unsupported = self.external / 'binary.exe'
        unsupported.write_bytes(b'not a document')
        sibling = self.root / 'private.md'
        sibling.write_text('independently granted')
        escape = self.external / 'escape.md'
        escape.symlink_to(sibling)
        for target in (self.external, unsupported, large, escape):
            with self.assertRaises(BoardError):
                change_source_permission(self.store, target)
        for root in (Path('/'), Path.home()):
            with self.assertRaises(BoardError):
                change_source_permission(self.store, root, directory=True)
        change_source_permission(self.store, self.external, directory=True)
        change_source_permission(self.store, sibling)
        self.assertEqual(self.read(inside)['text'], 'inside')
        for target in (large, unsupported, escape):
            with self.assertRaises(BoardError):
                self.read(target)
        moved = self.external.rename(self.root / 'moved')
        change_source_permission(self.store, moved, directory=True)
        self.external.symlink_to(moved, target_is_directory=True)
        with self.assertRaises(BoardError):
            self.read(inside)
        with self.assertRaises(BoardError):
            change_source_permission(self.store, self.external, directory=True)
        change_source_permission(self.store, self.external, revoke=True)
        sibling.unlink()
        sibling.mkdir()
        nested = sibling / 'nested.md'
        nested.write_text('must stay private')
        for target in (nested, sibling):
            with self.assertRaises(BoardError):
                self.read(target)

    def test_external_markdown_links_work_only_for_permitted_targets(self):
        source = self.external / 'source.md'
        related = self.external / 'related.md'
        unrelated = self.root / 'unrelated.md'
        source.write_text('[Related](related.md)\n[Unrelated](../unrelated.md)')
        related.write_text('related')
        unrelated.write_text('unrelated')
        change_source_permission(self.store, self.external, directory=True)
        rendered = render_document(self.store, self.project, self.read(source)).decode()
        self.assertIn(f'/source?path={related}', rendered)
        self.assertNotIn(f'/source?path={unrelated}', rendered)

    def test_concurrent_permissions_and_local_cli(self):
        paths = [self.external / f'item-{index}.md' for index in range(4)]
        for path in paths:
            path.write_text('test')
        with ThreadPoolExecutor(max_workers=4) as workers:
            list(workers.map(lambda path: change_source_permission(self.store, path), paths))
        self.assertEqual(len(allowed_sources(self.store)['allowed']), 4)

        def tack(*args):
            result = subprocess.run([sys.executable, '-m', 'agent_work', '--workspace', str(self.workspace), *args],
                                    check=True, capture_output=True, text=True)
            return json.loads(result.stdout)

        tack('init', '--local')
        self.assertEqual(tack('document', 'allowed'), {'allowed': []})
        child = self.external / 'child'
        child.mkdir()
        self.assertEqual(tack('document', 'allow', str(child / '..'), '--directory')['path'], str(self.external))
        self.assertEqual(tack('document', 'show', str(paths[0]))['text'], 'test')
        self.assertEqual(tack('document', 'revoke', str(self.external))['type'], 'directory')
        self.assertEqual(tack('document', 'allowed'), {'allowed': []})

    def test_http_preview_requires_cli_permission_and_keeps_html_sandbox(self):
        source = self.external / 'design review.html'
        html = '<style>h1{color:blue}</style><h1>Existing artifact</h1><script>blocked()</script>'
        source.write_text(html)
        server = BoardServer(('127.0.0.1',0), self.store, self.project)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

        def request(method, path, data=None):
            with closing(http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)) as connection:
                connection.request(method, path, json.dumps(data) if data else None, {'Content-Type': 'application/json'})
                response = connection.getresponse()
                return response.status, response.read(), response.headers

        query = urlencode({'path': str(source)})
        self.assertEqual(request('GET', '/api/source?' + query)[0], 404)
        self.assertEqual(request('POST', '/api/documents/allow', {'path': str(source)})[0], 404)
        self.assertEqual(allowed_sources(self.store), {'allowed': []})
        change_source_permission(self.store, source)
        self.assertEqual(json.loads(request('GET', '/api/source?' + query)[1])['text'], html)
        status, body, headers = request('GET', '/source?' + query + '&preview=1')
        self.assertEqual((status, body), (200, html.encode()))
        self.assertIn("sandbox; default-src 'none'", headers['Content-Security-Policy'])
        change_source_permission(self.store, source, revoke=True)
        self.assertEqual(request('GET', '/source?' + query + '&preview=1')[0], 404)
