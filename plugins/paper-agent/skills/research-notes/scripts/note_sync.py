"""One-way Zotero collection layout. Never writes to Zotero or runs on startup."""

import json
import os
import re
from collections import defaultdict
from datetime import datetime
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote, unquote

KEY = re.compile(r"[A-Z0-9]{8}")
PAPER = "Papers"
AREAS = {"Ideas", "Comparisons"}
FRONT = re.compile(
    r"\A\ufeff?---[ \t]*\r?\n(.*?)^(?:---|\.\.\.)[ \t]*\r?$", re.M | re.S
)


class Tree:
    """Each Zotero collection key has a unique chain of ancestor keys."""

    def __init__(self, folders, items):
        self.items = items
        self.details = {}
        self.records = {}
        self.invalid = set()
        self.attachments = defaultdict(list)
        self.note_counts = defaultdict(int)
        self.pdf_cache = {}
        self.paths = {}
        self.chains = {}
        names = {}
        for key, data in folders.items():
            if not KEY.fullmatch(key) or not isinstance(data.get("name"), str):
                raise ValueError("分类数据无效")
            segment = re.sub(r'[<>:"/\\|?*#\[\]\x00-\x1f]', "_", data["name"]).strip(
                " ."
            )
            if not segment or Path(segment).is_reserved():
                segment = "_" + key
            names[key] = segment
        occupied = {}
        for key in folders:
            chain = []
            cursor = key
            while cursor:
                if cursor in chain or cursor not in folders:
                    raise ValueError("Zotero 分类层级不完整，请稍后重试")
                chain.insert(0, cursor)
                cursor = folders[cursor].get("parentCollection")
            path = Path(*(names[k] for k in chain))
            if path.as_posix().casefold() in occupied:
                raise ValueError(f"分类映射重名，请核对 Zotero：{path}")
            occupied[path.as_posix().casefold()] = key
            self.chains[key] = tuple(chain)
            self.paths[key] = path

    def choose(self, candidates, previous=None, current=None):
        if isinstance(previous, str) and previous in candidates:
            return previous
        for key in candidates:
            if self.paths[key] == current:
                return key
        return min(candidates, key=lambda k: (-len(self.chains[k]), k), default=None)

    def primary(self, key, previous=None, current=None):
        members = self.items[key]
        chosen = self.choose(members, previous, current)
        return chosen, self.paths[chosen] if chosen else Path("Inbox")

    def common(self, keys, current, previous):
        sets = [
            {ancestor for c in self.items[k] for ancestor in self.chains[c]}
            for k in keys
        ]
        shared = set.intersection(*sets)
        depth = max((len(self.chains[k]) for k in shared), default=0)
        deepest = {k for k in shared if len(self.chains[k]) == depth}
        chosen = self.choose(deepest, previous, current)
        return chosen, self.paths[chosen] if chosen else Path()

    def select(self, collection, recursive):
        path = collection.strip().replace("\\", "/").strip("/").casefold()
        hits = [k for k, p in self.paths.items() if p.as_posix().casefold() == path]
        if not hits and collection in self.paths:
            hits = [collection]
        if len(hits) != 1:
            raise ValueError("请指定完整的 Zotero 分类路径或分类键")
        key = hits[0]
        return (
            {k for k, chain in self.chains.items() if key in chain}
            if recursive
            else {key}
        )


