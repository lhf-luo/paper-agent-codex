"""Private UI storage. No CLI commands and no state in the desk or notes."""

import hashlib
import json
import os
from collections import defaultdict
from contextlib import contextmanager
from datetime import date
from threading import Lock

import research_notes as notes
import runs

LOCK = Lock()


@contextmanager
def exclusive(path):
    with LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.with_suffix(".lock").open("a+b") as lock:
            lock.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX)
            yield


def aliases(ids):
    for field in ("doi", "arxiv_id", "zotero_key", "pdf_sha256"):
        if field in ids:
            value = ids[field]
            if field == "zotero_key":
                value = ids.get("zotero_library", "users/0") + ":" + value
            yield field + ":" + value


def index(records):
    table = defaultdict(set)
    for key, ids in records:
        for ref in aliases(ids):
            table[ref].add(key)
    return table


def match(table, ids):
    hits = set()
    for ref in aliases(ids):
        hits.update(table.get(ref, ()))
    if len(hits) > 1:
        raise ValueError("存在多份匹配记录")
    return next(iter(hits), None)


def location(root):
    path = root / ".paper-agent/reading.json"
    if path.resolve() != path:
        raise ValueError("阅读标记路径被重定向")
    return path


def read_records(path):
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    papers = data["papers"]
    if not isinstance(papers, dict) or any(
        not isinstance(v, dict) or v.get("status") not in ("reading", "completed")
        for v in papers.values()
    ):
        raise ValueError("无法读取阅读标记")
    return papers


def change(root, ids, action):
    if action not in ("opened", "unread", "reading", "completed") or not ids:
        raise ValueError("无法确定论文或标记")
    path = location(root)
    with exclusive(path):
        papers = read_records(path)
        key = match(index(papers.items()), ids) or next(aliases(ids))
        previous = papers.get(key, {})
        if any(
            k in ids and k in previous and ids[k] != previous[k]
            for k in ("doi", "arxiv_id")
        ):
            raise ValueError("论文标识存在冲突")
        if action == "unread":
            papers.pop(key, None)
        else:
            status = previous.get("status", "reading") if action == "opened" else action
            today = date.today().isoformat()
            row = {
                **ids,
                **previous,
                "status": status,
                "started_at": previous.get("started_at", today),
            }
            if status == "completed":
                row.setdefault("completed_at", today)
            else:
                row.pop("completed_at", None)
            if row == previous:
                return
            papers[key] = row
        runs.write(path, {"papers": papers})


class Marks:
    def __init__(self):
        self.known = {}

    def register(self, uid, paper, content=None):
        ids = notes.identities(paper)
        if content is not None:
            ids["pdf_sha256"] = hashlib.sha256(content).hexdigest()
        if uid.startswith("z:"):
            ids.update(zotero_key=uid.split(":")[1], zotero_library="users/0")
        old = self.known.get(uid, {})
        self.known[uid] = {**old, **ids}

    def ui(self, body):
        root = notes.vault()
        action = body.get("action", "list")
        if action != "list":
            uid = body["uid"]
            if action == "opened" and "pdf_sha256" not in self.known.get(uid, {}):
                raise ValueError("PDF 未就绪")
            change(root, self.known[uid], action)
        papers = read_records(location(root))
        table = index(papers.items())
        note_ids = {
            path: notes.identities(meta)
            for path, meta in notes.catalog(root)
            if meta.get("type") == "paper"
            or (not meta.get("type") and meta.get("pdf_sha256"))
        }
        note_table = index(note_ids.items())
        results = {}
        for uid, ids in self.known.copy().items():
            try:
                key = match(table, ids)
                record = papers.get(key, {})
                if any(
                    k in ids and k in record and ids[k] != record[k]
                    for k in ("doi", "arxiv_id")
                ):
                    continue
                if not ids:
                    continue
                row = {"mark": record.get("status", "unread")}
                results[uid] = row
                note = match(note_table, ids)
                if note and not any(
                    k in ids and k in note_ids[note] and ids[k] != note_ids[note][k]
                    for k in ("doi", "arxiv_id")
                ):
                    row["note"] = notes.questions.uri(note)
            except ValueError:
                continue
        return results
