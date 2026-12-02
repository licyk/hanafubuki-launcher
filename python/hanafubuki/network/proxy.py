"""系统代理检测与应用

移植自 sd-webui-all-in-one 的 `proxy.py` / `env_manager.py`:
- Windows: 注册表 `Internet Settings` (支持 `http=` / `socks=` / 裸 `ip:port` 三种 ProxyServer 格式)
- Linux: GNOME `gsettings` → KDE `~/.config/kioslaverc`
- macOS: `scutil --proxy`
- 连通性: 对代理服务器做 TCP 连接测试, 不发送 HTTP 请求
- 应用: 设置 `HTTP_PROXY` / `HTTPS_PROXY` / `NO_PROXY` 环境变量, 并用 `ProxyHandler` 构建 opener

与原实现的差异: 不在包导入时产生副作用, 由调用方显式调用 `resolve_proxy_settings()`;
禁用模式使用 `ProxyHandler({})` 显式清空, 避免 urllib 回退读取 Windows 注册表代理。
"""

from __future__ import annotations

import configparser
import os
import re
import socket
import subprocess
import sys
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

ProxyMode = Literal["auto", "manual", "off"]

PROXY_ENV_KEYS = ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy")
"""禁用代理时需要清除的环境变量 (urllib 对大小写不敏感)"""

NO_PROXY_DEFAULT = "localhost,127.0.0.1,::1"
DEFAULT_TEST_TIMEOUT = 5.0


class ProxyArgumentError(ValueError):
    """代理参数格式无效"""


@dataclass(frozen=True)
class ProxySettings:
    """解析后的代理配置"""

    mode: ProxyMode
    address: str = ""
    """生效的代理地址; mode=off 或 auto 未检测到时为空"""
    detected: str = ""
    """auto 模式下从系统检测到的原始地址 (即使未启用也保留, 便于诊断)"""
    reachable: bool | None = None
    """auto 模式下的连通性测试结果"""
    notes: str = ""
    """给用户看的说明, 例如 "系统代理连通性测试失败, 已直连" """

    @property
    def enabled(self) -> bool:
        return bool(self.address)


@dataclass(frozen=True)
class ProxyTestResult:
    """连通性测试结果"""

    ok: bool
    detail: str = ""


# --------------------------------------------------------------------------- 地址规范化


def normalize_proxy_url(address: str) -> str:
    """把用户输入或系统读取的代理地址规范化为 `scheme://host[:port]`

    支持的输入:
    - `127.0.0.1:7890` → `http://127.0.0.1:7890`
    - `http://127.0.0.1:7890` → 原样
    - `socks5://127.0.0.1:1080` / `socks://...` → 原样
    - `user:pass@host:port` → `http://user:pass@host:port`
    Raises:
        ProxyArgumentError: 地址为空、缺少主机或端口、协议不支持
    """
    value = address.strip()
    if not value:
        raise ProxyArgumentError("代理地址为空")
    if "://" not in value:
        value = f"http://{value}"
    parsed = urlparse(value)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https", "socks", "socks4", "socks5", "socks5h", "socks4a"):
        raise ProxyArgumentError(f"不支持的代理协议: {scheme!r} (支持 http/https/socks)")
    if not parsed.hostname:
        raise ProxyArgumentError(f"代理地址缺少主机: {address!r}")
    try:
        port = parsed.port
    except ValueError as exc:
        # urlparse 对非数字端口抛 ValueError, 统一转为本模块的参数错误
        raise ProxyArgumentError(f"代理地址端口无效: {address!r} ({exc})") from exc
    if port is None:
        raise ProxyArgumentError(f"代理地址缺少端口: {address!r} (应形如 127.0.0.1:7890)")
    return value


def _strip_scheme(value: str) -> str:
    return re.sub(r"^(https?|socks[45]h?)://", "", value.strip())


# --------------------------------------------------------------------------- Windows


def parse_windows_proxy_server(proxy_server: str) -> str | None:
    """解析 Windows 注册表 `ProxyServer` 的值

    格式可能是 `http=host:port;https=host:port`, `socks=host:port` 或裸 `host:port`。
    """
    if not proxy_server.strip():
        return None
    http_match = re.search(r"(?:^|;)\s*(?:http|https)=([^;]+)", proxy_server)
    if http_match:
        return f"http://{_strip_scheme(http_match.group(1))}"
    socks_match = re.search(r"(?:^|;)\s*socks=([^;]+)", proxy_server)
    if socks_match:
        return f"socks://{_strip_scheme(socks_match.group(1))}"
    clean = _strip_scheme(proxy_server.split(";")[0])
    return f"http://{clean}" if clean else None