def snapshot(keys, *, collection=None, recursive=True, with_details=False, audit=False):
    """Read one branch, specific keys, or the inventory needed for identity recovery."""

    folders, items = {}, {}
    versions = set()
    conn = HTTPConnection("127.0.0.1", 23119, timeout=15)
    inventory = collection is None and keys is None

    def fetch(resource, *, start=None):
        conn.request(
            "GET",
            "/api/users/0/" + resource,
            headers={
                "Zotero-API-Version": "3",
                "Zotero-Allowed-Request": "1",
                "Accept": "application/json",
            },
        )
        res = conn.getresponse()
        content = res.read()
        if res.status == 404 and re.fullmatch(r"items/[A-Z0-9]{8}", resource):
            return None
        if res.status != 200:
            raise ValueError(f"Zotero 读取失败 HTTP {res.status}")
        if resource.startswith("collections") and (
            version := res.getheader("Last-Modified-Version")
        ):
            versions.add(version)
        result = json.loads(content)
        total = res.getheader("Total-Results")
        if start is not None and total and isinstance(result, list):
            if len(result) != min(100, max(0, int(total) - start)):
                raise ValueError("Zotero 分页数据不完整，请重新执行")
        return result

    def pages(resource, params=""):
        for start in range(0, 100000, 100):
            rows = fetch(f"{resource}?limit=100&start={start}{params}", start=start)
            if not isinstance(rows, list):
                raise TypeError("列表响应格式无效")
            yield from rows
            if len(rows) < 100:
                return
        raise ValueError("列表超出可校验范围")

    def records():
        if collection is not None:
            for folder in sorted(tree.select(collection, recursive)):
                yield from pages(f"collections/{folder}/items/top")
        elif inventory:
            yield from pages("items/top")
        elif with_details:
            ordered = sorted(k for k in keys if KEY.fullmatch(k))
            for offset in range(0, len(ordered), 50):
                batch = ordered[offset : offset + 50]
                for row in pages("items/top", "&itemKey=" + ",".join(batch)):
                    if row["key"] not in batch:
                        raise ValueError("Zotero 返回了请求范围外的条目，停止同步")
                    yield row
        else:
            for key in sorted(keys):
                if KEY.fullmatch(key):
                    row = fetch("items/" + key)
                    if row and row.get("key") == key:
                        yield row

    try:
        for row in pages("collections"):
            folders[row["key"]] = row["data"]
        tree = Tree(folders, items)
        child_counts = {}
        for row in records():
            key = row["key"]
            if not KEY.fullmatch(key):
                raise ValueError("无效的 Zotero 条目键")
            data = row["data"]
            cols = data.get("collections")
            if data.get("deleted") or data.get("itemType") in (
                "attachment",
                "note",
                "annotation",
            ):
                continue
            if not isinstance(cols, list):
                raise ValueError("条目分类缺失或已变化，请重新同步")
            if any(c not in folders for c in cols):
                if not inventory:
                    raise ValueError("条目分类缺失或已变化，请重新同步")
                tree.invalid.add(key)
                cols = [c for c in cols if c in folders]
            items[key] = set(cols)
            child_counts[key] = row.get("meta", {}).get("numChildren", 0)
            if keys is None or with_details:
                tree.records[key] = data
                tree.details[key] = (
                    " ".join((data.get("title") or "").split()) or "无标题",
                    (data.get("abstractNote") or "").strip(),
                )
        if inventory or audit:
            # Count children without requesting annotation text or opening a PDF.
            counts = defaultdict(int)
            for row in pages("items", "&itemType=attachment"):
                data = row["data"]
                parent = data.get("parentItem")
                if parent not in items or data.get("deleted"):
                    continue
                counts[parent] += 1
                if data.get("contentType") == "application/pdf" or (
                    data.get("filename") or ""
                ).lower().endswith(".pdf"):
                    if KEY.fullmatch(row["key"]):
                        tree.attachments[parent].append(
                            (row["key"], row.get("meta", {}).get("numChildren", 0))
                        )
            for key in items:
                tree.note_counts[key] = max(0, child_counts.get(key, 0) - counts[key])
        if versions:
            fetch("collections?limit=1")
        if len(versions) > 1:
            raise ValueError("同步过程中 Zotero 文库有更新，请重新执行")
        return tree
    except (HTTPException, OSError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError("无法读取 Zotero 个人库，请检查桌面端与本地 API") from exc
    finally:
        conn.close()


def paper_key(data):
    if (data.get("zotero_library") or "users/0") != "users/0":
        return None
    key = str(data.get("zotero_key") or "").upper()
    return key if KEY.fullmatch(key) else None


def placement(ids, preferred):
    key = paper_key(ids)
    if not key:
        return None, None, "未绑定个人库条目"
    try:
        tree = snapshot({key})
        if key in tree.items:
            _, path = tree.primary(key, preferred)
            return path, tree, None
        return None, None, "Zotero 找不到此条目"
    except ValueError as exc:
        return None, None, str(exc)


def patch_fields(text, values):
    """Replace only our own simple top-level fields, preserving other YAML and body bytes."""
    nl = "\r\n" if "\r\n" in text else "\n"
    front = FRONT.match(text)
    raw = front[1] if front else ""
    for name in values:
        pattern = rf"(?m)^{name}:[^\r\n]*\r?\n(?:(?:[ \t]+- |-[ \t])[^\r\n]*\r?\n)*"
        raw = re.sub(pattern, "", raw)
    if raw and not raw.endswith("\n"):
        raw += nl
    raw += "".join(
        f"{k}: {json.dumps(v, ensure_ascii=False)}{nl}" for k, v in values.items()
    )
    if front:
        return text[: front.start(1)] + raw + text[front.end(1) :]
    if text.lstrip("\ufeff").startswith("---"):
        raise ValueError("无法安全更新 YAML 文件头")
    return "---" + nl + raw + "---" + nl + nl + text


def embed(key, target):
    return f"---\ntype: paper_embed\npaper_agent_item: '{key}'\n---\n\n![[{target.with_suffix('').as_posix()}]]\n"


def managed_embed(text, key):
    match = re.fullmatch(
        r"---\ntype: paper_embed\npaper_agent_item: '([A-Z0-9]{8})'\n---\n\n!\[\[([^\]\n]+)\]\]\n",
        text.replace("\r\n", "\n"),
    )
    return bool(match and match[1] == key and match[2].startswith("Papers/"))


def checked(root, rel):
    path = root / rel
    if (
        not rel.parts
        or rel.anchor
        or ".." in rel.parts
        or not path.is_relative_to(root)
        or path.resolve() != path
        or path.is_symlink()
    ):
        raise ValueError(f"不安全的笔记路径：{rel}")
    return path


def commit(root, old, new):
    """Back up touched files, reject concurrent edits, roll back a failed commit."""
    state = checked(root, Path(".paper-agent"))
    state.mkdir(exist_ok=True)
    backup = checked(
        root,
        Path(".paper-agent/sync-backups")
        / datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-%f"),
    )
    backup.mkdir(parents=True)
    for rel, content in old.items():
        if content is not None:
            dest = backup / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
    (backup / "changes.json").write_text(
        json.dumps(
            {
                str(p): "create"
                if old[p] is None
                else "remove"
                if new[p] is None
                else "edit"
                for p in old
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf8",
    )

    def put(rel, expected, value):
        path = checked(root, rel)
        if (path.read_bytes() if path.exists() else None) != expected:
            raise ValueError(f"文件已被修改，停止同步：{rel}")
        if value is None:
            path.unlink()
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as f:
            temp = Path(f.name)
            f.write(value)
        try:
            if expected is None:
                os.link(temp, path)
            else:
                temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)

    done = []
    try:
        for rel in sorted(
            new, key=lambda r: (new[r] is None, old[r] is not None, str(r))
        ):
            put(rel, old[rel], new[rel])
            done.append(rel)
    except (OSError, ValueError) as exc:
        for rel in reversed(done):
            try:
                put(rel, new[rel], old[rel])
            except (OSError, ValueError):
                pass
        raise ValueError(f"{exc}，已尝试回滚，备份位于 {backup}") from exc
    return str(backup)


# Skip literal examples in code, preserve link aliases, section IDs and embeds.
LINK = re.compile(
    r"(?ms:^[ \t]*(?P<fence>`{3,}|~{3,})[^\n]*\n.*?^(?P=fence)[ \t]*\r?$)"
    r"|(?P<inline>`+)[^\n]*?(?P=inline)"
    r"|(?<!\\)\[\[(?P<wiki>[^#|\]\n]+)(?:[#|][^\]\n]*)?\]\]"
    r"|\]\((?P<md>[^#)\n]+?\.md)(?:#[^)\n]*)?\)",
    re.I,
)


def link_index(files):
    by_name = defaultdict(list)
    exact = {}
    for rel in files:
        by_name[rel.name.casefold()].append(rel)
        exact[rel.as_posix().casefold()] = rel

    def resolve(origin, m):
        field = "wiki" if m["wiki"] else "md"
        if not m[field]:
            return None
        name = m[field].strip().replace("\\", "/")
        if field == "md":
            if ":" in name or name.startswith("/"):
                return None
            name = (origin.parent / unquote(name)).as_posix()
        if not name.lower().endswith(".md"):
            name += ".md"
        name = os.path.normpath(name).replace("\\", "/").casefold()
        if name in exact:
            return exact[name]
        hits = by_name.get(Path(name).name, [])
        if len(hits) == 1 and (
            "/" not in name or name.startswith(("papers/", "ideas/", "comparisons/"))
        ):
            return hits[0]

    return resolve


def rewrite(text, origin, moves, resolve, repair=False):
    dest = moves.get(origin, origin)

    def sub(m):
        old = resolve(origin, m)
        if old is None:
            return m[0]
        target = moves.get(old, old)
        if m["wiki"]:
            if "/" not in m["wiki"] and old.name == target.name:
                return m[0]
            if (
                old == target
                and origin == dest
                and (
                    not repair
                    or m["wiki"].removesuffix(".md").replace("\\", "/").casefold()
                    == target.with_suffix("").as_posix().casefold()
                )
            ):
                return m[0]
            value = target.as_posix()
            if not m["wiki"].lower().endswith(".md"):
                value = value[:-3]
            field = "wiki"
        else:
            if old == target and origin.parent == dest.parent:
                return m[0]
            field = "md"
            value = quote(
                Path(os.path.relpath(target, dest.parent)).as_posix(), safe="/-._~"
            )
        return (
            m[0][: m.start(field) - m.start()]
            + value
            + m[0][m.end(field) - m.start() :]
        )

    return LINK.sub(sub, text)


def sync(root, *, dry_run=False, only=None, tree=None):
    import paper_identity as identity
    from paper_index import Index
    from research_notes import catalog

    entries = {p.relative_to(root): data for p, data in catalog(root)}
    scope = None if only is None else {p.relative_to(root) for p in only}
    content = {}

    def read(rel):
        if rel not in content:
            content[rel] = checked(root, rel).read_bytes()
        return content[rel].decode("utf-8")

    papers = defaultdict(list)
    by_id = defaultdict(list)
    stubs = defaultdict(list)
    links = {}
    partial = set()
    pending = []

    def skip(rel, why):
        pending.append({"path": rel.as_posix(), "reason": why})

    for rel, data in entries.items():
        if data.get("type") == "paper_embed":
            owner = str(data.get("paper_agent_item") or "")
            if rel.parts[0] == PAPER and KEY.fullmatch(owner):
                stubs[owner].append(rel)
        elif data.get("type") == "paper":
            if key := paper_key(data):
                papers[key].append(rel)
                if isinstance(data.get("paper_id"), str):
                    by_id[data["paper_id"]].append(key)
            elif scope is None and rel.parts[0] == PAPER:
                skip(rel, "没有个人库条目键，保留原位置")
    resolve = link_index(entries)
    active = set()
    for key, paths in papers.items():
        if not any(
            p.parts[0] == PAPER and (scope is None or p in scope) for p in paths
        ):
            continue
        if len(paths) != 1:
            skip(paths[0], "同一条目对应多个正文，待核对")
            continue
        if any(
            not p.stem.endswith(f" (链接-{key})") or not managed_embed(read(p), key)
            for p in stubs[key]
        ):
            skip(paths[0], "嵌入文件被编辑，保留正文及全部入口")
            continue
        active.add(key)
    if scope is None:
        for key, paths in stubs.items():
            if key not in papers:
                for path in paths:
                    skip(path, "未找到唯一正文，保留嵌入文件")
    for rel, data in entries.items():
        if rel.parts[0] not in AREAS or (scope is not None and rel not in scope):
            continue
        if data.get("type") not in (None, "comparison", "research_question"):
            continue
        refs = data.get("related_papers", [])
        if not isinstance(refs, list) or any(
            not isinstance(r, str) or not re.fullmatch(r"users/0:[A-Z0-9]{8}", r)
            for r in refs
        ):
            skip(rel, "关联条目标识不完整，保留原位置")
            continue
        keys = {r.split(":")[1] for r in refs}
        incomplete = False
        stable = data.get("related_paper_ids", [])
        if not isinstance(stable, list) or any(
            not isinstance(pid, str) or len(by_id[pid]) != 1 for pid in stable
        ):
            incomplete = True
        else:
            keys.update(by_id[pid][0] for pid in stable)
        for m in LINK.finditer(read(rel)):
            p = resolve(rel, m)
            if p is None:
                if (m["wiki"] or "").casefold().startswith("papers/") or re.search(
                    r"(?:^|/)papers/", unquote(m["md"] or ""), re.I
                ):
                    incomplete = True
                continue
            item = entries[p]
            if item.get("type") == "paper" or p.parts[0] == PAPER:
                key = (
                    paper_key(item)
                    if item.get("type") != "paper_embed"
                    else item.get("paper_agent_item")
                )
                if key and KEY.fullmatch(key):
                    keys.add(key)
                else:
                    incomplete = True
        if incomplete:
            skip(rel, "存在未定位或未绑定 Zotero 的关联论文，保留原位置")
            partial.add(rel)
            if keys and scope is None:
                links[rel] = keys
        elif keys:
            links[rel] = keys

    keys = active.union(*links.values())
    index = Index(root) if scope is None else None
    mapping = {key: key for key in active}
    updates, urls, restored, groups = {}, {}, [], []
    if scope is None:
        tree = tree or snapshot(None)
        groups = identity.duplicates(tree, entries, full=False)["groups"]
        mapping, updates, urls, restored = identity.recovery(
            tree, entries, active, papers, stubs, read, pending
        )
    elif tree is None or not keys.issubset(tree.items):
        tree = snapshot(keys) if keys else Tree({}, {})
    moves, changes, generated, obsolete = {}, {}, {}, set()

    def arrange(rel, folder, values):
        dest = folder / rel.name
        if rel != dest:
            moves[rel] = dest
        if any(entries[rel].get(k) != v for k, v in values.items()):
            changes[rel] = patch_fields(read(rel), values)

    paper_ids = {owners[0]: pid for pid, owners in by_id.items() if len(owners) == 1}
    for old, key in sorted(mapping.items()):
        rel = papers[old][0]
        if key not in tree.items:
            skip(rel, "Zotero 条目不存在或已删除")
            continue
        primary, path = tree.primary(
            key, entries[rel].get("primary_collection"), Path(*rel.parts[1:-1])
        )
        dest = Path(PAPER) / path / rel.name
        values = updates.get(rel, {})
        if pid := values.get("paper_id") or entries[rel].get("paper_id"):
            paper_ids[key] = pid
        arrange(
            rel,
            dest.parent,
            dict(
                **values,
                primary_collection=primary or "",
                collections=sorted(tree.items[key]),
            ),
        )
        obsolete.update(stubs[old])
        for c in sorted(tree.items[key] - {primary}):
            new = Path(PAPER) / tree.paths[c] / f"{rel.stem} (链接-{key}).md"
            if new in entries and new not in stubs[old]:
                raise ValueError(f"嵌入文件被占用，未覆盖：{new}")
            generated[new] = embed(key, dest)
            obsolete.discard(new)
        for stub in stubs[old]:
            if stub in obsolete:
                moves[stub] = dest

    aliases = dict(mapping)
    if scope is None:
        aliases.update(
            identity.previous_bindings(tree, entries, papers, mapping, index)
        )
    for rel, refs in links.items():
        remapped = {aliases.get(k, k) for k in refs}
        if (
            rel in partial
            or not remapped.issubset(tree.items)
            or remapped & tree.invalid
            or refs & (active - mapping.keys())
        ):
            if rel not in partial:
                skip(rel, "部分关联论文缺失或身份待核对，保留原位置")
            if remapped != refs:
                arrange(
                    rel,
                    rel.parent,
                    {"related_papers": ["users/0:" + k for k in sorted(remapped)]},
                )
            continue
        refs = remapped
        key, path = tree.common(
            refs, Path(*rel.parts[1:-1]), entries[rel].get("common_collection")
        )
        values = dict(
            common_collection=key or "",
            related_papers=["users/0:" + k for k in sorted(refs)],
        )
        if any(k in paper_ids for k in refs):
            values["related_paper_ids"] = sorted(
                {paper_ids[k] for k in refs if k in paper_ids}
            )
        if not entries[rel].get("type"):
            values["type"] = (
                "comparison" if rel.parts[0] == "Comparisons" else "research_question"
            )
        arrange(rel, Path(rel.parts[0]) / path, values)

    outputs = {p: None for p in obsolete}
    for rel in moves:
        outputs[rel] = None
    repair_urls = bool(urls) or any(old != new for old, new in aliases.items())
    if moves or changes or repair_urls:
        for rel in entries:
            if (
                rel in obsolete
                or rel in generated
                or entries[rel].get("type") == "paper_embed"
            ):
                continue
            if not moves and not repair_urls and rel not in changes:
                continue
            dest = moves.get(rel, rel)
            if dest != rel and (
                dest in outputs or checked(root, dest).exists() or dest in generated
            ):
                raise ValueError(f"目标路径冲突，未覆盖：{dest}")
            text = changes.get(rel, read(rel))
            if repair_urls and entries[rel].get("type") in (
                "paper",
                "comparison",
                "research_question",
            ):
                text = identity.rewrite_urls(text, aliases, urls)
            if moves or rel in links:
                text = rewrite(text, rel, moves, resolve, repair=rel in links)
            if dest != rel or text != read(rel):
                outputs[dest] = text.encode("utf8")
    for rel, text in generated.items():
        if rel not in entries and checked(root, rel).exists():
            raise ValueError(f"嵌入文件冲突：{rel}")
        outputs[rel] = text.encode("utf8")
    before = {}
    for rel in list(outputs):
        checked(root, rel)
        if rel in entries:
            read(rel)
        before[rel] = content.get(rel)
        if before[rel] == outputs[rel]:
            del outputs[rel], before[rel]
    index_files = []
    if index and index.records:
        for key in index.refresh(tree, aliases):
            pending.append({"key": key, "reason": "条目已不在个人库，将从索引移除"})
        old_index, new_index = index.plan()
        if outputs.keys() & new_index.keys():
            raise ValueError("笔记目标与索引文件冲突")
        before.update(old_index)
        outputs.update(new_index)
        index_files = [p.as_posix() for p in new_index]
    result = dict(
        restored=restored,
        duplicates=groups,
        pdf_links_updated=len(urls),
        index_files=index_files,
        dry_run=dry_run,
        moves={
            a.as_posix(): b.as_posix() for a, b in moves.items() if a not in obsolete
        },
        create=[p.as_posix() for p in outputs if before[p] is None and p in generated],
        remove=[p.as_posix() for p in sorted(obsolete)],
        update=[
            p.as_posix()
            for p in outputs
            if before[p] is not None and outputs[p] is not None
        ],
        changed=len(outputs),
        review=pending,
    )
    if outputs and not dry_run:
        result["backup"] = commit(root, before, outputs)
    return result


def after_write(root, paths, *, tree=None):
    try:
        return sync(root, only=paths, tree=tree)
    except (OSError, ValueError, UnicodeError) as exc:
        return {"moves": {}, "review": [{"reason": str(exc)}], "changed": 0}


def moved(root, path, result):
    return root / result.get("moves", {}).get(path.relative_to(root).as_posix(), path)
