"""网络层：系统代理检测、代理模式与 opener 构建"""

from hanafubuki.network.proxy import (
    PROXY_ENV_KEYS,
    ProxyArgumentError,
    ProxyMode,
    ProxySettings,
    ProxyTestResult,
    apply_proxy_env,
    build_proxy_opener,
    clear_proxy_env,
    normalize_proxy_url,
    parse_proxy_argument,
    resolve_proxy_settings,
    system_proxy_address,
    test_proxy_connectivity,
)

__all__ = [
    "PROXY_ENV_KEYS",
    "ProxyArgumentError",
    "ProxyMode",
    "ProxySettings",
    "ProxyTestResult",
    "apply_proxy_env",
    "build_proxy_opener",
    "clear_proxy_env",
    "normalize_proxy_url",
    "parse_proxy_argument",
    "resolve_proxy_settings",
    "system_proxy_address",
    "test_proxy_connectivity",
]
