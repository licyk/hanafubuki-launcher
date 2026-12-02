"""network 层测试：代理地址解析、模式解析、opener 配置、数据源别名 (不触网)"""

from __future__ import annotations

import contextlib
import io
import os
import unittest
import urllib.request
from unittest import mock

from hanafubuki.cli import main
from hanafubuki.cli.helpers import proxy_choice, source_choice
from hanafubuki.network import (
    ProxyArgumentError,
    ProxySettings,
    ProxyTestResult,
    build_proxy_opener,
    normalize_proxy_url,
    parse_proxy_argument,
    resolve_proxy_settings,
)

# `test_proxy_connectivity` is reached through the module rather than imported by name: pytest
# collects every `test_*` name in a test module as a test, and would try to call the library
# function with a fixture named `address`.
from hanafubuki.network import proxy as network_proxy
from hanafubuki.network.proxy import (
    get_windows_proxy_address,
    parse_kioslaverc,
    parse_scutil_proxy,
    parse_windows_proxy_server,
    system_proxy_address,
)
from hanafubuki.sources import (
    DEFAULT_SOURCE,
    configure_network,
    current_proxy,
    proxy_handler_for,
    reset_network,
)
from hanafubuki.sources.definitions import canonical_source_name, find_source
from hanafubuki.sources.resolver import _select_sources


def _ok(_address: str, _timeout: float = 5.0) -> ProxyTestResult:
    return ProxyTestResult(True, "ok")


def _refused(_address: str, _timeout: float = 5.0) -> ProxyTestResult:
    return ProxyTestResult(False, "refused")


def _proxies(handler: urllib.request.ProxyHandler) -> dict[str, str]:
    """读取 ProxyHandler 的 proxies 实例属性

    CPython 的 ProxyHandler.__init__ 会设置 self.proxies, 但 typeshed 未声明该属性。
    """
    # typeshed 未声明该属性; ruff B009 不允许 getattr(x, "literal"), 故直接访问并忽略 ty
    proxies: dict[str, str] = handler.proxies  # ty: ignore[missing-attribute]
    return proxies


class NormalizeTests(unittest.TestCase):
    def test_adds_http_scheme(self) -> None:
        self.assertEqual(normalize_proxy_url("127.0.0.1:7890"), "http://127.0.0.1:7890")
        self.assertEqual(normalize_proxy_url(" 127.0.0.1:7890 "), "http://127.0.0.1:7890")

    def test_preserves_scheme_and_credentials(self) -> None:
        self.assertEqual(normalize_proxy_url("http://10.0.0.1:3128"), "http://10.0.0.1:3128")
        self.assertEqual(normalize_proxy_url("socks5://127.0.0.1:1080"), "socks5://127.0.0.1:1080")
        self.assertEqual(normalize_proxy_url("user:pw@10.0.0.1:3128"), "http://user:pw@10.0.0.1:3128")

    def test_rejects_bad_input(self) -> None:
        for bad in ("", "   ", "127.0.0.1", "ftp://x:1", "http://", "http://host:abc"):
            with self.subTest(bad=bad), self.assertRaises(ProxyArgumentError):
                normalize_proxy_url(bad)


