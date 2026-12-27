"""Semantic Scholar 特殊能力响应解析与标识符校验。"""

import re

from literature_search.providers.capability_models import Author, text_input

from .parser import parse_paper


def paper_identifier(value: str) -> str:
    value = text_input(value, "论文标识符")
    if re.fullmatch(r"[0-9a-fA-F]{40}", value):
        return value
    if value.startswith("10."):
        value = "DOI:" + value
    if not re.fullmatch(
        r"(?:DOI|ARXIV|MAG|ACL|PMID|PMCID|URL|CorpusId):\S+", value, re.I
    ):
        raise ValueError("不支持的 Semantic Scholar 标识符")
    prefixes = {
        key.casefold(): key
        for key in ("DOI", "ARXIV", "MAG", "ACL", "PMID", "PMCID", "URL", "CorpusId")
    }
    prefix, payload = value.split(":", 1)
    return f"{prefixes[prefix.casefold()]}:{payload}"


def batch_papers(value):
    if not isinstance(value, list):
        raise ValueError("批量响应必须是列表")
    return tuple(parse_paper(item) if item is not None else None for item in value)


def title_match(value):
    if not isinstance(value, dict):
        raise ValueError("标题匹配响应必须是对象")
    if "data" in value:
        if not isinstance(value["data"], list) or len(value["data"]) != 1:
            raise ValueError("标题匹配应返回 data 中一条论文")
        item = value["data"][0]
    else:
        item = value
    if not isinstance(item, dict):
        raise ValueError("标题匹配条目必须是对象")
    score = item.get("matchScore")
    if score is not None and (
        isinstance(score, bool) or not isinstance(score, (int, float))
    ):
        raise ValueError("matchScore 应为数值")
    return parse_paper(item), score


def author_response(value):
    records = value["data"]
    if not isinstance(records, list):
        raise ValueError("作者 data 应为列表")
    authors = []
    for item in records:
        identifier, name = item["authorId"], item["name"]
        if (
            not isinstance(identifier, str)
            or not isinstance(name, str)
            or not name.strip()
        ):
            raise ValueError("作者缺少 ID 或姓名")
        authors.append(
            Author(
                "semanticscholar",
                identifier,
                name,
                item.get("url"),
                {"semanticscholar": item},
            )
        )
    return tuple(authors), value.get("total"), next_offset(value)


def paper_page(value, edge):
    data = value["data"]
    if not isinstance(data, list):
        raise ValueError("论文 data 应为列表")
    records = []
    for item in data:
        if not isinstance(item, dict):
            raise ValueError("论文条目/引用边必须是对象")
        paper = item.get(edge) if edge else item
        if paper is not None and not isinstance(paper, dict):
            raise ValueError("引用边论文必须是对象或 null")
        if paper is not None and paper.get("paperId") is not None:
            records.append(parse_paper(paper))
    return tuple(records), value.get("total"), next_offset(value)


def next_offset(value):
    following = value.get("next")
    if following is not None and (type(following) is not int or following < 0):
        raise ValueError("next 必须是非负整数")
    return following
