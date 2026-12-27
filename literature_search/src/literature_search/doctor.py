"""Small, read-only checks. Never print request URLs, secrets or response bodies."""

import argparse
import asyncio
import os
from time import monotonic

import httpx

from literature_search.errors import (
    ProviderBlockedError,
    ProviderConfigurationError,
    ProviderRequestError,
    ProviderResponseError,
)
from literature_search.providers.dblp_local.provider import URL_ENV, service_url
from literature_search.providers.registry import get_provider, load_builtin_providers
from literature_search.search.models import SearchRequest
from literature_search.transport.http import PROXY_ENV, HttpTransport, proxy_address

ONLINE = ("arxiv", "dblp", "openalex", "semanticscholar")


async def probe(cls, transport, proxy, *, keys=False):
    request = SearchRequest(
        queries=[{"all_of": [{"text": "Attention Is All You Need", "phrase": True}]}],
        page_size=1,
        max_results=1,
        max_pages=1,
    )
    start = monotonic()
    try:
        async with (
            asyncio.timeout(22),
            cls(transport, environ=None if keys else {}) as provider,
        ):
            provider.use_proxy = proxy
            pages = [page async for page in provider.search_pages(request)]
            result = "OK" if any(p.papers for p in pages) else "EMPTY"
    except ProviderBlockedError:
        result = "BLOCKED"
    except ProviderRequestError as exc:
        if exc.status_code:
            result = f"HTTP_{exc.status_code}"
        elif isinstance(exc.__cause__, httpx.TimeoutException):
            result = "TIMEOUT"
        else:
            result = "NETWORK_ERROR"
    except TimeoutError:
        result = "TIMEOUT"
    except ProviderResponseError:
        result = "INVALID_RESPONSE"
    except (ProviderConfigurationError, ValueError, httpx.InvalidURL):
        result = "CONFIG_ERROR"
    return f"{result} {monotonic() - start:.1f}s"


async def check_online(name, transport, proxy_ok, with_keys):
    cls = get_provider(name)
    configured = bool(
        os.getenv(cls.environment_variables.get("api_key", ""), "").strip()
    )
    route = "proxy" if cls.use_proxy else "direct"
    direct = await probe(cls, transport, False)
    proxied = await probe(cls, transport, True) if proxy_ok else "-"
    normal = "-"
    if with_keys and configured:
        normal = await probe(cls, transport, cls.use_proxy, keys=True)
    return name, route, direct, proxied, normal


async def check_local(offline):
    local = service_url()
    if not local:
        return "DISABLED (placeholder or invalid)" if os.getenv(URL_ENV) else "DISABLED"
    if offline:
        return "configured"
    async with httpx.AsyncClient(trust_env=False, timeout=4) as client:
        try:
            response = await client.get(local + "/health/ready")
            return (
                "OK" if response.status_code == 200 else f"HTTP_{response.status_code}"
            )
        except (httpx.HTTPError, httpx.InvalidURL):
            return "UNREACHABLE"


async def doctor(*, offline=False, with_keys=False):
    load_builtin_providers()
    for name in ONLINE:
        for variable in get_provider(name).environment_variables.values():
            print(variable, "set" if os.getenv(variable, "").strip() else "unset")
    try:
        proxy = "set" if proxy_address() else "unset"
    except ProviderConfigurationError:
        proxy = "invalid"
    print(PROXY_ENV, proxy)
    print(URL_ENV, await check_local(offline))
    if offline:
        for name in ONLINE:
            print(name, "proxy" if get_provider(name).use_proxy else "direct")
        return
    transport = HttpTransport(timeout=15, max_retries=0)
    try:
        rows = await asyncio.gather(
            *(check_online(n, transport, proxy == "set", with_keys) for n in ONLINE)
        )
    finally:
        await transport.aclose()
    for row in [
        ("Provider", "Route", "Direct (anon)", "Proxy (anon)", "Configured key"),
        *rows,
    ]:
        print("{:<18} {:<8} {:<21} {:<21} {}".format(*row))


def main():
    parser = argparse.ArgumentParser(prog="paper-search")
    cmd = parser.add_subparsers(required=True).add_parser(
        "doctor", help="检查检索配置和网络"
    )
    flags = cmd.add_mutually_exclusive_group()
    flags.add_argument("--offline", action="store_true", help="只检查配置，不联网")
    flags.add_argument(
        "--with-keys", action="store_true", help="在正式线路额外验证已配置密钥"
    )
    args = parser.parse_args()
    asyncio.run(doctor(offline=args.offline, with_keys=args.with_keys))
