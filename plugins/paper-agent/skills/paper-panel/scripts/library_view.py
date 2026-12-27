"""Read-only projection of the personal library, without file paths or API keys."""

import re
from collections import defaultdict

from desktop_zotero import normalize_arxiv_id, normalize_doi
from library import creators_from_item, year_from_date
from panel_data import ccf


def metadata(row):
    data = row["data"]
    venue = next(
        (
            data[k]
            for k in (
                "publicationTitle",
                "proceedingsTitle",
                "conferenceName",
                "repository",
                "bookTitle",
            )
            if data.get(k)
        ),
        "",
    )
    match = re.search(r"arxiv:\s*(\S+)", data.get("extra", ""), re.I)
    return dict(
        key=row["key"],
        title=data.get("title") or "无标题",
        authors=creators_from_item(data),
        year=year_from_date(data.get("date")),
        venue=venue,
        ccf=ccf(venue)[0],
        doi=normalize_doi(data.get("DOI")),
        arxiv_id=normalize_arxiv_id(
            match[1] if match else data.get("url"), keep_version=True
        ),
        collections=data.get("collections", []),
        added=data.get("dateAdded", ""),
    )


def snapshot(lib):
    folders = [
        dict(
            key=r["key"],
            name=r["data"]["name"],
            parent=r["data"].get("parentCollection") or "",
        )
        for r in lib.pages("collections")
    ]
    attachments = defaultdict(list)
    for row in lib.pages("items", itemType="attachment"):
        d = row["data"]
        if d.get("contentType") == "application/pdf" or (
            d.get("filename") or ""
        ).lower().endswith(".pdf"):
            attachments[d.get("parentItem") or row["key"]].append(
                {
                    "key": row["key"],
                    "name": d.get("filename") or d.get("title") or "PDF",
                }
            )
    papers = []
    for row in lib.pages("items/top"):
        kind = row["data"]["itemType"]
        if kind in ("note", "annotation") or (
            kind == "attachment" and row["key"] not in attachments
        ):
            continue
        papers.append(dict(**metadata(row), pdfs=attachments[row["key"]]))
    return dict(folders=folders, papers=papers)


def item(lib, key):
    if not isinstance(key, str) or not re.fullmatch(r"[A-Z0-9]{8}", key):
        raise ValueError("无效的 Zotero 编号")
    return lib.get("items/" + key).json()


def detail(lib, key):
    data = item(lib, key)["data"]
    return {
        "abstract": data.get("abstractNote", ""),
        "url": data.get("url", ""),
        "tags": [tag["tag"] for tag in data.get("tags", []) if tag.get("tag")],
    }


def open_pdf(lib, key, attachment):
    parent = item(lib, key)
    row = item(lib, attachment) if attachment != key else parent
    data = row["data"]
    if (
        data["itemType"] != "attachment"
        or (data.get("parentItem") or row["key"]) != key
    ):
        raise ValueError("附件与条目不符，请刷新文库。")
    path = next(lib.local_pdfs(row), None)
    if not path:
        raise ValueError("本机缺少 PDF，请在 Zotero 中下载或添加附件后重试。")
    return metadata(parent), path
