"""Zotero desktop local API. No credentials or API responses go to the browser."""

import os
import re
import uuid
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

import httpx
import zotero_credentials as credentials

_DOI_PREFIX = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
_ARXIV_PREFIX = re.compile(
    r"^(?:arxiv:\s*|https?://(?:www\.|export\.)?arxiv\.org/(?:abs|pdf)/)", re.I
)
_ARXIV_ID = re.compile(r"(\d{4}\.\d{4,5}|[a-z][a-z.\-\d]*/\d{7})(?:v\d+)?")


def normalize_doi(value: str | None) -> str | None:
    """去除 DOI 前缀、空白并统一小写；非法或空值返回 None。"""
    if not isinstance(value, str):
        return None
    text = _DOI_PREFIX.sub("", value.strip()).strip().rstrip("/")
    return text.casefold() if re.fullmatch(r"10\.\d+/\S+", text) else None


def normalize_arxiv_id(value: str | None, *, keep_version: bool = False) -> str | None:
    """去重用基础 ID；按指定版本查询时保留版本号。"""
    if not isinstance(value, str):
        return None
    text = _ARXIV_PREFIX.sub("", value.strip()).casefold()
    text = re.split(r"[?#]", text, maxsplit=1)[0].rstrip("/").removesuffix(".pdf")
    match = _ARXIV_ID.fullmatch(text)
    if not match:
        return None
    return match[0] if keep_version else match[1]


BASE = "http://127.0.0.1:23119"
API = BASE + "/api/"
CONNECTOR = BASE + "/connector/"
CONNECTOR_HEADERS = {"X-Zotero-Connector-API-Version": "3"}
HEADERS = {
    "Zotero-API-Version": "3",
    "Zotero-Allowed-Request": "1",
    "Accept": "application/json",
}


