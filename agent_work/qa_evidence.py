"""Project-scoped copies of explicitly selected QA screenshot evidence."""
import hashlib
import os
import re
import stat
from pathlib import Path, PurePosixPath

from .store import BoardError


IMAGE_LIMIT = 5 * 1024 * 1024
IMPORT_LIMIT = 128 * 1024 * 1024
PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'


def read_image(root, reference):
    if not reference or '\\' in reference or ':' in reference:
        return None
    relative = PurePosixPath(reference)
    if relative.is_absolute() or '..' in relative.parts:
        return None
    suffix = relative.suffix.lower()
    if suffix not in {'.png', '.jpg', '.jpeg', '.webp'}:
        return None
    try:
        path = (root / relative).resolve(strict=True)
        if not path.is_relative_to(root):
            return None
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > IMAGE_LIMIT:
                return None
            data = file.read(IMAGE_LIMIT + 1)
    except (OSError, RuntimeError, ValueError):
        return None
    if len(data) > IMAGE_LIMIT:
        return None
    if suffix == '.png' and data.startswith(PNG_SIGNATURE):
        return data, 'image/png'
    if suffix in {'.jpg', '.jpeg'} and data.startswith(b'\xff\xd8\xff'):
        return data, 'image/jpeg'
    if suffix == '.webp' and data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return data, 'image/webp'
    return None


def snapshot_images(db, results, evidence_root):
    try:
        root = Path(evidence_root).expanduser().resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        raise BoardError('QA 근거 루트 디렉터리를 찾을 수 없습니다.') from None
    if not root.is_dir():
        raise BoardError('QA 근거 루트는 디렉터리여야 합니다.')
    db.execute('''CREATE TABLE IF NOT EXISTS qa_evidence_images (
        digest TEXT PRIMARY KEY, mime TEXT NOT NULL, data BLOB NOT NULL
    )''')
    remaining = IMPORT_LIMIT
    urls = {}
    for result in results:
        for item in (result, *result.get('attempts', [])):
            for evidence in item.get('evidence', []):
                if evidence['kind'] != 'screenshot':
                    continue
                reference = evidence.get('ref', '')
                if reference not in urls:
                    urls[reference] = None
                    image = read_image(root, reference)
                    if image:
                        data, mime = image
                        digest = hashlib.sha256(data).hexdigest()
                        exists = db.execute('SELECT 1 FROM qa_evidence_images WHERE digest=?', (digest,)).fetchone()
                        if exists or len(data) <= remaining:
                            if not exists:
                                db.execute('INSERT INTO qa_evidence_images VALUES (?,?,?)', (digest, mime, data))
                                remaining -= len(data)
                            urls[reference] = f'/api/qa/evidence/{digest}'
                if urls[reference]:
                    evidence['url'] = urls[reference]


def get_image(store, digest):
    if not re.fullmatch(r'[0-9a-f]{64}', digest):
        raise BoardError('QA 캡처를 찾을 수 없습니다.', 404)
    with store.connect() as db:
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='qa_evidence_images'").fetchone()
        image = db.execute('SELECT data,mime FROM qa_evidence_images WHERE digest=?', (digest,)).fetchone() if exists else None
        if image is None:
            raise BoardError('QA 캡처를 찾을 수 없습니다.', 404)
        return image['data'], image['mime']
