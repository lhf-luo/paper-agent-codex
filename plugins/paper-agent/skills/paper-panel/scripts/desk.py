"""One workspace snapshot. Only a visible, loaded reader can be current."""

import re
from pathlib import Path
from threading import Lock

import runs

DOC = re.compile(
    r"z:[A-Z0-9]{8}:[A-Z0-9]{8}|s:SR_\d{8}_\d{6}_[a-f0-9]{8}:[a-f0-9]{16}:[1-9]\d{0,2}"
)


class Desk:
    def __init__(self):
        self.lock = Lock()
        self.path = runs.run_root() / ".desk.json"
        self.state = (
            runs.read(self.path)
            if self.path.is_file()
            else {"tabs": [], "positions": {}, "recent": []}
        )
        self.loaded = {}

    def register(self, uid, path, paper, digest=None):
        # The browser can select an ID but never supplies a filesystem path.
        with self.lock:
            self.loaded[uid] = dict(
                path=str(path),
                title=paper["title"],
                doi=paper.get("doi"),
                arxiv_id=paper.get("arxiv_id"),
                year=paper.get("year"),
                venue=paper.get("venue"),
                pdf_sha256=digest,
            )

    def update(self, body):
        with self.lock:
            if body.get("op") == "load":
                return {k: v for k, v in self.state.items() if k != "current"}
            tabs = body["tabs"]
            active = body.get("active")
            view = body["view"]
            if (
                view not in ("library", "search")
                or not isinstance(tabs, list)
                or len(tabs) > 100
            ):
                raise ValueError("无效的面板状态")
            saved = {}
            for tab in tabs:
                uid = tab["uid"]
                if not DOC.fullmatch(uid) or uid in saved:
                    raise ValueError("无效的论文标签")
                saved[uid] = {"uid": uid, "title": str(tab["title"])[:600]}
                if tab.get("zotero") and re.fullmatch(r"[A-Z0-9]{8}", tab["zotero"]):
                    saved[uid]["zotero"] = tab["zotero"]
                if isinstance(tab.get("collection"), str) and re.fullmatch(
                    r"[A-Z0-9]{8}", tab["collection"]
                ):
                    saved[uid]["collection"] = tab["collection"]
            if active and active not in saved:
                raise ValueError("阅读标签已关闭")
            current = None
            positions = self.state["positions"]
            recent = self.state["recent"]
            if active and body.get("ready") and active in self.loaded:
                page = body["page"]
                scale = body.get("scale", "page-width")
                x, y = body.get("x", 0), body.get("y", 0)
                if (
                    type(page) is not int
                    or not 1 <= page <= 100000
                    or not (scale == "page-width" or 0.05 <= float(scale) <= 10)
                    or not (0 <= x <= 1 and 0 <= y <= 1)
                ):
                    raise ValueError("无效的阅读位置")
                current = dict(self.loaded[active], page=page)
                positions[active] = dict(page=page, scale=scale, x=x, y=y)
                if saved[active].get("collection"):
                    current["collection_key"] = saved[active]["collection"]
                parts = active.split(":")
                if parts[0] == "z":
                    current.update(
                        source="zotero", zotero_key=parts[1], attachment=parts[2]
                    )
                else:
                    current.update(
                        source="search", run=parts[1], batch=parts[2], id=int(parts[3])
                    )
                    if saved[active].get("zotero"):
                        current["zotero_key"] = saved[active]["zotero"]
                    runs.write(
                        Path(current["path"]).with_suffix(".json"),
                        {k: v for k, v in current.items() if k != "path"},
                    )
                recent = [saved[active]] + [
                    row for row in recent if row["uid"] != active
                ][:49]
            self.state = dict(
                view=view,
                tabs=list(saved.values()),
                active=active,
                positions=positions,
                current=current,
                recent=recent,
                folder=str(body.get("folder", ""))[:32],
            )
            runs.write(self.path, self.state)
            return {"ok": True}

    def deactivate(self):
        with self.lock:
            if self.state.get("current"):
                self.state["current"] = None
                runs.write(self.path, self.state)