class LocalLibrary:
    def __init__(self, client):
        self.client = client
        self.auth = {}
        self.single_use = False
        self.remembered = False

    def status(self):
        def ready(url, headers):
            try:
                return self.client.get(url, headers=headers, timeout=3).is_success
            except httpx.HTTPError:
                return False

        return {
            "local_api": ready(API, HEADERS),
            "connector": ready(CONNECTOR + "ping", CONNECTOR_HEADERS),
        }

    def get(self, resource, **params):
        response = self.client.get(
            API + "users/0/" + resource, headers=HEADERS, params=params
        )
        return response.raise_for_status()

    def selected_target(self):
        response = self.client.post(
            CONNECTOR + "getSelectedCollection", headers=CONNECTOR_HEADERS, json={}
        )
        data = response.raise_for_status().json()
        return {
            k: data.get(k)
            for k in ("libraryID", "libraryName", "id", "name", "editable")
        }

    def local_pdfs(self, item):
        """Resolve downloaded PDF attachments without reading document content."""
        rows = (
            [item]
            if item["data"]["itemType"] == "attachment"
            else self.pages(f"items/{item['key']}/children")
        )
        for row in rows:
            data = row["data"]
            if data["itemType"] != "attachment" or not (
                data.get("contentType") == "application/pdf"
                or data.get("filename", "").lower().endswith(".pdf")
            ):
                continue
            try:
                url = self.get(f"items/{row['key']}/file/view/url").text.strip()
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 404:
                    continue
                raise
            uri = urlsplit(url)
            if uri.scheme != "file" or uri.netloc not in ("", "localhost"):
                continue
            path = Path(url2pathname(uri.path))
            if path.is_absolute() and path.suffix.lower() == ".pdf" and path.is_file():
                yield path.resolve()

    def import_records(self, text, target):
        if not text.strip():
            raise ValueError("导入内容为空")
        if (
            target != self.selected_target()
            or not target.get("libraryID")
            or not target.get("editable")
        ):
            raise ValueError("目标文库不可写或已变化，请重新确认")
        response = self.client.post(
            CONNECTOR + "import",
            params={"session": uuid.uuid4().hex},
            headers={**CONNECTOR_HEADERS, "Content-Type": "text/plain"},
            content=text.encode("utf-8"),
        )
        response.raise_for_status()
        return {"status": response.status_code, "target": target}

    def authorize(self, *, retry_server=None):
        response = self.client.get(API, headers=HEADERS)
        response.raise_for_status()
        server = response.headers.get("Zotero-Server-ID")
        if not server:
            raise ValueError(
                "当前 Zotero 未提供本地写入授权，请检查版本和本地 API 设置"
            )
        if retry_server is not None and server != retry_server:
            raise ValueError("Zotero 数据库已切换，已停止写入，请重新预览")
        if self.auth.get("Zotero-Server-ID") == server:
            return
        self.auth = {}
        headers = {**HEADERS, "Zotero-Server-ID": server}
        key = (
            os.getenv("ZOTERO_LOCAL_API_KEY")
            if os.getenv("ZOTERO_SERVER_ID") == server
            else None
        )
        self.single_use = False
        self.remembered = False
        if not key and retry_server is None:
            key = credentials.read(server)
            self.remembered = bool(key)
        save_grant = False
        if not key:
            response = self.client.post(
                API + "local/authorize",
                headers=headers,
                json={"appName": "Paper Agent"},
                timeout=90,
            )
            response.raise_for_status()
            grant = response.json()
            key = grant.get("key")
            self.remembered = grant.get("remember") is True
            self.single_use = not self.remembered
            save_grant = self.remembered
        if not isinstance(key, str) or not re.fullmatch(r"[!-~]+", key):
            raise ValueError("未获得有效的 Zotero 写入授权")
        if save_grant:
            credentials.remember(server, key)
        self.auth = {**headers, "Zotero-API-Key": key}

    def write(self, method, resource, data, **headers):
        if not self.auth:
            self.authorize()
        for attempt in range(2):
            auth = self.auth
            if self.single_use:
                self.auth = {}
            response = self.client.request(
                method,
                API + "users/0/" + resource,
                headers={**auth, **headers},
                json=data,
            )
            if response.status_code not in (401, 412):
                return response.raise_for_status()
            self.auth = {}
            # Only a definite auth rejection permits one retry. A 412 could be
            # a changed item version or a different database.
            if response.status_code != 401 or not self.remembered:
                break
            server = auth["Zotero-Server-ID"]
            credentials.forget(server, auth["Zotero-API-Key"])
            if attempt:
                break
            self.authorize(retry_server=server)
        return response.raise_for_status()

    def pages(self, resource, **params):
        for start in range(0, 10000, 100):
            res = self.get(resource, limit=100, start=start, **params)
            rows = res.json()
            if not isinstance(rows, list):
                raise ValueError("Zotero 返回的列表格式错误")
            yield from rows
            if len(rows) < 100 or res.headers.get("Total-Results") == str(
                start + len(rows)
            ):
                return
        raise ValueError("Zotero 匹配结果过多，未写入")

    def create(self, resource, data):
        res = self.write("POST", resource, [data])
        saved = res.json().get("successful", {}).get("0")
        if not saved or not saved.get("key"):
            raise ValueError("Zotero 未确认写入，请检查条目字段")
        return saved["key"]

    def destinations(self):
        rows = {row["key"]: row["data"] for row in self.pages("collections")}

        def label(key):
            names = []
            seen = set()
            while key and key in rows and key not in seen:
                seen.add(key)
                names.append(rows[key]["name"])
                key = rows[key].get("parentCollection")
            return " / ".join(reversed(names))

        return sorted(
            [{"key": key, "path": label(key)} for key in rows],
            key=lambda r: r["path"].casefold(),
        )

    def collection(self, parent, names):
        rows = list(self.pages("collections"))
        parent = parent or False
        if parent and not any(row["key"] == parent for row in rows):
            raise ValueError("所选 Zotero 分类已不存在，请重新选择")
        if not names and not parent:
            raise ValueError("请选择或新建分类")
        for name in names:
            found = [
                r["key"]
                for r in rows
                if r["data"]["name"] == name
                and (r["data"].get("parentCollection") or False) == parent
            ]
            if len(found) > 1:
                raise ValueError("Zotero 存在重名分类，无法确定目标")
            parent = (
                found[0]
                if found
                else self.create(
                    "collections", {"name": name, "parentCollection": parent}
                )
            )
        return parent

    def existing(self, paper):
        doi = normalize_doi(paper.get("DOI"))
        arxiv = normalize_arxiv_id(paper.get("extra"))
        for query in dict.fromkeys([doi, arxiv, paper["title"]]):
            if not query:
                continue
            for row in self.pages("items/top", q=query, qmode="everything"):
                data = row["data"]
                if data["itemType"] in ("attachment", "note", "annotation"):
                    continue
                other = normalize_doi(data.get("DOI"))
                match = re.search(r"arxiv:\s*([^\s]+)", data.get("extra", ""), re.I)
                aid = normalize_arxiv_id(match[1] if match else data.get("url"))
                if (doi and other and doi != other) or (arxiv and aid and arxiv != aid):
                    continue
                if (doi and doi == other) or (arxiv and arxiv == aid):
                    return row
                if (
                    data.get("title", "").strip().casefold()
                    == paper["title"].strip().casefold()
                ):
                    raise ValueError("已有同名条目，标识符不足，请在 Zotero 中核对")
        return None

    def add(self, paper, key):
        existing = self.existing(paper)
        if not existing:
            return self.create("items", {**paper, "collections": [key]}), "imported"
        data = existing["data"]
        if key not in data.get("collections", []):
            updated = {**data, "collections": [*data.get("collections", []), key]}
            self.write(
                "PUT",
                "items/" + existing["key"],
                updated,
                **{"If-Unmodified-Since-Version": str(existing["version"])},
            )
        return existing["key"], "exists"
