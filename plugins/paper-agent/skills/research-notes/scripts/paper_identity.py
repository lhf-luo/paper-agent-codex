"""Paper identity and read-only duplicate evidence for Zotero personal libraries."""

import hashlib
import re
from collections import Counter, defaultdict
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname
from uuid import uuid4

import note_sync as ns

STRONG = ("doi", "arxiv_id")


def new_id():
    return "PA_" + uuid4().hex


def item_ids(data):
    from research_notes import identities

    arxiv = re.search(r"\barxiv:\s*([^\s]+)", data.get("extra") or "", re.I)
    return identities(
        {
            "doi": data.get("DOI"),
            "arxiv_id": arxiv[1] if arxiv else data.get("url"),
        }
    )


def conflict(a, b):
    return any(a.get(f) and b.get(f) and a[f] != b[f] for f in STRONG)


def local_file(key):
    """Zotero's file URL endpoint returns plain text. Never follow redirects."""
    if not ns.KEY.fullmatch(key):
        return None
    conn = HTTPConnection("127.0.0.1", 23119, timeout=5)
    try:
        conn.request(
            "GET",
            f"/api/users/0/items/{key}/file/view/url",
            headers={"Zotero-API-Version": "3", "Zotero-Allowed-Request": "1"},
        )
        response = conn.getresponse()
        if response.status != 200:
            return None
        uri = urlsplit(response.read().decode("utf8").strip())
        if uri.scheme != "file" or uri.netloc not in ("", "localhost"):
            return None
        path = Path(url2pathname(uri.path))
        if (
            path.is_absolute()
            and not path.drive.startswith("\\\\")
            and path.suffix.lower() == ".pdf"
            and path.is_file()
        ):
            return path
    except (OSError, HTTPException, ValueError):
        return None
    finally:
        conn.close()


def pdfs(tree, key):
    """Resolve only candidate attachments and hash each local file once per command."""
    if key not in tree.pdf_cache:
        found = {}
        for attachment, _ in tree.attachments[key]:
            path = local_file(attachment)
            if path is None:
                continue
            try:
                with path.open("rb") as stream:
                    found[attachment] = (
                        path,
                        hashlib.file_digest(stream, "sha256").hexdigest(),
                    )
            except OSError:
                continue
        tree.pdf_cache[key] = found
    return tree.pdf_cache[key]


def hashes(tree, key):
    return {sha for _, sha in pdfs(tree, key).values()}


class Identity:
    def __init__(self, tree):
        from research_notes import title_key

        self.tree = tree
        self.ids = {k: item_ids(d) for k, d in tree.records.items()}
        self.buckets = defaultdict(set)
        for key, ids in self.ids.items():
            title = title_key(tree.records[key].get("title", ""))
            if title:
                self.buckets["title", title].add(key)
            for field, value in ids.items():
                self.buckets[field, value].add(key)

    def match(self, data):
        """Never settle conflicting identifiers or multiple matches by ranking."""
        from research_notes import identities, title_key

        ids = identities(data)
        hits = set()
        for field in STRONG:
            hits.update(self.buckets.get((field, ids.get(field)), ()))
        if not hits and (sha := ids.get("pdf_sha256")):
            hits = {k for k in self.ids if sha in hashes(self.tree, k)}
        if not hits:
            similar = self.buckets.get(
                ("title", title_key(data.get("title", ""))), set()
            )
            return None, "仅标题相符" if similar else "未找到可靠匹配", sorted(similar)
        if len(hits) != 1:
            return None, "匹配多个 Zotero 条目", sorted(hits)
        key = next(iter(hits))
        if conflict(ids, self.ids[key]) or key in self.tree.invalid:
            return None, "标识冲突或分类不完整", [key]
        reason = next(
            (f for f in STRONG if ids.get(f) and ids[f] == self.ids[key].get(f)),
            "pdf_sha256",
        )
        return key, reason, [key]

    def groups(self, *, weak=False, all_pdfs=False):
        """Build disjoint candidate sets. Never collapse conflicting or chained matches."""
        buckets = dict(self.buckets)
        if all_pdfs:
            for key in self.ids:
                for sha in hashes(self.tree, key):
                    buckets.setdefault(("pdf_sha256", sha), set()).add(key)
        membership = {}
        for (field, _), members in buckets.items():
            if len(members) < 2 or (field == "title" and not weak):
                continue
            merged = set(members)
            for k in members:
                if k in membership:
                    merged.update(membership[k])
            for k in merged:
                membership[k] = merged
        for key, group in sorted(membership.items()):
            if key != min(group):
                continue
            common = []
            conflicts = []
            for field in STRONG:
                values = {self.ids[k].get(field) for k in group}
                if len(values - {None}) > 1:
                    conflicts.append(field)
                if len(values) == 1 and None not in values:
                    common.append(field)
            if len({self.tree.records[k].get("itemType") for k in group}) > 1:
                conflicts.append("itemType")
            if weak or (common and not conflicts):
                yield sorted(group), common, conflicts