def get_windows_proxy_address() -> str | None:
    """读取 Windows 系统代理 (注册表)"""
    if not sys.platform.startswith("win"):
        return None
    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Internet Settings", 0, winreg.KEY_READ) as reg:
            proxy_enable: int = winreg.QueryValueEx(reg, "ProxyEnable")[0]
            proxy_server: str = winreg.QueryValueEx(reg, "ProxyServer")[0]
    except OSError:
        return None
    if proxy_enable != 1:
        return None
    return parse_windows_proxy_server(proxy_server)


# --------------------------------------------------------------------------- Linux


def _run_query(command: list[str], timeout: float = 5.0) -> str | None:
    """执行只读查询命令并返回 stdout; 命令不存在或失败时返回 None"""
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout


def _unquote(value: str) -> str:
    return value.strip().strip("'\"")


def parse_kioslaverc(content: str) -> str | None:
    """解析 KDE `kioslaverc` 内容; 未配置手动代理时返回 None"""
    config = configparser.ConfigParser(interpolation=None)
    try:
        config.read_string("[GLOBAL]\n" + content)
    except configparser.Error:
        return None
    if not config.has_section("Proxy Settings"):
        return None
    section = config["Proxy Settings"]
    if section.get("ProxyType") != "1":
        return None
    raw = section.get("httpProxy") or section.get("httpsProxy") or section.get("socksProxy")
    if not raw:
        return None
    scheme = "http" if (section.get("httpProxy") or section.get("httpsProxy")) else "socks"
    clean = _strip_scheme(raw).replace(" ", ":")
    return f"{scheme}://{clean}" if clean else None


def get_linux_proxy_address() -> str | None:
    """读取 Linux 系统代理 (GNOME gsettings → KDE kioslaverc)"""
    try:
        mode = _run_query(["gsettings", "get", "org.gnome.system.proxy", "mode"])
        if mode is not None and _unquote(mode) == "manual":
            http_host = _unquote(_run_query(["gsettings", "get", "org.gnome.system.proxy.http", "host"]) or "")
            http_port = _unquote(_run_query(["gsettings", "get", "org.gnome.system.proxy.http", "port"]) or "")
            if http_host and http_port and http_port != "0":
                return f"http://{http_host}:{http_port}"
            socks_host = _unquote(_run_query(["gsettings", "get", "org.gnome.system.proxy.socks", "host"]) or "")
            socks_port = _unquote(_run_query(["gsettings", "get", "org.gnome.system.proxy.socks", "port"]) or "")
            if socks_host and socks_port and socks_port != "0":
                return f"socks://{socks_host}:{socks_port}"
    except OSError:
        pass

    kde_config = Path("~/.config/kioslaverc").expanduser()
    if not kde_config.is_file():
        return None
    try:
        return parse_kioslaverc(kde_config.read_text(encoding="utf-8"))
    except OSError:
        return None


# --------------------------------------------------------------------------- macOS


def parse_scutil_proxy(output: str) -> str | None:
    """解析 `scutil --proxy` 输出"""
    http_enabled = re.search(r"HTTPEnable\s+:\s+1", output)
    if http_enabled:
        host = re.search(r"HTTPProxy\s+:\s+(\S+)", output)
        port = re.search(r"HTTPPort\s+:\s+(\d+)", output)
        if host and port:
            return f"http://{host.group(1)}:{port.group(1)}"
    https_enabled = re.search(r"HTTPSEnable\s+:\s+1", output)
    if https_enabled:
        host = re.search(r"HTTPSProxy\s+:\s+(\S+)", output)
        port = re.search(r"HTTPSPort\s+:\s+(\d+)", output)
        if host and port:
            return f"http://{host.group(1)}:{port.group(1)}"
    socks_enabled = re.search(r"SOCKSEnable\s+:\s+1", output)
    if socks_enabled:
        host = re.search(r"SOCKSProxy\s+:\s+(\S+)", output)
        port = re.search(r"SOCKSPort\s+:\s+(\d+)", output)
        if host and port:
            return f"socks://{host.group(1)}:{port.group(1)}"
    return None


def get_macos_proxy_address() -> str | None:
    """读取 macOS 系统代理 (`scutil --proxy`)"""
    output = _run_query(["scutil", "--proxy"])
    if output is None:
        return None
    return parse_scutil_proxy(output)


# --------------------------------------------------------------------------- 统一入口


def system_proxy_address() -> str | None:
    """获取当前操作系统的系统代理地址; 未配置或无法读取时返回 None"""
    if sys.platform.startswith("win"):
        return get_windows_proxy_address()
    if sys.platform.startswith("linux"):
        return get_linux_proxy_address()
    if sys.platform == "darwin":
        return get_macos_proxy_address()
    return None


