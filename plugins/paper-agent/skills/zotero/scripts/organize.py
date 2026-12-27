"""Preview and apply a reviewed one-level subdivision of a Zotero branch."""

import hashlib
import json
import re

import httpx


def organize(lib, parent, proposals, confirmation):
    if not isinstance(proposals, list) or not proposals:
        raise ValueError("请通过 stdin 提供非空分类方案数组")
    folders = {r["key"]: r["data"] for r in lib.pages("collections")}
    if parent not in folders:
        raise ValueError("请指定现有 Zotero 个人库分类键")
    branch = {parent: folders[parent]["name"]}
    children = {}
    for key in folders:
        path = []
        cursor = key
        while cursor and cursor != parent:
            if cursor in path or cursor not in folders:
                raise ValueError("Zotero 分类层级不完整")
            path.append(cursor)
            cursor = folders[cursor].get("parentCollection")
        if cursor == parent and path:
            branch[key] = "/".join(
                [branch[parent], *(folders[k]["name"] for k in reversed(path))]
            )
            if len(path) == 1:
                name = folders[key]["name"].casefold()
                if name in children:
                    raise ValueError("目标分支有重名子分类，请先核对")
                children[name] = key

    rows, plan, create = {}, [], {}
    for entry in proposals:
        if not isinstance(entry, dict) or set(entry) != {"key", "target", "reason"}:
            raise ValueError("每项需要 key、target、reason")
        if not all(isinstance(v, str) and v.strip() for v in entry.values()):
            raise ValueError("分类方案字段不能为空")
        key, name = entry["key"], entry["target"].strip()
        if not re.fullmatch("[A-Z0-9]{8}", key) or key in rows:
            raise ValueError("条目键无效或重复")
        if (
            re.search(r'[<>:"/\\|?*#\[\]\x00-\x1f]', name)
            or name.startswith(".")
            or name.endswith(".")
        ):
            raise ValueError("目标必须是单层、可用于笔记目录的子分类名")
        target = children.get(name.casefold())
        if not target:
            name = create.setdefault(name.casefold(), name)
        else:
            name = folders[target]["name"]
        row = lib.get("items/" + key).json()
        data = row["data"]
        current = set(data["collections"])
        within = current & branch.keys()
        if (
            row["key"] != key
            or not within
            or not current <= folders.keys()
            or data.get("deleted")
            or data["itemType"] in ("note", "attachment", "annotation")
        ):
            raise ValueError(f"条目 {key} 不在指定分支或不可分类")
        rows[key] = row
        plan.append(
            {
                "key": key,
                "title": data.get("title"),
                "version": row["version"],
                "original": sorted(branch[c] for c in within),
                "preserve": sorted(current - within),
                "target": name,
                "target_key": target,
                "changed": within != {target},
                "reason": entry["reason"],
            }
        )
    preview = {
        "collection": parent,
        "branch": branch,
        "create": list(create.values()),
        "items": plan,
    }
    token = hashlib.sha256(json.dumps(preview, sort_keys=True).encode()).hexdigest()[
        :16
    ]
    if confirmation is None:
        return dict(preview, confirmation=token)
    if confirmation != token:
        raise ValueError("分类、条目或方案已变化，请重新预览")

    created, moved = {}, []
    try:
        for name in create.values():
            created[name] = lib.create(
                "collections", {"name": name, "parentCollection": parent}
            )
        for change in plan:
            if not change["changed"]:
                continue
            key = change["key"]
            target = change["target_key"] or created[change["target"]]
            updated = {
                **rows[key]["data"],
                "collections": [*change["preserve"], target],
            }
            resource = "items/" + key
            lib.write(
                "PUT",
                resource,
                updated,
                **{"If-Unmodified-Since-Version": str(change["version"])},
            )
            actual = lib.get(resource).json()["data"]["collections"]
            if set(actual) != set(updated["collections"]):
                raise ValueError("写入结果与预览不符")
            moved.append(key)
    except (OSError, ValueError, KeyError, httpx.HTTPError) as exc:
        raise ValueError(
            f"分类未全部完成，已确认新建 {created}、已核对条目 {moved}。请检查 Zotero 实际状态，勿自动重试。"
        ) from exc
    return {"created": created, "moved": moved, "sync_required": bool(moved or created)}