class PlatformParserTests(unittest.TestCase):
    def test_windows_proxy_server_formats(self) -> None:
        self.assertEqual(parse_windows_proxy_server("127.0.0.1:7890"), "http://127.0.0.1:7890")
        self.assertEqual(parse_windows_proxy_server("http=127.0.0.1:7890;https=127.0.0.1:7890"), "http://127.0.0.1:7890")
        self.assertEqual(parse_windows_proxy_server("socks=127.0.0.1:1080"), "socks://127.0.0.1:1080")
        self.assertEqual(parse_windows_proxy_server("https=10.0.0.1:3128"), "http://10.0.0.1:3128")
        self.assertEqual(parse_windows_proxy_server("http=http://proxy:8080"), "http://proxy:8080")
        self.assertIsNone(parse_windows_proxy_server(""))

    def test_kioslaverc(self) -> None:
        manual = "[Proxy Settings]\nProxyType=1\nhttpProxy=http://127.0.0.1 10808\n"
        self.assertEqual(parse_kioslaverc(manual), "http://127.0.0.1:10808")
        auto = "[Proxy Settings]\nProxyType=0\nhttpProxy=http://127.0.0.1 10808\n"
        self.assertIsNone(parse_kioslaverc(auto))
        self.assertIsNone(parse_kioslaverc("[Other]\nfoo=1\n"))

    def test_scutil(self) -> None:
        self.assertEqual(parse_scutil_proxy("HTTPEnable : 1\nHTTPProxy : 127.0.0.1\nHTTPPort : 7890\n"), "http://127.0.0.1:7890")
        self.assertEqual(parse_scutil_proxy("SOCKSEnable : 1\nSOCKSProxy : 127.0.0.1\nSOCKSPort : 1080\n"), "socks://127.0.0.1:1080")
        self.assertIsNone(parse_scutil_proxy("HTTPEnable : 0\n"))
        self.assertIsNone(parse_scutil_proxy(""))

    def test_system_proxy_dispatches_by_platform(self) -> None:
        with (
            mock.patch("hanafubuki.network.proxy.sys.platform", "win32"),
            mock.patch("hanafubuki.network.proxy.get_windows_proxy_address", return_value="http://w:1") as win,
        ):
            self.assertEqual(system_proxy_address(), "http://w:1")
            win.assert_called_once()
        with (
            mock.patch("hanafubuki.network.proxy.sys.platform", "linux"),
            mock.patch("hanafubuki.network.proxy.get_linux_proxy_address", return_value="http://l:2") as linux,
        ):
            self.assertEqual(system_proxy_address(), "http://l:2")
            linux.assert_called_once()
        with (
            mock.patch("hanafubuki.network.proxy.sys.platform", "darwin"),
            mock.patch("hanafubuki.network.proxy.get_macos_proxy_address", return_value="http://m:3") as mac,
        ):
            self.assertEqual(system_proxy_address(), "http://m:3")
            mac.assert_called_once()

    def test_windows_disabled_returns_none(self) -> None:
        fake_winreg = mock.MagicMock()
        fake_winreg.HKEY_CURRENT_USER = object()
        fake_winreg.KEY_READ = 0
        handle = mock.MagicMock()
        handle.__enter__.return_value = handle
        fake_winreg.OpenKey.return_value = handle
        fake_winreg.QueryValueEx.side_effect = [(0,), ("127.0.0.1:7890",)]
        with mock.patch.dict("sys.modules", {"winreg": fake_winreg}), mock.patch("hanafubuki.network.proxy.sys.platform", "win32"):
            self.assertIsNone(get_windows_proxy_address())


