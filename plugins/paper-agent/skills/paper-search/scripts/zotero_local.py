"""Search-specific metadata conversion and per-workspace save journal."""

import re
import sys
from pathlib import Path

import httpx
import runs
from literature_search.dedup.identity import normalize_arxiv_id, normalize_doi


def desktop(client):
    scripts = str(Path(__file__).resolve().parents[2] / "zotero/scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    from desktop_zotero import LocalLibrary

    return LocalLibrary(client)


def item_data(paper):
    venue = paper.get("venue") or ""
    if venue.casefold() == "arxiv" or (not venue and paper.get("arxiv_id")):
        kind = "preprint"
    elif paper.get("kind") == "conference" or re.search(
        "conference|symposium|proceedings", venue, re.I
    ):
        kind = "conferencePaper"
    else:
        kind = "journalArticle" if venue else "document"
    data = dict(
        itemType=kind,
        title=paper["title"],
        creators=[
            {"creatorType": "author", "name": a} for a in paper.get("authors") or []
        ],
    )
    venue_field = {
        "conferencePaper": "proceedingsTitle",
        "journalArticle": "publicationTitle",
        "preprint": "repository",
    }
    if venue and kind in venue_field:
        data[venue_field[kind]] = venue
    for key, value in [
        ("abstractNote", paper.get("abstract")),
        ("date", paper.get("year")),
        ("DOI", normalize_doi(paper.get("doi"))),
        ("url", paper.get("landing_url")),
    ]:
        if value:
            data[key] = str(value)
    if arxiv := normalize_arxiv_id(paper.get("arxiv_id"), keep_version=True):
        data["extra"] = f"arXiv: {arxiv}"
    return data


class SearchLibrary:
    def __init__(self, client):
        self.library = desktop(client)

    def destinations(self):
        return self.library.destinations()

    def saved_pdf(self, folder, batch, number):
        log = runs.read(folder / "zotero.json")
        key = log.get("saved", {}).get(str(number), {}).get("item_key")
        if (
            log.get("batch") != batch
            or not isinstance(key, str)
            or not re.fullmatch(r"[A-Za-z0-9]{8}", key)
        ):
            raise ValueError("无法定位原 Zotero 条目，请选择本地 PDF。")
        try:
            item = self.library.get(f"items/{key}").json()
            paths = list(self.library.local_pdfs(item))
        except httpx.HTTPError as exc:
            raise ValueError(
                "无法检查 Zotero 条目，请确认桌面端已开启，或选择本地 PDF。"
            ) from exc
        if not paths:
            raise ValueError(
                "已找到 Zotero 条目，但本机没有可读的 PDF。请自行获取并附到原条目后重新打开，或选择本地 PDF。"
            )
        if len(paths) > 1:
            raise ValueError("该条目有多个 PDF，请选择要阅读的本地文件。")
        return paths[0]

    def collection(self, run_id, target):
        if target is None:
            return self.library.collection(None, ["Paper Agent", run_id])
        names = [target["name"]] if target["name"] else []
        return self.library.collection(target["key"], names)

    def save(self, path, batch, papers, target=None):
        journal = path / "zotero.json"
        log = runs.read(journal) if journal.exists() else {"batch": batch, "saved": {}}
        if log["batch"] != batch:
            raise ValueError("收藏记录与当前批次不符")

        key = self.collection(path.name, target)
        log["collection_key"] = key
        results = {}
        for p in papers:
            i = str(p["id"])
            previous = log["saved"].get(i, {})
            keys = previous.get("collection_keys") or [previous.get("collection_key")]
            if key in keys:
                results[i] = "already_saved"
                continue
            try:
                item_key, status = self.library.add(item_data(p), key)
            except ValueError as exc:
                results[i] = str(exc)
                continue
            log["saved"][i] = dict(
                item_key=item_key,
                collection_key=key,
                collection_keys=[k for k in keys if k] + [key],
                status=status,
                identifier=p.get("doi") or p.get("arxiv_id"),
            )
            runs.write(journal, log)
            results[i] = status
        return results
