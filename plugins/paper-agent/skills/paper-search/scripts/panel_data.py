"""Read one screened run. No network calls or changes to the search SDK."""

import re
import unicodedata
from collections import defaultdict
from functools import cache
from pathlib import Path

import runs
from screen import VISIBLE, load, verify

ASSETS = Path(__file__).resolve().parents[1] / "assets"


def normalized(text):
    text = unicodedata.normalize("NFKC", text).casefold().replace("&", " and ")
    return re.sub("[^a-z0-9]", "", text)


@cache
def catalog():
    names, codes = defaultdict(set), defaultdict(set)
    for item in runs.read(ASSETS / "ccf-2026.json"):
        value = (item["rank"], item["type"])
        names[normalized(item["name"])].add(value)
        for label in (item["acronym"], item.get("acronym_alnum")):
            if label:
                codes[normalized(label)].add(value)
    return names, codes


def ccf(venue):
    if not venue:
        return None, None
    names, codes = catalog()
    text = re.sub(
        r"^(?:proceedings of (?:the )?)|\b(?:19|20)\d{2}\b|\b\d+(?:st|nd|rd|th)\b",
        "",
        venue,
        flags=re.I,
    ).strip()
    base = re.sub(r"\s*\([^()]+\)\s*$", "", text)
    exact = names.get(normalized(text)) or names.get(normalized(base))
    if exact:
        return next(iter(exact)) if len(exact) == 1 else (None, None)
    key = normalized(text)
    key = {"kdd": "sigkdd", "nips": "neurips", "ieeesp": "sp"}.get(key, key)
    choices = codes.get(key, set())
    return next(iter(choices)) if len(choices) == 1 else (None, None)


def history():
    """Only inspect this workspace's manifests and labels, never fetch a search."""
    entries = []
    for manifest in runs.list_runs():
        if not manifest.get("count"):
            continue
        run_id = manifest["search_run_id"]
        path = runs.folder(run_id)
        if not (path / "papers.json").is_file():
            continue
        label = manifest.get("question")
        for filename in ("annotations.json", "decisions.json"):
            if not label and (path / filename).exists():
                label = runs.read(path / filename).get("topic")
        if not label:
            plan = runs.read(path / "plan.json")
            terms = [
                t if isinstance(t, str) else t["text"]
                for q in plan.get("queries", [])
                for k in ("all_of", "any_of")
                for t in q.get(k, [])
            ]
            label = " · ".join(dict.fromkeys(terms)) or run_id
        entries.append(
            {"run": run_id, "label": label, "created": manifest["created_at"]}
        )
    return entries


def panel_data(run_id):
    path = runs.folder(run_id)
    batch, rows = load(path / "papers.json", full=True)
    manifest = runs.read(path / "manifest.json")
    if manifest.get("batch") != batch:
        raise ValueError("原始检索结果与批次不符")
    screened = (path / "decisions.json").exists()
    decisions = runs.read(path / "decisions.json") if screened else {}
    groups = (
        verify(batch, len(rows), decisions)
        if screened
        else {"keep": set(), "check": set(range(1, len(rows) + 1))}
    )
    annotations = path / "annotations.json"
    notes = (
        decisions
        if "items" in decisions
        else (runs.read(annotations) if annotations.exists() else {})
    )
    if notes and notes.get("batch") != batch:
        raise ValueError("论文标注与批次不符")
    cache_path = path / f"papers.json.{batch}.abstracts.json"
    extra = runs.read(cache_path) if cache_path.exists() else {}
    cached = extra.get("sources", {}) if extra.get("batch") == batch else {}
    journal = path / "zotero.json"
    book = runs.read(journal) if journal.exists() else {}
    saved = book.get("saved", {}) if book.get("batch") == batch else {}
    order = {key: n for n, key in enumerate(notes.get("items", {}))}
    papers = []
    for group in VISIBLE:
        for i in sorted(
            groups.get(group, ()), key=lambda i: (order.get(str(i), len(rows)), i)
        ):
            row = rows[i - 1]
            m = row.get("metadata", row)
            sources = list(row.get("sources", []))
            hit = cached.get(str(i))
            if hit:
                sources.append(hit)
            rank, kind = ccf(m.get("venue"))
            note = notes.get("items", {}).get(str(i), {})
            item = {
                key: m.get(key)
                for key in (
                    "title",
                    "authors",
                    "venue",
                    "year",
                    "doi",
                    "arxiv_id",
                    "landing_url",
                    "pdf_url",
                )
            }
            item.update(
                id=i,
                status=group,
                ccf=rank,
                kind=kind,
                saved=str(i) in saved,
                zotero_key=saved.get(str(i), {}).get("item_key"),
                focus=note.get("focus", ""),
                relevance=note.get("relevance", ""),
                abstract=m.get("abstract")
                or next(
                    (
                        s["metadata"]["abstract"]
                        for s in sources
                        if s.get("metadata", {}).get("abstract")
                    ),
                    None,
                ),
                citations={
                    s["provider"]: s["citation_count"]
                    for s in sources
                    if s.get("citation_count") is not None
                },
                providers=list(dict.fromkeys(s["provider"] for s in sources)),
            )
            papers.append(item)
    return dict(
        run=run_id,
        batch=batch,
        total=len(rows),
        screened=screened,
        split_background="background" in groups,
        partial=manifest["status"] == "partial",
        topic=manifest.get("question")
        or notes.get("topic")
        or decisions.get("topic")
        or run_id,
        papers=papers,
    )