class ModeTests(unittest.TestCase):
    def test_parse_argument(self) -> None:
        self.assertEqual(parse_proxy_argument(None), "auto")
        self.assertEqual(parse_proxy_argument("auto"), "auto")
        self.assertEqual(parse_proxy_argument("system"), "auto")
        self.assertEqual(parse_proxy_argument("off"), "off")
        self.assertEqual(parse_proxy_argument("none"), "off")
        self.assertEqual(parse_proxy_argument("127.0.0.1:7890"), "http://127.0.0.1:7890")
        self.assertEqual(parse_proxy_argument("x", no_proxy=True), "off")

    def test_resolve_off(self) -> None:
        settings = resolve_proxy_settings("off")
        self.assertEqual(settings.mode, "off")
        self.assertFalse(settings.enabled)

    def test_resolve_auto_none_detected(self) -> None:
        settings = resolve_proxy_settings("auto", detector=lambda: None)
        self.assertEqual(settings.mode, "auto")
        self.assertEqual(settings.address, "")
        self.assertIsNone(settings.reachable)

    def test_resolve_auto_reachable(self) -> None:
        settings = resolve_proxy_settings("auto", detector=lambda: "http://127.0.0.1:7890", tester=_ok)
        self.assertEqual(settings.address, "http://127.0.0.1:7890")
        self.assertTrue(settings.reachable)
        self.assertTrue(settings.enabled)

    def test_resolve_auto_unreachable_falls_back_to_direct(self) -> None:
        settings = resolve_proxy_settings("auto", detector=lambda: "http://127.0.0.1:7890", tester=_refused)
        self.assertEqual(settings.address, "", "不可达的系统代理不应被应用")
        self.assertEqual(settings.detected, "http://127.0.0.1:7890")
        self.assertFalse(settings.reachable)
        self.assertIn("直连", settings.notes)

    def test_resolve_manual_keeps_address_even_if_unreachable(self) -> None:
        settings = resolve_proxy_settings("127.0.0.1:7890", tester=_refused)
        self.assertEqual(settings.mode, "manual")
        self.assertEqual(settings.address, "http://127.0.0.1:7890", "手动指定的代理即使不可达也应严格使用")
        self.assertFalse(settings.reachable)
        self.assertIn("警告", settings.notes)

    def test_resolve_manual_invalid_address(self) -> None:
        with self.assertRaises(ProxyArgumentError):
            resolve_proxy_settings("ftp://x:1", tester=_ok)

    def test_connectivity_test_refused_port(self) -> None:
        # 127.0.0.1:1 几乎不可能有监听, 用它验证失败路径 (不触网)
        result = network_proxy.test_proxy_connectivity("127.0.0.1:1", timeout=1.0)
        self.assertFalse(result.ok)
        self.assertTrue(result.detail)

    def test_connectivity_test_bad_address(self) -> None:
        self.assertFalse(network_proxy.test_proxy_connectivity("not-a-proxy").ok)


class OpenerTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_network()
        self.addCleanup(reset_network)

    def test_handler_off_is_explicitly_empty(self) -> None:
        # 关键: Windows 上 urllib 会回退读注册表代理, 所以必须是 ProxyHandler({}) 而非 ProxyHandler()
        self.assertEqual(_proxies(proxy_handler_for(ProxySettings(mode="off", address=""))), {})

    def test_handler_manual_sets_both_schemes(self) -> None:
        handler = proxy_handler_for(ProxySettings(mode="manual", address="http://127.0.0.1:7890"))
        self.assertEqual(_proxies(handler), {"http": "http://127.0.0.1:7890", "https": "http://127.0.0.1:7890"})

    def test_handler_auto_without_address_respects_env(self) -> None:
        with mock.patch.dict(os.environ, {"HTTPS_PROXY": "http://env-proxy:1"}, clear=False):
            handler = proxy_handler_for(ProxySettings(mode="auto", address=""))
            self.assertEqual(_proxies(handler).get("https"), "http://env-proxy:1")

    def test_handler_auto_without_address_and_no_env_is_direct(self) -> None:
        env = {k: v for k, v in os.environ.items() if k.upper() not in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")}
        with mock.patch.dict(os.environ, env, clear=True):
            handler = proxy_handler_for(ProxySettings(mode="auto", address=""))
            # NO_PROXY 不是代理地址, 只断言没有 http/https 代理
            self.assertNotIn("http", _proxies(handler))
            self.assertNotIn("https", _proxies(handler))

    def test_build_opener_variants_do_not_raise(self) -> None:
        for settings in (
            ProxySettings(mode="off", address=""),
            ProxySettings(mode="manual", address="http://127.0.0.1:7890"),
            ProxySettings(mode="auto", address=""),
        ):
            with self.subTest(mode=settings.mode, address=settings.address):
                self.assertIsNotNone(build_proxy_opener(settings))

    def test_configure_network_sets_env_and_current(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            configure_network(ProxySettings(mode="manual", address="http://127.0.0.1:7890"))
            self.assertEqual(os.environ.get("HTTPS_PROXY"), "http://127.0.0.1:7890")
            self.assertEqual(os.environ.get("NO_PROXY"), "localhost,127.0.0.1,::1")
        self.assertEqual(current_proxy().address, "http://127.0.0.1:7890")

    def test_configure_network_off_clears_env(self) -> None:
        with mock.patch.dict(os.environ, {"HTTPS_PROXY": "http://stale:1", "HTTP_PROXY": "http://stale:1"}, clear=True):
            configure_network(ProxySettings(mode="off", address=""))
            self.assertIsNone(os.environ.get("HTTPS_PROXY"))
            self.assertIsNone(os.environ.get("HTTP_PROXY"))
            self.assertEqual(os.environ.get("NO_PROXY"), "*")
        self.assertEqual(current_proxy().mode, "off")

    def test_configure_network_none_means_off(self) -> None:
        configure_network(None)
        self.assertEqual(current_proxy().mode, "off")


class SourceSelectionTests(unittest.TestCase):
    def test_default_source_is_auto_fallback(self) -> None:
        """默认必须是容错模式: ModelScope 优先, 失败自动回退 Hugging Face"""
        self.assertEqual(DEFAULT_SOURCE, "auto")
        self.assertEqual([s.name for s in _select_sources(DEFAULT_SOURCE)], ["ModelScope", "Hugging Face"])

    def test_aliases(self) -> None:
        self.assertEqual(canonical_source_name("ms"), "ModelScope")
        self.assertEqual(canonical_source_name("modelscope"), "ModelScope")
        self.assertEqual(canonical_source_name("hf"), "Hugging Face")
        self.assertEqual(canonical_source_name("HUGGINGFACE"), "Hugging Face")
        self.assertIsNone(find_source("gitlab"))

    def test_select_sources_single_when_named(self) -> None:
        self.assertEqual(len(_select_sources("modelscope")), 1)
        self.assertEqual(_select_sources("modelscope")[0].name, "ModelScope")
        self.assertEqual(_select_sources("hf")[0].name, "Hugging Face")

    def test_select_sources_auto_falls_back(self) -> None:
        self.assertEqual(_select_sources("auto"), _select_sources("auto"))
        self.assertEqual([s.name for s in _select_sources("auto")], ["ModelScope", "Hugging Face"])


class CliArgumentTests(unittest.TestCase):
    def test_source_choice(self) -> None:
        self.assertEqual(source_choice("modelscope"), "modelscope")
        self.assertEqual(source_choice("ms"), "modelscope")
        self.assertEqual(source_choice("hf"), "huggingface")
        self.assertEqual(source_choice("Hugging Face"), "huggingface")
        self.assertEqual(source_choice("auto"), "auto")

    def test_proxy_choice(self) -> None:
        self.assertEqual(proxy_choice("auto"), "auto")
        self.assertEqual(proxy_choice("127.0.0.1:7890"), "http://127.0.0.1:7890")
        self.assertEqual(proxy_choice("off"), "off")

    def test_invalid_values_exit_2(self) -> None:
        import argparse

        with self.assertRaises(argparse.ArgumentTypeError):
            source_choice("gitlab")
        with self.assertRaises(argparse.ArgumentTypeError):
            proxy_choice("ftp://x:1")

    def test_parser_defaults(self) -> None:
        from hanafubuki.cli import build_parser

        args = build_parser().parse_args(["list"])
        self.assertEqual(args.source, "auto")
        self.assertEqual(args.proxy, "auto")
        self.assertFalse(args.no_proxy)

    def test_no_proxy_conflicts_with_proxy(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = main(["--proxy", "http://127.0.0.1:1", "--no-proxy", "list"])
        self.assertEqual(code, 2)
        self.assertIn("not allowed with", err.getvalue())

    def test_invalid_proxy_exits_2_before_network(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), mock.patch("hanafubuki.cli.configure_network") as configure:
            code = main(["--proxy", "ftp://x:1", "list"])
        self.assertEqual(code, 2)
        configure.assert_not_called()


if __name__ == "__main__":
    unittest.main()
