"""Read only requested fields and keep enrichment separate from the hashed input."""

import json
from dataclasses import asdict, fields
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile

from literature_search.enrichment import AbstractEnricher
from literature_search.enrichment.merge import matches, with_abstract
from literature_search.models import (
    OpenAccessLocation,
    Paper,
    PaperMetadata,
    ProviderPaper,
)


def _metadata(row):
    data = row.get("metadata", row)
    return PaperMetadata(
        **{f.name: data[f.name] for f in fields(PaperMetadata) if f.name in data}
    )


def _source(data):
    values = dict(data, metadata=_metadata(data))
    if values.get("best_oa_location") is not None:
        values["best_oa_location"] = OpenAccessLocation(**values["best_oa_location"])
    return ProviderPaper(**values)


def _paper(row, i):
    info = _metadata(row)
    if "sources" in row and "metadata" in row:
        return Paper(info, tuple(_source(s) for s in row["sources"]))
    # Older flat exports have no nested provenance.
    source = ProviderPaper(
        row.get("provider") or "input", row.get("source_id") or str(i), info
    )
    return Paper(info, (source,))


def _json_date(value):
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(type(value).__name__)


def _save(path, batch, records):
    content = json.dumps(
        {"batch": batch, "sources": records}, ensure_ascii=False, default=_json_date
    )
    with NamedTemporaryFile(
        dir=path.parent, mode="w", encoding="utf-8", delete=False
    ) as temp:
        temp.write(content)
    Path(temp.name).replace(path)


async def get_papers(
    path, batch, rows, ids, requested, *, offline=False, enricher=None
):
    output = []
    for i in ids:
        info = rows[i - 1].get("metadata", rows[i - 1])
        output.append({"id": i, **{field: info.get(field) for field in requested}})
    if not ids or "abstract" not in requested:
        return output

    manifest = path.parent / "manifest.json"
    if path.name == "papers.json" and manifest.is_file():
        run = json.loads(manifest.read_text(encoding="utf-8-sig"))
        offline = offline or run.get("local_only", False)

    cache = path.with_name(f"{path.name}.{batch}.abstracts.json")
    records = {}
    if cache.exists():
        data = json.loads(cache.read_text(encoding="utf-8"))
        if data.get("batch") != batch or not isinstance(data.get("sources"), dict):
            raise ValueError("摘要缓存与当前批次不符")
        records = data["sources"]

    papers = []
    for i in ids:
        paper = _paper(rows[i - 1], i)
        if str(i) in records and not (paper.metadata.abstract or "").strip():
            hit = _source(records[str(i)])
            if matches(paper, hit, hit.provider):
                paper = with_abstract(paper, hit)
        papers.append(paper)

    results = await (enricher or AbstractEnricher()).enrich(papers, offline=offline)
    changed = False
    for item, result in zip(output, results, strict=True):
        item["abstract"] = (result.paper.metadata.abstract or "").strip() or None
        item["abstract_status"] = result.status
        if result.status == "enriched":
            records[str(item["id"])] = asdict(result.paper.sources[-1])
            changed = True
    if changed:
        _save(cache, batch, records)
    return output
