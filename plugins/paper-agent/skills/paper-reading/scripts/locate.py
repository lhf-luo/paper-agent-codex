"""Find a local PDF by name, without reading its pages or searching online."""

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "zotero/scripts"))
from desktop_zotero import LocalLibrary  # noqa: E402

LIMIT = 5


def normalized(value):
    text = unicodedata.normalize("NFKC", value).casefold().removesuffix(".pdf")
    return re.sub(r"[\W_]+", "", text.replace("+", " plus ").replace("#", " sharp "))


def workspace_pdfs(root, key):
    for folder, dirs, files in root.walk():
        dirs[:] = [
            d
            for d in dirs
            if not d.startswith(".")
            and d not in {"node_modules", "__pycache__", "venv"}
            and folder / d != root / "data/search_runs"
            and not (folder / d).is_junction()
        ]
        for name in files:
            path = folder / name
            if (
                path.suffix.lower() == ".pdf"
                and key in normalized(path.stem)
                and not path.is_symlink()
                and path.is_file()
            ):
                yield path, path.stem, None


def cached_pdfs(root, key):
    for path in (root / "data/search_runs").glob("SR_*/pdf/*.pdf"):
        state = path.with_suffix(".json")
        if path.resolve() != path or state.resolve() != state:
            continue
        try:
            title = json.loads(state.read_text(encoding="utf-8-sig"))["title"]
        except (ValueError, OSError, KeyError, TypeError):
            continue
        if isinstance(title, str) and key in normalized(title):
            yield path, title, None


def library_pdfs(library, query, key):
    for item in library.pages("items/top", q=query):
        data = item["data"]
        title = data.get("title", "")
        if data.get("itemType") in ("note", "annotation") or key not in normalized(
            title
        ):
            continue
        year = re.search(r"\b\d{4}\b", data.get("date", ""))
        paths = list(library.local_pdfs(item))
        for path in paths or [None]:
            yield path, title, year[0] if year else None


def locate(query, root, library, source=None):
    query = re.sub(r"\.pdf$", "", query.strip(), flags=re.I)
    key = normalized(query)
    if not key:
        raise ValueError("需要论文名称")
    unavailable = False
    missing = []
    for name, rows in [
        ("workspace", workspace_pdfs(root, key)),
        ("zotero", library_pdfs(library, query, key)),
        ("cache", cached_pdfs(root, key)),
    ]:
        if source and name != source:
            continue
        candidates = {}
        try:
            for path, title, year in rows:
                if path is None:
                    if len(missing) < LIMIT:
                        missing.append({"title": title, "year": year})
                    continue
                candidates[path] = {"title": title, "pdf_path": str(path)}
                if year:
                    candidates[path]["year"] = year
                if len(candidates) > LIMIT:
                    break
        except httpx.HTTPError:
            unavailable = True
            continue
        if len(candidates) == 1:
            match = next(iter(candidates.values()))
            return {
                "status": "found",
                "source": name,
                "title": match["title"],
                "pdf_path": match["pdf_path"],
            }
        if candidates:
            return {
                "status": "ambiguous",
                "source": name,
                "candidates": list(candidates.values())[:LIMIT],
                "more": len(candidates) > LIMIT,
            }
    if missing and not unavailable:
        return {"status": "missing_pdf", "source": "zotero", "items": missing}
    return {"status": "not_found", **({"zotero": "unavailable"} if unavailable else {})}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query")
    parser.add_argument("--source", choices=["workspace", "zotero", "cache"])
    args = parser.parse_args()
    try:
        with httpx.Client(trust_env=False, timeout=4) as client:
            result = locate(
                args.query, Path.cwd().resolve(), LocalLibrary(client), args.source
            )
        print(json.dumps(result, ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f"未能完成 PDF 定位：{exc}")
