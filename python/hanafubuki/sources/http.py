"""基于 urllib 的 HTTP 访问

只用标准库。自动处理: 超时、重试、User-Agent、代理、JSON 解码、重定向。

代理通过进程级配置 `configure_network()` 安装一次, 后续所有请求共用;
这样 sources / downloader / cli 各层不需要层层传递代理参数。
"""

from __future__ import annotations

import json
import ssl
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.request import BaseHandler

from hanafubuki.network.proxy import (
    ProxySettings,
    apply_proxy_env,
    clear_proxy_env,
)
from hanafubuki.sources.exceptions import HttpError

DEFAULT_USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 hanafubuki-downloader"

DEFAULT_TIMEOUT = 30.0
DEFAULT_RETRIES = 3
RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})

_STATE_LOCK = threading.Lock()
_CURRENT_OPENER: urllib.request.OpenerDirector | None = None
_CURRENT_PROXY: ProxySettings = ProxySettings(mode="off", address="", notes="尚未配置网络, 默认直连")


@dataclass(frozen=True)
class HttpResponse:
    """`http_request()` 返回的响应摘要"""

    status: int
    url: str
    headers: dict[str, str]
    body: bytes

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def header(self, name: str, default: str = "") -> str:
        """大小写不敏感地读取响应头"""
        return self.headers.get(name.lower(), default)

    def json(self) -> object:
        """把响应体解析为 JSON 对象, 失败时抛出 HttpError"""
        try:
            return json.loads(self.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HttpError(f"响应不是有效的 JSON: {exc}", url=self.url, status=self.status) from exc


def proxy_handler_for(settings: ProxySettings) -> urllib.request.ProxyHandler:
    """把 ProxySettings 映射为 urllib ProxyHandler

    - off: 显式空 ProxyHandler。仅删除环境变量不够, Windows 上 urllib 还会回退读注册表
    - 有地址: 显式指定代理
    - auto 未检测到: 尊重环境变量中已有的 HTTP(S)_PROXY (Unix 惯例), 否则直连
    """
    if settings.mode == "off":
        return urllib.request.ProxyHandler({})
    if settings.address:
        return urllib.request.ProxyHandler({"http": settings.address, "https": settings.address})
    if settings.mode == "auto":
        env_proxies = urllib.request.getproxies_environment()
        if env_proxies:
            return urllib.request.ProxyHandler(env_proxies)
    return urllib.request.ProxyHandler({})


def build_opener(
    proxy: ProxySettings | None = None,
    *,
    ca_file: str | Path | None = None,
) -> urllib.request.OpenerDirector:
    """按代理配置创建 urllib opener

    Args:
        proxy: 代理设置; None 表示直连
        ca_file: 额外的 CA 证书文件 (PEM), 用于企业代理 / 自签证书环境
    """
    handlers: list[BaseHandler] = [proxy_handler_for(proxy or ProxySettings(mode="off", address=""))]
    if ca_file:
        context = ssl.create_default_context(cafile=str(ca_file))
        handlers.append(urllib.request.HTTPSHandler(context=context))
    return urllib.request.build_opener(*handlers)


def configure_network(
    proxy: ProxySettings | None,
    *,
    apply_env: bool = True,
    ca_file: str | Path | None = None,
) -> urllib.request.OpenerDirector:
    """安装进程级网络配置 (代理 + opener)

    Args:
        proxy: 代理设置; None 表示禁用代理 (直连)
        apply_env: 是否同步写入 HTTP_PROXY / HTTPS_PROXY / NO_PROXY 环境变量,
            以便子进程 (例如安装程序) 继承相同的网络配置
        ca_file: 额外的 CA 证书文件
    Returns:
        已安装的 opener
    """
    global _CURRENT_OPENER, _CURRENT_PROXY
    settings = proxy or ProxySettings(mode="off", address="", notes="已禁用代理, 使用直连")
    with _STATE_LOCK:
        _CURRENT_PROXY = settings
        _CURRENT_OPENER = build_opener(settings, ca_file=ca_file)
        if apply_env:
            if settings.address:
                apply_proxy_env(settings.address)
            elif settings.mode == "off":
                clear_proxy_env()
        return _CURRENT_OPENER


def current_proxy() -> ProxySettings:
    """返回当前生效的代理配置"""
    return _CURRENT_PROXY


def current_opener() -> urllib.request.OpenerDirector | None:
    """返回当前已安装的 opener; 未配置时返回 None"""
    return _CURRENT_OPENER


def reset_network() -> None:
    """重置为未配置状态 (测试用)"""
    global _CURRENT_OPENER, _CURRENT_PROXY
    with _STATE_LOCK:
        _CURRENT_OPENER = None
        _CURRENT_PROXY = ProxySettings(mode="off", address="", notes="尚未配置网络, 默认直连")


def http_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    data: bytes | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    retries: int = DEFAULT_RETRIES,
    opener: urllib.request.OpenerDirector | None = None,
) -> HttpResponse:
    """发送 HTTP 请求并读取完整响应体

    对网络错误和可重试状态码做指数退避重试。

    Args:
        url: 请求地址
        method: HTTP 方法
        headers: 附加请求头
        data: 请求体
        timeout: 单次请求超时秒数
        retries: 最大重试次数 (不含首次)
        opener: 自定义 opener; 未传时使用 `configure_network()` 安装的全局 opener,
            若从未配置则按直连构建 (避免被环境变量静默影响)
    Returns:
        HttpResponse: 响应摘要 (状态码、最终 URL、响应头、响应体)
    Raises:
        HttpError: 重试耗尽后仍失败, 或返回不可重试的错误状态码
    """
    request_headers = {"User-Agent": DEFAULT_USER_AGENT, "Accept": "*/*"}
    if headers:
        request_headers.update(headers)
    director = opener or current_opener() or build_opener(ProxySettings(mode="off", address=""))
    last_error: Exception | None = None

    for attempt in range(retries + 1):
        request = urllib.request.Request(url, data=data, headers=request_headers, method=method)
        try:
            with director.open(request, timeout=timeout) as response:
                body = response.read()
                response_headers = {key.lower(): value for key, value in response.getheaders()}
                return HttpResponse(
                    status=response.status,
                    url=response.geturl(),
                    headers=response_headers,
                    body=body,
                )
        except urllib.error.HTTPError as exc:
            if exc.code not in RETRYABLE_STATUS or attempt >= retries:
                raise HttpError(
                    f"HTTP {exc.code}: {exc.reason} ({url})",
                    url=url,
                    status=exc.code,
                ) from exc
            last_error = exc
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            last_error = exc
            if attempt >= retries:
                raise HttpError(f"网络错误: {exc} ({url})", url=url) from exc
        time.sleep(min(2.0**attempt, 8.0))

    raise HttpError(f"请求失败: {last_error} ({url})", url=url)


def fetch_json(
    url: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    retries: int = DEFAULT_RETRIES,
    headers: dict[str, str] | None = None,
    opener: urllib.request.OpenerDirector | None = None,
) -> tuple[object, str]:
    """获取 URL 并解析为 JSON

    Returns:
        (解析后的 JSON 对象, 实际响应的最终 URL)
    Raises:
        HttpError: 请求失败或 JSON 无效
    """
    response = http_request(
        url,
        timeout=timeout,
        retries=retries,
        headers={"Cache-Control": "no-cache", "Pragma": "no-cache", **(headers or {})},
        opener=opener,
    )
    if not response.ok:
        raise HttpError(f"HTTP {response.status} 获取清单失败 ({url})", url=url, status=response.status)
    return response.json(), response.url


def fetch_text(
    url: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    retries: int = DEFAULT_RETRIES,
    headers: dict[str, str] | None = None,
) -> str:
    """获取 URL 并以 UTF-8 解码为文本"""
    response = http_request(url, timeout=timeout, retries=retries, headers=headers)
    if not response.ok:
        raise HttpError(f"HTTP {response.status} 获取内容失败 ({url})", url=url, status=response.status)
    return response.body.decode("utf-8", errors="replace")
