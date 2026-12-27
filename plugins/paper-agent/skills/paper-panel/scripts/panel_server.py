"""Serve a workspace desk, even without a search history."""

import argparse
import json
import mimetypes
import os
import secrets
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import parse_qs, urlsplit

import httpx

PANEL = Path(__file__).resolve().parents[1]
for module in ("paper-search", "paper-reading", "zotero", "research-notes"):
    sys.path.insert(0, str(PANEL.parent / module / "scripts"))

import library_view  # noqa: E402
import reader  # noqa: E402
import runs  # noqa: E402
from desk import Desk  # noqa: E402
from panel_data import ASSETS, history, panel_data  # noqa: E402
from reading_marks import Marks  # noqa: E402
from zotero_local import SearchLibrary  # noqa: E402

FILES = {
    "/": "index.html",
    "/search.js": "search.js",
    "/desk.js": "desk.js",
    "/marks.js": "marks.js",
    "/library.js": "library.js",
    "/desk.css": "desk.css",
    "/icons.js": "icons.js",
    "/style.css": "style.css",
}


class Panel:
    def __init__(self, run_id, library):
        self.run_id = run_id
        self.library = library
        self.pending = {}
        self.lock = threading.Lock()
        self.instance = secrets.token_hex(12)
        self.desk = Desk()
        self.marks = Marks()

    def papers(self, run_id):
        data = panel_data(run_id)
        for paper in data["papers"]:
            uid = f"s:{run_id}:{data['batch']}:{paper['id']}"
            digest = None
            if not any(paper.get(k) for k in ("doi", "arxiv_id", "zotero_key")):
                cached = reader.pdf_path(
                    runs.folder(run_id), data["batch"], paper["id"]
                ).with_suffix(".json")
                if cached.is_file() and cached.resolve() == cached:
                    digest = runs.read(cached).get("pdf_sha256")
            self.marks.register(uid, {**paper, "pdf_sha256": digest})
        self.run_id = run_id
        runs.write(runs.run_root() / ".last-view.json", {"run": run_id})
        return data

    def action(self, endpoint, body):
        with self.lock:
            if endpoint == "/collections":
                return self.library.destinations()
            run_id = body.get("run", self.run_id)
            data = panel_data(run_id)
            if body.get("batch", data["batch"]) != data["batch"]:
                raise ValueError("检索批次已变化，请刷新后重新选择")
            ids = body.get("ids")
            if (
                not isinstance(ids, list)
                or not ids
                or any(type(i) is not int for i in ids)
            ):
                raise ValueError("请先选择论文")
            rows = {p["id"]: p for p in data["papers"]}
            if len(ids) != len(set(ids)) or not set(ids) <= rows.keys():
                raise ValueError("选择已变化，请刷新后重新选择")
            selected = [rows[i] for i in ids]
            dest = body.get("destination")
            if dest is not None:
                if not isinstance(dest, dict) or not all(
                    isinstance(dest.get(k), str) for k in ("key", "name")
                ):
                    raise ValueError("分类格式错误")
                dest = {"key": dest["key"], "name": dest["name"].strip()}
                if not any(dest.values()) or len(dest["name"]) > 150:
                    raise ValueError("请选择或新建分类")
            signature = (run_id, data["batch"], tuple(ids), dest)
            if endpoint == "/preview":
                token = secrets.token_urlsafe(24)
                self.pending = {token: signature}
                return {
                    "token": token,
                    "items": [{"id": p["id"], "title": p["title"]} for p in selected],
                }
            if (
                endpoint != "/save"
                or self.pending.pop(body.get("token"), None) != signature
            ):
                raise ValueError("请重新预览并确认选择")
            return self.library.save(
                runs.folder(run_id), data["batch"], selected, target=dest
            )