def test_proxy_connectivity(address: str, timeout: float = DEFAULT_TEST_TIMEOUT) -> ProxyTestResult:
    """对代理服务器做 TCP 连接测试 (不发送 HTTP 请求)"""
    try:
        normalized = normalize_proxy_url(address)
    except ProxyArgumentError as exc:
        return ProxyTestResult(False, str(exc))
    parsed = urlparse(normalized)
    host, port = parsed.hostname, parsed.port
    if not host or not port:
        return ProxyTestResult(False, "代理地址缺少主机或端口")
    try:
        with socket.create_connection((host, port), timeout=timeout):
            pass
    except TimeoutError as exc:
        return ProxyTestResult(False, f"连接超时 ({timeout:.0f}s): {exc}")
    except OSError as exc:
        return ProxyTestResult(False, f"连接失败: {exc}")
    return ProxyTestResult(True, f"{host}:{port} 可达")


# --------------------------------------------------------------------------- 模式解析与应用


def parse_proxy_argument(value: str | None, *, no_proxy: bool = False) -> ProxyMode | str:
    """解析 `--proxy` 参数

    Returns:
        "auto" / "off" 或规范化后的代理地址 (manual)
    Raises:
        ProxyArgumentError: 地址格式无效
    """
    if no_proxy:
        return "off"
    if value is None or value.strip().lower() in ("", "auto", "system"):
        return "auto"
    if value.strip().lower() in ("off", "none", "direct", "disable", "false"):
        return "off"
    return normalize_proxy_url(value)


def resolve_proxy_settings(
    mode: ProxyMode | str = "auto",
    *,
    test_timeout: float = DEFAULT_TEST_TIMEOUT,
    detector: Callable[[], str | None] | None = None,
    tester: Callable[..., ProxyTestResult] | None = None,
) -> ProxySettings:
    """根据模式解析出最终生效的代理配置

    Args:
        mode: "auto" (检测系统代理并测试连通性) / "off" (直连) / 代理地址 (手动)
        test_timeout: auto 模式下连通性测试超时秒数
        detector: 自定义系统代理检测函数 (测试用)
        tester: 自定义连通性测试函数 (测试用)
    Returns:
        ProxySettings
    Raises:
        ProxyArgumentError: 手动模式地址格式无效
    """
    detect = detector or system_proxy_address
    test = tester or test_proxy_connectivity

    if mode == "off":
        return ProxySettings(mode="off", address="", notes="已禁用代理, 使用直连")
    if mode == "auto":
        detected = detect() or ""
        if not detected:
            return ProxySettings(mode="auto", address="", detected="", reachable=None, notes="未检测到系统代理, 使用直连")
        result = test(detected, test_timeout) if _accepts_timeout(test) else test(detected)
        if not result.ok:
            return ProxySettings(mode="auto", address="", detected=detected, reachable=False, notes=f"系统代理 {detected} 不可达 ({result.detail}), 使用直连")
        return ProxySettings(mode="auto", address=detected, detected=detected, reachable=True, notes=f"使用系统代理 {detected}")

    # manual: mode 本身是地址
    address = normalize_proxy_url(mode)
    result = test(address, test_timeout) if _accepts_timeout(test) else test(address)
    notes = f"使用指定代理 {address}" + ("" if result.ok else f" (警告: 连通性测试失败, {result.detail})")
    return ProxySettings(mode="manual", address=address, detected=address, reachable=result.ok, notes=notes)


def _accepts_timeout(func: Callable[..., object]) -> bool:
    """判断函数是否接受 timeout 关键字参数"""
    try:
        import inspect

        sig = inspect.signature(func)
    except (TypeError, ValueError):
        return True
    params = sig.parameters
    return "timeout" in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())


def apply_proxy_env(address: str) -> None:
    """把代理地址写入环境变量 (HTTP_PROXY / HTTPS_PROXY / NO_PROXY)"""
    os.environ["NO_PROXY"] = NO_PROXY_DEFAULT
    if address:
        os.environ["HTTP_PROXY"] = address
        os.environ["HTTPS_PROXY"] = address
        os.environ["http_proxy"] = address
        os.environ["https_proxy"] = address


def clear_proxy_env() -> None:
    """清除全部代理相关环境变量"""
    for key in PROXY_ENV_KEYS:
        os.environ.pop(key, None)
    os.environ["NO_PROXY"] = "*"


def build_proxy_opener(settings: ProxySettings) -> urllib.request.OpenerDirector:
    """按代理配置构建 urllib opener

    - off: `ProxyHandler({})` 显式清空。仅删除环境变量不够, 因为 urllib 在 Windows 上
      还会回退读取注册表中的系统代理。
    - auto/manual 且有地址: 显式指定代理
    - auto 未检测到: 尊重环境中已有的 HTTP(S)_PROXY (Unix 惯例), 否则直连
    """
    if settings.mode == "off":
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    if settings.address:
        return urllib.request.build_opener(urllib.request.ProxyHandler({"http": settings.address, "https": settings.address}))
    env_proxies = urllib.request.getproxies_environment()
    if env_proxies:
        return urllib.request.build_opener(urllib.request.ProxyHandler(env_proxies))
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))
