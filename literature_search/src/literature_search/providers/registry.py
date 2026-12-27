"""Provider 元类及注册表。"""

import inspect
import re
from abc import ABCMeta
from importlib import import_module
from types import MappingProxyType
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:  # 静态检测为True
    from literature_search.providers.base import BaseProvider


class ProviderMeta(ABCMeta):
    """具体 Provider 创建时注册；抽象类不注册，重复 ID 明确报错。
    只登记已导入模块里的类，不扫描文件、不执行第三方插件自动发现。
    """

    _registry: ClassVar[dict[str, type["BaseProvider"]]] = {}  # 类变量

    # mcls :当前元类
    # name :新的类名
    # bases:基类元组
    # namespace 类体命名空间
    def __new__(mcls, name, bases, namespace, **kwargs):
        cls = super().__new__(mcls, name, bases, namespace, **kwargs)
        if inspect.isabstract(cls):  # 跳过抽象基类
            return cls
        provider_id = namespace.get("provider_id")
        if not isinstance(provider_id, str) or not re.fullmatch(
            r"[a-z][a-z0-9_]*", provider_id
        ):
            raise ValueError(f"具体 Provider {name} 必须显式声明合法的 provider_id")
        if provider_id in mcls._registry:
            raise ValueError(f"Provider ID 已注册：{provider_id}")
        priority = getattr(cls, "dedup_priority", 0)
        if type(priority) is not int:
            raise ValueError(f"Provider {name} 的 dedup_priority 必须是整数")
        mcls._registry[provider_id] = cls
        cls.provider_priorities[provider_id] = priority
        return cls


def load_builtin_providers() -> None:
    """显式加载已实现的内置适配器；模块导入缓存保证不会重复创建类。

    新增内置提供商时在此增加子包名；外部扩展只需继承 BaseProvider 并导入。
    不预建空 Provider 模块：空白占位不会被注册，也不应显示为可用来源。
    """
    for module in ("arxiv", "dblp", "dblp_local", "openalex", "semantic_scholar"):
        import_module(f"literature_search.providers.{module}")


def registered_providers() -> MappingProxyType:
    """返回只读快照，不触发模块发现，也不允许调用方篡改注册表。"""
    return MappingProxyType(dict(ProviderMeta._registry))


def get_provider(provider_id: str) -> type["BaseProvider"]:
    """解析已注册的类；未知名称是调用方配置错误，不静默跳过。"""
    try:
        return ProviderMeta._registry[provider_id]
    except KeyError:
        raise ValueError(
            f"未知 Provider：{provider_id}；可用来源：{', '.join(sorted(ProviderMeta._registry))}"
        ) from None
