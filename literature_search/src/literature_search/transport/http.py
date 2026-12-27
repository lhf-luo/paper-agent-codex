"""可注入 httpx 客户端的 HTTP 层；不包含论文或来源解析逻辑。"""

import asyncio
import math
import os
from collections.abc import Collection, Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from literature_search.errors import ProviderConfigurationError, ProviderRequestError
from literature_search.transport.rate_limit import RateLimiter

PROXY_ENV = "LITERATURE_HTTP_PROXY"


def proxy_address() -> str | None:
    value = os.getenv(PROXY_ENV, "").strip()
    if not value:
        return None
    try:
        parts = urlsplit(value)
        if (
            parts.scheme in ("http", "https")
            and parts.hostname
            and parts.port != 0
            and not parts.query
            and not parts.fragment
            and parts.path in ("", "/")
            and not any(c.isspace() for c in value)
        ):
            return value
    except ValueError:
        pass
    raise ProviderConfigurationError("proxy", f"{PROXY_ENV} 格式无效")


class HttpTransport:
    """管理自建客户端；注入客户端的关闭责任仍属于调用方。"""

    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        *,
        timeout: float = 30.0,
        max_retries: int = 2,
    ) -> None:
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout 必须是有限正数")
        if type(max_retries) is not int or max_retries < 0:
            raise ValueError("max_retries 必须是非负整数")
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            follow_redirects=True, trust_env=False
        )
        self._proxy_client: httpx.AsyncClient | None = None
        self._timeout = timeout
        self._max_retries = max_retries
        self._limiter = RateLimiter()

    def _route(self, provider: str, use_proxy: bool) -> httpx.AsyncClient:
        # Injected clients control their own routing, including MockTransport.
        if not self._owns_client or not use_proxy or provider == "dblp_local":
            return self._client
        if self._proxy_client is None:
            address = proxy_address()
            if not address:
                raise ProviderConfigurationError(
                    provider, f"已开启代理但未设置 {PROXY_ENV}"
                )
            self._proxy_client = httpx.AsyncClient(
                proxy=address, follow_redirects=True, trust_env=False
            )
        return self._proxy_client

    async def get_text(
        self,
        url: str,
        params: Mapping[str, str | int],
        *,
        provider: str,
        min_interval: float,
        accept: str = "application/atom+xml",
        use_proxy: bool = False,
        headers: Mapping[str, str] | None = None,
        sensitive_params: Collection[str] = (),
    ) -> tuple[str, str]:
        """GET 返回正文和脱敏后的最终 URL；临时错误重试，取消直接传播。"""
        return await self.request_text(  # 只给URL，查询语句，offset,每页的大小。
            "GET",
            url,
            params,
            provider=provider,
            use_proxy=use_proxy,
            min_interval=min_interval,
            accept=accept,
            headers=headers,
            sensitive_params=sensitive_params,
        )

    async def request_text(
        self,
        method: str,
        url: str,
        params: Mapping[str, str | int],
        *,
        provider: str,
        min_interval: float,
        accept: str = "application/json",
        use_proxy: bool = False,
        headers: Mapping[str, str] | None = None,
        sensitive_params: Collection[str] = (),
        json_body: object = None,
    ) -> tuple[str, str]:
        """仅用于只读查询 GET/POST；批量查询共享限流、重试、脱敏规则。"""
        if method not in ("GET", "POST"):
            raise ValueError("只支持 GET 或查询用途的 POST")
        client = self._route(provider, use_proxy)
        request_headers = {
            "User-Agent": "literature-search/0.1.0",
            "Accept": accept,
        }
        if headers:
            request_headers.update(headers)
        retries = 0 if provider == "dblp_local" else self._max_retries
        for attempt in range(retries + 1):
            await self._limiter.wait(provider, min_interval)
            try:
                response = await client.request(
                    method,
                    url,
                    params=params,
                    timeout=self._timeout,
                    headers=request_headers,
                    json=json_body,
                    **({"follow_redirects": False} if provider == "dblp_local" else {}),
                )
            except httpx.TransportError as error:
                if attempt == retries:
                    raise ProviderRequestError(
                        f"{provider} 网络请求失败：{type(error).__name__}"
                    ) from error
                await asyncio.sleep(2**attempt)
                continue
            retryable = (
                response.status_code in {408, 425, 429} or response.status_code >= 500
            )
            if retryable and attempt < retries:
                await asyncio.sleep(self._retry_delay(response, attempt))
                continue
            if not response.is_success:
                raise ProviderRequestError(
                    f"{provider} 返回 HTTP {response.status_code}",
                    status_code=response.status_code,
                )
            return response.text, redact_url(str(response.url), sensitive_params)
        raise AssertionError("unreachable")

    @staticmethod
    def _retry_delay(response: httpx.Response, attempt: int) -> float:
        """遵循 Retry-After 秒数或 HTTP 日期，否则指数退避。"""
        value = response.headers.get("Retry-After", "")
        try:
            seconds = float(value)
            if math.isfinite(seconds) and seconds >= 0:
                return seconds
        except ValueError:
            pass
        try:
            retry_at = parsedate_to_datetime(value)
            return max(0.0, (retry_at - datetime.now(UTC)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return float(2**attempt)

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()
            if self._proxy_client is not None:
                await self._proxy_client.aclose()


def redact_url(url: str, sensitive_params: Collection[str]) -> str:
    """替换查询串中的敏感值；不改变未包含敏感参数的 URL。"""
    if not sensitive_params:
        return url
    parts = urlsplit(url)
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    if not any(key in sensitive_params for key, _ in pairs):
        return url
    redacted = [
        (key, "REDACTED" if key in sensitive_params else value) for key, value in pairs
    ]
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(redacted), parts.fragment)
    )
