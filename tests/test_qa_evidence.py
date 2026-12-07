import base64
import hashlib
import tempfile
import unittest
from pathlib import Path

from agent_work.qa_evidence import get_image, snapshot_images
from agent_work.store import BoardError, Store


PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLbtAAAAABJRU5ErkJggg=='
)


class EvidenceTests(unittest.TestCase):
    def test_only_read_safe_images_and_keep_snapshot_after_file_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            files = root / 'workspace'
            files.mkdir()
            external = root / 'outside.png'
            external.write_bytes(PNG)
            image = files / 'an-image.png'
            image.write_bytes(PNG)
            (files / 'outside.png').symlink_to(external)
            (files / 'fake.png').write_text('<html>not an image</html>')
            refs = [image.name, '../outside.png', 'outside.png', 'fake.png', str(external)]
            evidence = [{'kind': 'screenshot', 'ref': ref} for ref in refs]
            evidence.append({'kind': 'trace', 'ref': image.name})
            results = [{'attempts': [{'evidence': evidence}]}]
            store = Store(root / 'report.sqlite3')
            with store.connect() as db:
                snapshot_images(db, results, files)
            digest = hashlib.sha256(PNG).hexdigest()
            self.assertEqual(evidence[0]['url'], f'/api/qa/evidence/{digest}')
            self.assertTrue(all('url' not in item for item in evidence[1:]))
            image.unlink()
            self.assertEqual(get_image(store, digest), (PNG, 'image/png'))
            other = Store(root / 'other.sqlite3')
            with self.assertRaises(BoardError) as error:
                get_image(other, digest)
            self.assertEqual(error.exception.status, 404)
