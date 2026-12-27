"""Show one batch to the model. Never infer a decision for a paper."""

import argparse
import asyncio
import hashlib
import json
import re
import sys
from pathlib import Path


def load(path, *, full=False):
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig")
    if path.suffix.lower() == ".txt":
        rows = [{"title": line} for line in text.splitlines() if line.strip()]
    else:
        rows = json.loads(text)
        if isinstance(rows, dict):
            if rows.get("next_cursor"):
                raise ValueError("DBLP 结果还有下一页，请先合并查询结果。")
            rows = rows.get("items")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 500:
        raise ValueError("需要 1 至 500 篇候选论文，不会自动截断。")
    # New SDK items carry full sources; expose only the merged metadata to the model.
    metadata = [
        row.get("metadata", row) if isinstance(row, dict) else row for row in rows
    ]
    for i, row in enumerate(metadata, 1):
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("title"), str)
            or not row["title"].strip()
        ):
            raise ValueError(f"第 {i} 条缺少有效标题。")
    return hashlib.sha256(raw).hexdigest()[:16], rows if full else metadata


def numbers(spec, count):
    if not isinstance(spec, str):
        raise TypeError("编号必须是字符串，如 1,3-5。")
    ids = set()
    for item in spec.split(",") if spec.strip() else ():
        if not re.fullmatch(r"[0-9]+(?:-[0-9]+)?", item.strip()):
            raise ValueError(f"无效编号：{item}")
        bounds = list(map(int, item.split("-")))
        start, end = bounds[0], bounds[-1]
        if not 1 <= start <= end <= count:
            raise ValueError(f"编号越界或倒序：{item}")
        for i in range(start, end + 1):
            if i in ids:
                raise ValueError(f"编号重复：{i}")
            ids.add(i)
    return ids


VISIBLE = ("keep", "background", "check")


def verify(batch, count, decisions):
    if not isinstance(decisions, dict) or decisions.get("batch") != batch:
        raise ValueError("批次不符，请核对原始候选文件。")
    groups = {}
    seen = set()
    for label in (*VISIBLE, "exclude"):
        if label == "background" and label not in decisions:
            continue  # Original three-way screening files.
        ids = numbers(decisions.get(label), count)
        if seen & ids:
            raise ValueError(f"分组冲突：{sorted(seen & ids)}")
        seen.update(ids)
        groups[label] = ids
    missing = set(range(1, count + 1)) - seen
    if missing:
        raise ValueError(f"尚未判断：{sorted(missing)}")
    return groups


def visible_ids(groups):
    return set().union(*(groups.get(group, ()) for group in VISIBLE))


def print_titles(batch, rows, spec=None):
    count = len(rows)
    ids = range(1, count + 1) if spec is None else sorted(numbers(spec, count))
    print(f"batch={batch} count={count}")
    for i in ids:
        print(i, " ".join(rows[i - 1]["title"].split()), sep="\t")
    print(f"end={batch} count={count}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("titles", "verify", "abstracts", "get_papers"):
        cmd = sub.add_parser(name)
        cmd.add_argument("source", type=Path)
        if name == "titles":
            cmd.add_argument("--ids", help="补读指定编号，如 51-100，保留全批次编号")
        if name != "titles":
            cmd.add_argument("decisions", type=Path)
        if name == "abstracts":
            cmd.add_argument("ids")
        if name == "get_papers":
            cmd.add_argument(
                "--ids", help="默认读取直接相关、背景和待核项；也可指定 1,3-5"
            )
            cmd.add_argument(
                "--fields",
                nargs="+",
                default=["abstract"],
                choices=[
                    "title",
                    "abstract",
                    "authors",
                    "year",
                    "venue",
                    "doi",
                    "arxiv_id",
                    "landing_url",
                    "pdf_url",
                    "external_urls",
                ],
            )
            cmd.add_argument(
                "--offline", action="store_true", help="仅使用原记录及批次缓存"
            )
    args = parser.parse_args()
    batch, rows = load(args.source, full=args.action == "get_papers")
    count = len(rows)
    if args.action == "titles":
        print_titles(batch, rows, args.ids)
        return
    groups = verify(
        batch, count, json.loads(args.decisions.read_text(encoding="utf-8-sig"))
    )
    if args.action == "verify":
        print(" ".join(f"{key}={len(ids)}" for key, ids in groups.items()))
        return
    if args.action == "get_papers":
        from get_papers import get_papers

        allowed = visible_ids(groups)
        selected = allowed if args.ids is None else numbers(args.ids, count)
        if not selected <= allowed:
            raise ValueError(
                f"不能对已排除的编号请求补全：{sorted(selected - allowed)}"
            )
        items = asyncio.run(
            get_papers(
                args.source,
                batch,
                rows,
                sorted(selected),
                args.fields,
                offline=args.offline,
            )
        )
        for item in items:
            print(json.dumps(item, ensure_ascii=False))
        return
    ids = numbers(args.ids, count)
    if not ids <= visible_ids(groups):
        raise ValueError("不能读取已排除的编号")
    for i in sorted(ids):
        print(i, rows[i - 1].get("abstract") or "[无摘要]", sep="\t")


if __name__ == "__main__":
    try:
        main()
    except (OSError, TypeError, ValueError) as error:
        sys.exit(str(error))