def usage(entries):
    notes = defaultdict(list)
    refs = defaultdict(list)
    for rel, data in entries.items():
        if data.get("type") == "paper" and (key := ns.paper_key(data)):
            notes[key].append(rel.as_posix())
        if rel.parts[0] in ns.AREAS and isinstance(data.get("related_papers"), list):
            for ref in data["related_papers"]:
                if isinstance(ref, str) and ref.startswith("users/0:"):
                    refs[ref.split(":")[-1]].append(rel.as_posix())
    return notes, refs


def duplicates(tree, entries, *, full=True):
    notes, refs = usage(entries)
    groups = []
    for keys, common, conflicts in Identity(tree).groups(weak=True, all_pdfs=full):
        evidence = []
        files = [hashes(tree, k) for k in keys]
        same = bool(set.intersection(*files))
        if same:
            common.append("pdf_sha256")
        issues = list(conflicts)
        if not common:
            issues.append("仅弱匹配")
        if len(set.union(*files)) > 1:
            issues.append("PDF 内容不同")
        if any(len(tree.attachments[k]) > len(pdfs(tree, k)) for k in keys):
            issues.append("部分 PDF 无法在本地核对")
        if sum(len(notes[k]) for k in keys) > 1:
            issues.append("存在多份论文笔记")
        if any(k in tree.invalid for k in keys):
            issues.append("分类信息不完整")
        for k in keys:
            data = tree.records[k]
            annotations = sum(n for _, n in tree.attachments[k])
            completeness = sum(
                bool(data.get(f))
                for f in (
                    "DOI",
                    "abstractNote",
                    "date",
                    "creators",
                    "publicationTitle",
                    "proceedingsTitle",
                    "url",
                )
            )
            evidence.append(
                {
                    "key": k,
                    "title": tree.details[k][0],
                    **item_ids(data),
                    "notes": sorted(notes[k]),
                    "references": sorted(refs[k]),
                    "annotations": annotations,
                    "child_notes": tree.note_counts[k],
                    "attachments": [a for a, _ in tree.attachments[k]],
                    "local_pdfs": len(pdfs(tree, k)),
                    "metadata_fields": completeness,
                    "added": data.get("dateAdded") or "",
                    "collections": sorted(
                        tree.paths[c].as_posix() for c in tree.items[k]
                    ),
                }
            )
        if sum(bool(r["annotations"] or r["child_notes"]) for r in evidence) > 1:
            issues.append("多个条目含个人批注或子笔记")

        def priority(row):
            return (
                bool(row["notes"]),
                bool(row["references"]),
                bool(row["annotations"] or row["child_notes"]),
                bool(row["local_pdfs"]),
                row["metadata_fields"],
            )

        evidence.sort(key=lambda row: row["added"] or "9999")
        evidence.sort(key=priority, reverse=True)
        best = evidence[0]
        reason = next(
            (
                label
                for a, b, label in zip(
                    priority(best),
                    priority(evidence[1]),
                    (
                        "已绑定论文笔记",
                        "已关联研究问题或对比",
                        "有批注或子笔记",
                        "有本地 PDF",
                        "书目字段更完整",
                    ),
                )
                if a != b
            ),
            "优先较早创建的条目",
        )
        groups.append(
            {
                "items": evidence,
                "matched_by": common or ["title"],
                "primary": None if issues else best["key"],
                "reason": "、".join(issues) if issues else reason,
                "review": bool(issues),
            }
        )
    return {"total": len(tree.items), "groups": groups}


ORIGINAL = re.compile(r"(?m)^\[原始 PDF\]\((file://[^\r\n)]+)\)")


