"""SDK 可识别的错误；搜索失败不会伪装成空结果。"""


class LiteratureSearchError(Exception):
    """文献搜索包的基础错误。"""


class ProviderRequestError(LiteratureSearchError):
    """HTTP 或网络请求失败。"""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class ProviderResponseError(LiteratureSearchError):
    """响应损坏或上游 API 报告错误。"""


class ProviderBlockedError(ProviderResponseError):
    """响应疑似反爬/人机验证页面，无法按正常协议解析。"""


class ProviderConfigurationError(LiteratureSearchError):
    """Provider 缺少必需凭据；只报告变量名，不包含密钥值。"""

    def __init__(
        self,
        provider: str,
        missing: tuple[str, ...],
        environment_variables: dict[str, str] | None = None,
    ) -> None:
        variables = environment_variables or {}
        details = ", ".join(
            f"{name}（环境变量 {variables.get(name, '<未声明>')}）" for name in missing
        )
        super().__init__(f"{provider} 缺少必需凭据：{details}")
        self.provider = provider
        self.missing = missing
