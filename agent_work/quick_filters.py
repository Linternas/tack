"""Project-scoped ticket filter preferences, independent of task state."""
import json

from .store import BoardError, normalize_tags


def _read(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='quick_filters'").fetchone():
        row = db.execute("SELECT data FROM quick_filters WHERE id=1").fetchone()
        if row:
            return json.loads(row[0])
    return {"version": 0, "api": True, "external": True, "tags": []}


def read_filters(store):
    with store.connect() as db:
        return _read(db)


def save_filters(store, payload):
    if (not isinstance(payload, dict) or set(payload) != {"version", "api", "external", "tags"}
            or type(payload["version"]) is not int or payload["version"] < 0
            or type(payload["api"]) is not bool or type(payload["external"]) is not bool
            or not isinstance(payload["tags"], list) or len(payload["tags"]) > 20):
        raise BoardError("빠른 필터 설정을 확인해주세요. 태그 필터는 최대 20개입니다.")
    tags = []
    labels = set()
    values = set()
    for item in payload["tags"]:
        if not isinstance(item, dict) or set(item) != {"label", "tag"}:
            raise BoardError("필터 이름과 태그를 입력해주세요.")
        label = item["label"]
        if not isinstance(label, str) or not label.isprintable() or not 1 <= len(label.strip()) <= 48:
            raise BoardError("필터 이름은 1~48자의 한 줄 텍스트여야 합니다.")
        label = label.strip()
        tag = normalize_tags([item["tag"]])[0]
        if label.casefold() in labels or tag.casefold() in values:
            raise BoardError("같은 이름이나 태그가 이미 등록되어 있습니다.")
        labels.add(label.casefold())
        values.add(tag.casefold())
        tags.append({"label": label, "tag": tag})

    with store.connect() as db:
        from .project_lifecycle import state
        if store.readonly or state(db)["status"] == "archived":
            raise BoardError("읽기 전용 프로젝트입니다.", 409)
        db.execute("BEGIN IMMEDIATE")
        if payload["version"] != _read(db)["version"]:
            raise BoardError("빠른 필터가 변경되었습니다. 최신 설정을 다시 열어주세요.", 409)
        updated = {**payload, "version": payload["version"] + 1, "tags": tags}
        db.execute("CREATE TABLE IF NOT EXISTS quick_filters (id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL)")
        db.execute("INSERT OR REPLACE INTO quick_filters(id,data) VALUES (1,?)",
                   (json.dumps(updated, ensure_ascii=False),))
        return updated


def edit_filter(store, tag, *, unpin=False, label=None):
    tag = normalize_tags([tag])[0]
    current = read_filters(store)
    tags = list(current["tags"])
    for index, item in enumerate(tags):
        if item["tag"].casefold() == tag.casefold():
            if unpin:
                tags.pop(index)
            elif label is not None:
                tags[index] = dict(item, label=label.strip())
            break
    else:
        if not unpin:
            tags.append({"tag": tag, "label": tag if label is None else label})
    if tags == current["tags"]:
        return current
    return save_filters(store, dict(current, tags=tags))