def recovery(tree, entries, active, papers, stubs, read, pending):
    """Plan all rebindings together so two notes can never claim the same key."""
    from research_notes import identities

    identity = Identity(tree)
    proposals = {}
    updates = {}
    urls = {}
    restored = []
    pid_counts = Counter(
        d["paper_id"]
        for d in entries.values()
        if d.get("type") == "paper" and isinstance(d.get("paper_id"), str)
    )

    def review(rel, reason, **extra):
        pending.append({"path": rel.as_posix(), "reason": reason, **extra})

    for old in sorted(active):
        rel = papers[old][0]
        data = entries[rel]
        pid = data.get("paper_id")
        if pid is not None and (
            not isinstance(pid, str) or not pid or pid_counts[pid] > 1
        ):
            review(rel, "paper_id 无效或有多个正文，保留原位置")
            continue
        if old in tree.items:
            if old in tree.invalid or conflict(
                identities(data), identity.ids.get(old, {})
            ):
                review(rel, "Zotero 分类缺失或身份标识冲突，保留原位置")
                continue
            proposals[old] = (old, "zotero_key")
            continue
        key, reason, hits = identity.match(data)
        if not key:
            review(rel, reason + "，保留原位置", candidates=hits)
            continue
        if key in papers or stubs.get(key):
            review(rel, "目标条目已有笔记或嵌入入口，需人工核对", candidates=hits)
            continue
        proposals[old] = (key, reason)
    counts = Counter(k for k, _ in proposals.values())
    mapping = {}
    for old, (key, reason) in proposals.items():
        rel = papers[old][0]
        data = entries[rel]
        if counts[key] > 1:
            review(rel, "多份笔记匹配同一个 Zotero 条目", candidates=[key])
            continue
        values = {}
        if old != key:
            previous = data.get("previous_zotero_keys", [])
            if not isinstance(previous, list) or any(
                not isinstance(k, str) or not ns.KEY.fullmatch(k) for k in previous
            ):
                review(rel, "历史条目键格式错误")
                continue
            values.update(
                zotero_key=key,
                previous_zotero_keys=list(
                    dict.fromkeys([k for k in previous if k != key] + [old])
                ),
            )
            restored.append(
                {"from": old, "to": key, "matched_by": reason, "path": rel.as_posix()}
            )
        if not data.get("paper_id"):
            values["paper_id"] = new_id()
        for field, value in identity.ids.get(key, {}).items():
            if not data.get(field):
                values[field] = value
        mapping[old] = key
        updates[rel] = values
        sha = identities(data).get("pdf_sha256")
        if not sha or key not in tree.records:
            continue
        candidates = pdfs(tree, key)
        matching = [path for path, digest in candidates.values() if digest == sha]
        if not matching:
            review(
                rel,
                "PDF 版本不同，保留原指纹和页码链接"
                if candidates
                else "未找到可核对的本地 PDF，保留原链接",
            )
        elif original := ORIGINAL.search(read(rel)):
            uri = original[1]
            if uri not in [p.as_uri() for p in matching]:
                if len(matching) == 1:
                    urls[uri] = matching[0].as_uri()
                else:
                    review(rel, "多个相同 PDF 附件，保留原链接")
    return mapping, updates, urls, restored


def previous_bindings(tree, entries, papers, mapping, index):
    """Resolve references left behind by earlier recoveries or index-only papers."""
    history = defaultdict(set)
    for old, key in mapping.items():
        rel = papers[old][0]
        previous = entries[rel].get("previous_zotero_keys", [])
        if isinstance(previous, list):
            for prior in previous:
                if isinstance(prior, str) and ns.KEY.fullmatch(prior):
                    history[prior].add(key)
    catalog = Identity(tree)
    for old, row in index.records.items():
        if old not in tree.items and row.get("ids"):
            target, _, _ = catalog.match(row["ids"])
            if target:
                history[old].add(target)
    return {
        old: next(iter(keys))
        for old, keys in history.items()
        if len(keys) == 1 and old not in tree.items and old not in papers
    }


def rewrite_urls(text, mapping, urls):
    """Preserve examples and page fragments. Only replace exact verified targets."""
    replacements = {
        **urls,
        **{
            "zotero://select/library/items/" + k: "zotero://select/library/items/" + v
            for k, v in mapping.items()
            if k != v
        },
    }
    if not replacements:
        return text
    pattern = re.compile(
        r"(?ms:^[ \t]*(?P<fence>`{3,}|~{3,})[^\n]*\n.*?^(?P=fence)[ \t]*\r?$)"
        r"|(?P<inline>`+)[^\n]*?(?P=inline)"
        r"|(?P<link>"
        + "|".join(re.escape(s) for s in replacements)
        + r")(?=[#?)>\s]|$)"
    )
    return pattern.sub(lambda m: replacements.get(m["link"], m[0]), text)