class WorkspaceServer(ThreadingHTTPServer):
    def __init__(self, port, panel, idle_seconds):
        super().__init__(("127.0.0.1", port), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.panel = panel
        self.idle_seconds = idle_seconds
        self.last_seen = monotonic()

    def service_actions(self):
        if (
            monotonic() - self.last_seen >= self.idle_seconds
            and not self.panel.lock.locked()
        ):
            self.last_seen = monotonic()
            threading.Thread(target=self.shutdown, daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    def respond(self, value, code=200, mime="application/json", page=None):
        body = (
            value
            if isinstance(value, bytes)
            else json.dumps(value, ensure_ascii=False).encode()
        )
        self.send_response(code)
        self.send_header(
            "Content-Type",
            mime + ("; charset=utf-8" if mime.startswith("text/") else ""),
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        if page is not None:
            self.send_header("X-Page", str(page))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            (
                "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'; "
                "script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; font-src 'self' blob: data:"
                if self.path.startswith("/reader/")
                else "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
            ),
        )
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Host") != self.server.host:
            return self.respond({}, 403)
        url = urlsplit(self.path)
        if url.path == "/session":
            return self.respond({"instance": self.server.panel.instance})
        self.server.last_seen = monotonic()
        if url.path.startswith("/reader/"):
            name = url.path.removeprefix("/reader/")
            try:
                content = reader.asset(name)
            except (KeyError, OSError):
                return self.respond({}, 404)
            mime = (
                "text/javascript"
                if name.endswith((".js", ".mjs"))
                else mimetypes.guess_type(name)[0]
            )
            return self.respond(content, mime=mime or "application/octet-stream")
        if url.path in FILES:
            path = PANEL / "assets" / FILES[url.path]
            mime = {".html": "text/html", ".css": "text/css", ".js": "text/javascript"}[
                path.suffix
            ]
            return self.respond(path.read_bytes(), mime=mime)
        if url.path in ("/papers", "/runs"):
            try:
                if url.path == "/runs":
                    return self.respond(
                        {"runs": history(), "active": self.server.panel.run_id}
                    )
                run_id = parse_qs(url.query).get("run", [self.server.panel.run_id])[0]
                return self.respond(self.server.panel.papers(run_id))
            except (ValueError, OSError, KeyError):
                return self.respond(
                    {"error": "检索文件或初筛批次有变化，请核对后刷新。"}, 409
                )
        self.respond({}, 404)

    def read_paper(self, url):
        params = parse_qs(url.query)
        if "zotero" in params:
            if url.path != "/reader/open":
                return self.respond({}, 403)
            key, attachment = params["zotero"][0], params["attachment"][0]
            meta, path = library_view.open_pdf(
                self.server.panel.library.library, key, attachment
            )
            if path.stat().st_size > reader.LIMIT:
                return self.respond(
                    {"error": "文件超过 64 MB，请从对话直接打开原件。"}, 413
                )
            content = path.read_bytes()
            if not content.startswith(b"%PDF-"):
                raise ValueError("附件不是有效 PDF。")
            self.server.panel.marks.register(f"z:{key}", meta, content)
            self.server.panel.desk.register(
                f"z:{key}:{attachment}",
                path,
                meta,
                self.server.panel.marks.known[f"z:{key}"]["pdf_sha256"],
            )
            return self.respond(content, mime="application/pdf")
        run = params["run"][0]
        data = panel_data(run)
        number = int(params["id"][0])
        paper = next((p for p in data["papers"] if p["id"] == number), None)
        if not paper or data["batch"] != params["batch"][0]:
            return self.respond({"error": "清单已变化，请刷新。"}, 409)
        path = reader.pdf_path(runs.folder(run), data["batch"], number)
        upload = None
        if url.path == "/reader/upload":
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= reader.LIMIT:
                return self.respond({"error": "请选择 64 MB 以内的 PDF。"}, 413)
            upload = self.rfile.read(size)
        elif paper["saved"] and not path.is_file():
            attachment = self.server.panel.library.saved_pdf(
                runs.folder(run), data["batch"], number
            )
            if attachment.stat().st_size > reader.LIMIT:
                return self.respond(
                    {"error": "PDF 超过 64 MB，请从对话打开本地原件。"}, 413
                )
            upload = attachment.read_bytes()
        proxy = (
            os.getenv("LITERATURE_HTTP_PROXY")
            if upload is None and not path.exists()
            else None
        )
        with httpx.Client(
            trust_env=False, proxy=proxy or None, headers={"Accept": "application/pdf"}
        ) as client:
            content = reader.prepare(path, paper, client, upload)
        uid = f"s:{run}:{data['batch']}:{number}"
        self.server.panel.marks.register(uid, paper, content)
        self.server.panel.desk.register(
            uid, path, paper, self.server.panel.marks.known[uid]["pdf_sha256"]
        )
        return self.respond(
            content, mime="application/pdf", page=1 if upload else reader.position(path)
        )

    def do_POST(self):
        if (
            self.headers.get("Host") != self.server.host
            or self.headers.get("Origin") != "http://" + self.server.host
        ):
            return self.respond({}, 403)
        url = urlsplit(self.path)
        if url.path in ("/reader/open", "/reader/upload"):
            try:
                return self.read_paper(url)
            except ValueError as exc:
                return self.respond({"error": str(exc)}, 400)
            except (KeyError, OSError, httpx.HTTPError, httpx.InvalidURL):
                return self.respond(
                    {"error": "无法获取原文，请检查网络或选择本地 PDF。"}, 409
                )
        if self.headers.get_content_type() != "application/json" or self.path not in (
            "/preview",
            "/save",
            "/collections",
            "/stop",
            "/alive",
            "/library",
            "/detail",
            "/desk",
            "/marks",
        ):
            return self.respond({}, 403)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= (262144 if self.path == "/desk" else 16384):
                return self.respond({}, 400)
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                return self.respond({}, 400)
            self.server.last_seen = monotonic()
            if self.path == "/alive":
                return self.respond({})
            if self.path == "/desk":
                return self.respond(self.server.panel.desk.update(body))
            if self.path == "/marks":
                try:
                    result = self.server.panel.marks.ui(body)
                except (KeyError, TypeError, ValueError, OSError):
                    return self.respond(
                        {"error": "阅读标记不可用，请检查笔记仓库或刷新面板。"}, 409
                    )
                return self.respond(result)
            if self.path == "/library":
                snapshot = library_view.snapshot(self.server.panel.library.library)
                for paper in snapshot["papers"]:
                    self.server.panel.marks.register("z:" + paper["key"], paper)
                return self.respond(snapshot)
            if self.path == "/detail":
                return self.respond(
                    library_view.detail(
                        self.server.panel.library.library, body.get("key")
                    )
                )
            if self.path == "/stop":
                if self.server.panel.lock.locked():
                    return self.respond({"error": "请等待保存完成"}, 409)
                self.respond({"stopped": True})
                self.server.shutdown()
                return
            if self.path in ("/preview", "/save") and not all(
                body.get(k) for k in ("run", "batch", "destination")
            ):
                return self.respond({"error": "请选择检索记录和保存位置"}, 400)
            self.respond(self.server.panel.action(self.path, body))
        except httpx.HTTPStatusError as exc:
            self.respond(
                {
                    "error": f"Zotero 返回 {exc.response.status_code}，请核对本地授权和文库状态。"
                },
                409,
            )
        except httpx.HTTPError:
            self.respond(
                {
                    "error": "Zotero 未连接或请求超时。请检查桌面端和本地 API，重试前核对文库。"
                },
                503,
            )
        except ValueError as exc:
            self.respond({"error": str(exc)}, 400)
        except (TypeError, KeyError, OSError):
            self.respond({"error": "未能确认保存结果，请检查 Zotero 和本地任务。"}, 409)


def active_port(client):
    state = runs.run_root() / ".panel.json"
    try:
        info = runs.read(state)
        port = int(info["port"])
        response = client.get(f"http://127.0.0.1:{port}/session", timeout=1)
        if response.json().get("instance") == info["instance"]:
            return port
    except (OSError, ValueError, KeyError, httpx.HTTPError):
        pass
    return None


def default_run():
    available = history()
    if not available:
        return None
    last = runs.run_root() / ".last-view.json"
    if last.exists():
        previous = runs.read(last).get("run")
        if any(r["run"] == previous for r in available):
            return previous
    return available[0]["run"]


def launch(run_id=None, *, view="search"):
    """Start a workspace panel in its own uv environment, or reuse the active one."""
    if view == "search":
        run_id = run_id or default_run()
    if run_id:
        panel_data(run_id)
    with httpx.Client(trust_env=False, timeout=1) as client:
        port = active_port(client)
        if not port:
            child = subprocess.Popen(
                [
                    "uv",
                    "run",
                    "-q",
                    "--offline",
                    "--isolated",
                    "--frozen",
                    "--project",
                    str(ASSETS / "sdk"),
                    "python",
                    "-E",
                    "-B",
                    "-X",
                    "utf8",
                    __file__,
                    *([run_id] if run_id else []),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                start_new_session=os.name != "nt",
            )
            deadline = monotonic() + 12
            while not port and monotonic() < deadline:
                sleep(0.15)
                port = active_port(client)
                if child.poll() is not None:
                    break
        if not port:
            raise ValueError("面板尚未就绪，请单独启动 panel_server.py，不要重搜。")
        suffix = f"?run={run_id}" if run_id else (f"?view={view}" if view else "")
        return f"http://127.0.0.1:{port}/{suffix}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", nargs="?")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--idle-seconds", type=int, default=900)
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--view", choices=("library", "search"))
    args = parser.parse_args()
    if args.open:
        print(launch(args.run_id, view=args.view))
        return
    run_id = args.run_id or default_run()
    if args.run_id:
        panel_data(run_id)
    runs.run_root().mkdir(parents=True, exist_ok=True)
    ignore = runs.run_root() / ".gitignore"
    if not ignore.exists():
        with ignore.open("x", encoding="utf-8") as f:
            f.write("*\n!.gitignore\n")
    suffix = f"?run={args.run_id}" if args.run_id else ""
    with httpx.Client(timeout=12, trust_env=False) as client:
        port = active_port(client)
        if port:
            print(f"http://127.0.0.1:{port}/{suffix}", flush=True)
            return
        panel = Panel(run_id, SearchLibrary(client))
        with WorkspaceServer(args.port, panel, args.idle_seconds) as server:
            state = runs.run_root() / ".panel.json"
            runs.write(state, {"port": server.server_port, "instance": panel.instance})
            print(f"http://{server.host}/{suffix}", flush=True)
            try:
                server.serve_forever()
            finally:
                if (
                    state.exists()
                    and runs.read(state).get("instance") == panel.instance
                ):
                    panel.desk.deactivate()
                    state.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
