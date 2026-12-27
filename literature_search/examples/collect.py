"""演示注册表驱动的多来源收集；运行时会发送真实网络请求。"""

import argparse
import asyncio

from literature_search import LiteratureCollector, SearchRequest, TextQuery, TextTerm


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--providers",
        nargs="+",
        default=["arxiv", "dblp", "openalex", "semanticscholar"],
    )
    parser.add_argument("--query", default="graph learning")
    parser.add_argument("--list", action="store_true", help="只列出来源，不请求网络")
    args = parser.parse_args()
    print("已注册 Provider：", LiteratureCollector.available_providers())
    if args.list:
        return
    request = SearchRequest(
        query=TextQuery(all_of=(TextTerm(args.query),)),
        page_size=10,
        max_pages=2,  # 每个来源最多两页，不是所有来源合计两页。
        max_results=20,
    )
    async with LiteratureCollector(concurrency=2) as collector:
        result = await collector.collect(request, providers=args.providers)
    print("\n收集状态：", result.status)
    print("返回论文数量（未去重）：", len(result.papers))
    print("去重合并后论文数量：", len(result.unique_papers))
    for report in result.reports:
        print(f"\n[{report.provider}] {report.status}")
        print(
            f"页数：{len(report.pages)}，论文数：{len(report.papers)}，截断：{report.truncated}"
        )
        print(f"耗时：{report.elapsed_seconds:.2f} 秒")
        if report.error_type:
            print(f"错误：{report.error_type}：{report.error_message}")
        for page in report.pages:
            for warning in page.warnings:
                print("提示：", warning)
        for paper in report.papers:
            print(" -", paper.metadata.title)

    print("\n=== 去重合并后的论文 ===")
    for paper in result.unique_papers:
        info = paper.metadata
        print(info.title)
        print(f"  DOI={info.doi}，年份={info.year}，外链数={len(info.external_urls)}")
        for source in paper.sources:
            print(f"  [{source.provider}] {source.source_id} 引用数={source.citation_count}")


if __name__ == "__main__":
    asyncio.run(main())
