"""Small evidence-backed sections, authored by the host AI, not by a second model."""

import json

import paper_cache

SECTIONS = ("overview", "problem", "insight", "method", "evaluation", "limitations")


def arguments(parser):
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("get", "compare"):
        cmd = commands.add_parser(action)
        cmd.add_argument("sections", nargs="+", choices=SECTIONS)
        if action == "compare":
            cmd.add_argument("--pdf", action="append", required=True)
        else:
            cmd.add_argument("--pdf")
        cmd.add_argument("--detail", action="store_true")
        cmd.add_argument("--offset", type=int, default=0)
        cmd.add_argument("--max-chars", type=int, default=8000)
    commands.add_parser("update", help="从标准输入读取按维度分组的 JSON").add_argument(
        "--pdf", required=True
    )


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _pages(value, total):
    if (
        not isinstance(value, list)
        or not value
        or not all(
            type(n) is int and n >= 1 and (total is None or n <= total) for n in value
        )
    ):
        raise ValueError(f"pages 需要列出 PDF 物理页码（1 到 {total}）")
    return sorted(set(value))


def _validate(item, total=None):
    if not isinstance(item, dict) or set(item) - {
        "summary",
        "status",
        "pages",
        "claims",
        "missing",
    }:
        raise ValueError("未知的理解缓存字段")
    if not _text(item.get("summary")) or len(item["summary"]) > 600:
        raise ValueError("summary 需要 1 到 600 个字符")
    item["pages"] = _pages(item.get("pages"), total)
    missing = item.setdefault("missing", [])
    if not isinstance(missing, list) or not all(map(_text, missing)):
        raise ValueError("missing 应为待确认问题列表")
    if item.get("status") != ("partial" if missing else "complete"):
        raise ValueError("partial 需列明 missing；complete 需清空 missing")
    if not isinstance(item.setdefault("claims", []), list):
        raise ValueError("claims 应为事实列表")
    for claim in item["claims"]:
        if (
            not isinstance(claim, dict)
            or set(claim) - {"content", "pages", "topic", "evidence"}
            or not _text(claim.get("content"))
            or any(not _text(claim[k]) for k in ("topic", "evidence") if k in claim)
        ):
            raise ValueError("每条事实需要 content、pages，可选 topic、evidence")
        claim["pages"] = _pages(claim.get("pages"), total)
    return item


def _file(folder, section):
    if section not in SECTIONS:
        raise ValueError(f"未知理解维度：{section}")
    return folder / "understanding" / f"{section}.json"


def _load(folder, section):
    path = _file(folder, section)
    if not path.is_file():
        return {}
    try:
        return _validate(json.loads(path.read_text(encoding="utf-8")))
    except ValueError as exc:
        raise ValueError(f"无法读取理解缓存：{path}") from exc


def hint(folder):
    # Missing sections are implicitly empty. Never send prose on a tab check.
    result = {}
    for name in SECTIONS:
        try:
            item = _load(folder, name)
            if item:
                result[name] = item["status"]
        except (OSError, ValueError):
            result[name] = "unavailable"
    return result


def update(folder, changes, total):
    if not isinstance(changes, dict) or not changes:
        raise ValueError("请输入以理解维度为键的非空 JSON 对象")
    pending = {}
    for name, patch in changes.items():
        if not isinstance(patch, dict) or not patch:
            raise ValueError("每个维度需要一个非空对象")
        item = _load(folder, name) | patch
        if "append_claims" in item:
            extra = item.pop("append_claims")
            if "claims" in patch or not isinstance(extra, list):
                raise ValueError("append_claims 应为列表，不可与 claims 同时提交")
            claims = item.setdefault("claims", [])
            for claim in extra:
                if claim not in claims:
                    claims.append(claim)
        pending[name] = _validate(item, total)
    # Validate the whole request before touching any section.
    for name, item in pending.items():
        with paper_cache.atomic_write(_file(folder, name)) as temp:
            temp.write_text(
                json.dumps(item, ensure_ascii=False, indent=2), encoding="utf-8"
            )
    return {"updated": {key: item["status"] for key, item in pending.items()}}


def retrieve(paths, sections, *, detail, offset, max_chars):
    """Return complete records only. Paper numbers refer to the supplied PDF order."""
    if offset < 0 or max_chars < 1:
        raise ValueError("offset 不能为负，max-chars 必须为正")
    items = []
    remaining = max_chars - 48  # JSON envelope and continuation
    for index, path in enumerate(paths):
        if (index + 1) * len(sections) <= offset:
            continue
        folder = paper_cache.paper(path)
        for pos, section in enumerate(sections, start=index * len(sections)):
            if pos < offset:
                continue
            entry = {"paper": index + 1, "id": section, "status": "empty"}
            item = _load(folder, section)
            if item:
                entry.update(
                    item
                    if detail
                    else {k: item[k] for k in ("status", "summary", "pages")}
                )
            size = len(json.dumps(entry, ensure_ascii=False)) + 2
            if size > remaining:
                if not items:
                    raise ValueError(
                        f"当前记录需要 --max-chars 至少 {size + 48}，或改读摘要"
                    )
                return {"items": items, "next_offset": pos}
            remaining -= size
            items.append(entry)
    return {"items": items}
