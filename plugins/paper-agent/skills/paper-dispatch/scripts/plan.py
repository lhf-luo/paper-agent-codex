"""List scoped Zotero reading targets without extracting text or creating chats."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "research-notes/scripts"))
import note_sync
import paper_identity


def plan(tree, scope):
    papers, review = [], []

    def skip(keys, reason):
        titles = list(dict.fromkeys(tree.details[k][0] for k in keys))
        review.append({"keys": keys, "titles": titles, "reason": reason})

    remaining = set(tree.items)
    groups = []
    for keys, common, conflicts in paper_identity.Identity(tree).groups(weak=True):
        remaining.difference_update(keys)
        if conflicts or not common:
            skip(keys, "同名或标识冲突，需核对条目")
            continue
        groups.append(keys)
    groups.extend([key] for key in sorted(remaining))

    for keys in groups:
        attachments = [(k, a) for k in keys for a, _ in tree.attachments[k]]
        if not attachments:
            skip(keys, "无 PDF 附件")
            continue
        if len(attachments) == 1:
            key, attachment = attachments[0]
            path = paper_identity.local_file(attachment)
        else:
            # Only compare file hashes when there are competing attachments.
            candidates = {}
            for k in keys:
                for pdf, digest in paper_identity.pdfs(tree, k).values():
                    candidates.setdefault(digest, (k, pdf))
            if len(candidates) > 1:
                skip(keys, "有多份不同的 PDF")
                continue
            key, path = next(iter(candidates.values()), (keys[0], None))
        if path is None:
            skip(keys, "未定位到本地 PDF")
            continue
        paper = {
            "title": tree.details[key][0],
            "key": key,
            "collection_key": tree.choose(tree.items[key] & scope),
            "pdf_path": str(path),
        }
        if len(keys) > 1:
            paper["duplicate_keys"] = sorted(set(keys) - {key})
        papers.append(paper)
    return {"papers": papers, "review": review}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collection", required=True)
    parser.add_argument("--recursive", action="store_true")
    args = parser.parse_args()
    try:
        tree = note_sync.snapshot(
            None, collection=args.collection, recursive=args.recursive, audit=True
        )
        result = plan(tree, tree.select(args.collection, args.recursive))
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
