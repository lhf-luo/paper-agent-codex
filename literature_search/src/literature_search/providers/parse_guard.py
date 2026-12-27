"""识别反爬/人机验证页面；解析失败不应伪装成普通空结果。"""

from literature_search.errors import ProviderBlockedError

_BLOCK_MARKERS = (
    "anubis",
    "making sure you're not a bot",
    "captcha",
    "cf-chl",
    "attention required",
    "access denied",
    "just a moment",
)


def ensure_not_block_page(raw: str, provider: str) -> None:
    """HTML 或挑战页特征明显时抛出统一异常；正常 JSON/XML 不在此处理。"""
    head = raw.lstrip()[:4096].casefold()
    looks_html = head.startswith("<!doctype html") or head.startswith("<html")
    if looks_html or any(marker in head for marker in _BLOCK_MARKERS):
        raise ProviderBlockedError(f"{provider} 页面无法解析，可能受到反爬限制")
