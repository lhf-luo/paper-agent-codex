"""PDF resources and workspace files for the embedded reader."""

import ipaddress
import json
import re
import socket
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit
from zipfile import ZipFile

ASSETS = Path(__file__).resolve().parents[1] / "assets"
LIMIT = 64 * 1024 * 1024


def asset(name):
    if name in {"reader.html", "reader.css", "reader.js", "icons.js"}:
        return (ASSETS / name).read_bytes()
    with ZipFile(ASSETS / "pdfjs.zip") as archive:
        return archive.read(name)


def download(client, url):
    for _ in range(5):
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username is not None
            or parts.port not in (None, 443)
            or not all(
                ipaddress.ip_address(info[4][0]).is_global
                for info in socket.getaddrinfo(parts.hostname, 443)
            )
        ):
            raise ValueError("该链接不支持直接阅读，请选择本地 PDF。")
        with client.stream("GET", url, follow_redirects=False, timeout=25) as res:
            if res.next_request:
                url = str(res.next_request.url)
                continue
            res.raise_for_status()
            content = bytearray()
            for chunk in res.iter_bytes(65536):
                content.extend(chunk)
                if len(content) > LIMIT:
                    raise ValueError("PDF 超过 64 MB，请从对话打开本地原件。")
            return bytes(content)
    raise ValueError("无法直接获取原文，请选择本地 PDF。")


def pdf_path(folder, batch, number):
    if (
        not re.fullmatch(r"[a-f0-9]{16}", batch)
        or type(number) is not int
        or number < 1
    ):
        raise ValueError("无效的论文编号")
    path = folder / "pdf" / f"{batch}-{number}.pdf"
    if path.resolve() != path:
        raise ValueError("无效的论文路径")
    return path


def prepare(path, paper, client, upload=None):
    if upload is None and path.is_file():
        return path.read_bytes()
    if upload is None:
        url = paper.get("pdf_url")
        if not url and paper.get("arxiv_id"):
            url = "https://arxiv.org/pdf/" + paper["arxiv_id"]
        if not url:
            raise ValueError("没有可直接访问的 PDF，请选择这篇论文的本地文件。")
        upload = download(client, url)
    if len(upload) > LIMIT or not upload.startswith(b"%PDF-"):
        raise ValueError("未取得有效的 PDF，请选择本地文件。")
    path.parent.mkdir(exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(upload)
    Path(temp.name).replace(path)
    return upload


def position(path):
    state = path.with_suffix(".json")
    return (
        json.loads(state.read_text(encoding="utf-8"))["page"] if state.is_file() else 1
    )
