"""cli 层测试：参数解析、别名、帮助、退出码 (不触网)"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from hanafubuki.cli import build_parser, main
from hanafubuki.cli.helpers import arch_choice, kind_choice, platform_choice, variant_choice
from hanafubuki.core.models import Artifact, LauncherArtifact
from hanafubuki.downloader import DownloadResult
from hanafubuki.sources import ResolvedDownload, ResolvedLauncher
from hanafubuki.sources.exceptions import ArtifactUnavailableError
from hanafubuki.sources.latest import LauncherCatalog, LauncherManifest


class ArgChoiceTests(unittest.TestCase):
    def test_platform_aliases(self) -> None:
        self.assertEqual(platform_choice("win"), "windows")
        self.assertEqual(platform_choice("Mac"), "macos")
        self.assertEqual(platform_choice("LINUX"), "linux")

    def test_arch_aliases(self) -> None:
        self.assertEqual(arch_choice("amd64"), "x86_64")
        self.assertEqual(arch_choice("arm64"), "aarch64")
        self.assertEqual(arch_choice("x86_64"), "x86_64")

    def test_kind_aliases(self) -> None:
        self.assertEqual(kind_choice("exe"), "nsis")
        self.assertEqual(kind_choice("setup"), "nsis")
        self.assertEqual(kind_choice("zip"), "portable-zip")
        self.assertEqual(kind_choice("app"), "app-tar-gz")

    def test_variant_aliases(self) -> None:
        self.assertEqual(variant_choice("install"), "installer")
        self.assertEqual(variant_choice("安装包"), "installer")
        self.assertEqual(variant_choice("launcher"), "portable")
        self.assertEqual(variant_choice("便携版"), "portable")

    def test_invalid_choices_raise_argument_type_error(self) -> None:
        for func, bad in ((platform_choice, "solaris"), (arch_choice, "mips"), (kind_choice, "rar"), (variant_choice, "beta")):
            with self.subTest(bad=bad), self.assertRaises(argparse.ArgumentTypeError):
                func(bad)


class ParserTests(unittest.TestCase):
    def test_defaults(self) -> None:
        args = build_parser().parse_args(["download"])
        self.assertEqual(args.variant, "installer")
        self.assertIsNone(args.version)
        self.assertIsNone(args.platform)
        self.assertIsNone(args.arch)
        self.assertIsNone(args.kind)
        self.assertIsNone(args.dest)
        self.assertFalse(args.install)
        self.assertFalse(args.extract)
        self.assertFalse(args.overwrite)
        self.assertTrue(hasattr(args, "func"))

    def test_download_help_lists_all_options(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main(["download", "--help"])
        self.assertEqual(code, 0)
        for option in ("--variant", "--platform", "--arch", "--version", "--kind", "--dest", "--extract", "--install", "--no-progress"):
            self.assertIn(option, buf.getvalue())

    def test_root_without_subcommand_prints_help(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main([])
        self.assertEqual(code, 0)
        self.assertIn("download", buf.getvalue())
        self.assertIn("list", buf.getvalue())

    def test_invalid_platform_exit_2(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = main(["download", "--platform", "solaris"])
        self.assertEqual(code, 2)
        self.assertIn("未知平台", err.getvalue())

    def test_version_flag(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main(["--version"])
        self.assertEqual(code, 0)
        self.assertIn("hanafubuki", buf.getvalue())


def _installer_artifact() -> Artifact:
    return Artifact("windows", "x86_64", "nsis", "Hanafubuki-0.4.25-windows-x86_64-setup.exe", 41254576, "https://x/setup.exe", "0.4.25")


class DownloadCliTests(unittest.TestCase):
    """用 mock 替换网络与下载, 验证 download 的编排逻辑与退出码"""

    def test_error_exit_code_propagates(self) -> None:
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
            mock.patch("hanafubuki.cli.download.resolve_installer", side_effect=ArtifactUnavailableError("没有")),
        ):
            code = main(["download", "--version", "9.9.9", "--dest", "."])
        self.assertEqual(code, 3)

    def test_installer_flow_calls_download_with_resolved_metadata(self) -> None:
        out = io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(out),
            mock.patch("hanafubuki.cli.download.resolve_installer", return_value=ResolvedDownload(_installer_artifact(), "Test")) as resolve_i,
            mock.patch("hanafubuki.cli.download.download_file", return_value=DownloadResult(Path("setup.exe"), 41254576, 0, 1.0, False, "")) as dl,
        ):
            code = main(["download", "--dest", "D:/tmp/x", "--no-progress"])
        self.assertEqual(code, 0)
        resolve_i.assert_called_once()
        dl.assert_called_once()
        opts = dl.call_args.args[1]
        self.assertEqual(opts.filename, "Hanafubuki-0.4.25-windows-x86_64-setup.exe")
        self.assertEqual(opts.expected_size, 41254576)
        self.assertEqual(opts.dest_dir, Path("D:/tmp/x"))
        self.assertIn("下载完成", out.getvalue())

    def test_explicit_target_is_forwarded(self) -> None:
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
            mock.patch("hanafubuki.cli.download.resolve_installer", return_value=ResolvedDownload(_installer_artifact(), "Test")) as resolve_i,
            mock.patch("hanafubuki.cli.download.download_file", return_value=DownloadResult(Path("setup.exe"), 41254576, 0, 1.0, False, "")),
        ):
            main(["download", "--platform", "linux", "--arch", "aarch64", "--version", "0.4.9", "--kind", "deb", "--dest", "D:/tmp/x", "--no-progress"])
        kwargs = resolve_i.call_args.kwargs
        self.assertEqual(kwargs["platform"], "linux")
        self.assertEqual(kwargs["arch"], "aarch64")
        self.assertEqual(kwargs["version"], "0.4.9")
        self.assertEqual(kwargs["kind"], "deb")

    def _run_portable(self, resolved: ResolvedLauncher, argv: list[str]) -> tuple[int, str, tuple[mock.MagicMock, mock.MagicMock]]:
        out = io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(out),
            mock.patch("hanafubuki.cli.download.resolve_launcher", return_value=resolved) as resolve_l,
            mock.patch("hanafubuki.cli.download.download_file", return_value=DownloadResult(Path("l.zip"), 1, 0, 0.1, False, "")) as dl,
        ):
            code = main(argv)
        return code, out.getvalue(), (resolve_l, dl)

    def test_portable_default_uses_latest_and_keeps_official_filename(self) -> None:
        launcher = LauncherArtifact("windows", "x86_64", "hanafubuki-launcher-windows-x86_64.zip", "https://x/l.zip", "0.1.28")
        code, _out, (resolve_l, dl) = self._run_portable(ResolvedLauncher(launcher, "Test", catalog=None), ["download", "--variant", "portable", "--dest", "D:/tmp/x", "--no-progress"])
        self.assertEqual(code, 0)
        resolve_l.assert_called_once()
        self.assertIsNone(resolve_l.call_args.kwargs["version"], "未传 --version 时不应请求目录")
        self.assertEqual(dl.call_args.args[1].filename, "hanafubuki-launcher-windows-x86_64.zip")

    def test_portable_specified_version_is_forwarded_and_keeps_official_filename(self) -> None:
        """指定版本时版本号传给 resolver, 文件名仍保留官方原名

        便携版 Launcher 启动时会自更新到最新版, 旧版本没有实际意义, 同名也不构成问题。
        """
        launcher = LauncherArtifact("windows", "x86_64", "hanafubuki-launcher-windows-x86_64.zip", "https://x/l.zip", "0.1.5")
        manifest = LauncherManifest("0.1.5", (launcher,), "Test")
        resolved = ResolvedLauncher(launcher, "Test", manifest=manifest, catalog=LauncherCatalog((manifest,), "Test"))
        code, out, (resolve_l, dl) = self._run_portable(resolved, ["download", "--variant", "portable", "--version", "0.1.5", "--dest", "D:/tmp/x", "--no-progress"])
        self.assertEqual(code, 0)
        self.assertEqual(resolve_l.call_args.kwargs["version"], "0.1.5")
        self.assertEqual(dl.call_args.args[1].filename, "hanafubuki-launcher-windows-x86_64.zip")
        self.assertNotIn("忽略 --version", out)

    def test_portable_explicit_latest_keeps_official_filename(self) -> None:
        launcher = LauncherArtifact("windows", "x86_64", "hanafubuki-launcher-windows-x86_64.zip", "https://x/l.zip", "0.1.28")
        argv = ["download", "--variant", "portable", "--version", "latest", "--dest", "D:/tmp/x", "--no-progress"]
        code, _out, (_resolve_l, dl) = self._run_portable(ResolvedLauncher(launcher, "Test", catalog=None), argv)
        self.assertEqual(code, 0)
        self.assertEqual(dl.call_args.args[1].filename, "hanafubuki-launcher-windows-x86_64.zip")

    def test_reuse_message(self) -> None:
        out = io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(out),
            mock.patch("hanafubuki.cli.download.resolve_installer", return_value=ResolvedDownload(_installer_artifact(), "Test")),
            mock.patch("hanafubuki.cli.download.download_file", return_value=DownloadResult(Path("setup.exe"), 41254576, 0, 0.0, True, "")),
        ):
            code = main(["download", "--dest", "D:/tmp/x", "--no-progress"])
        self.assertEqual(code, 0)
        self.assertIn("复用", out.getvalue())


class PortableQueryCliTests(unittest.TestCase):
    """versions / list --variant portable 的编排逻辑 (mock 网络)"""

    def _catalog(self) -> LauncherCatalog:
        def entry(version: str) -> LauncherManifest:
            artifacts = (
                LauncherArtifact("windows", "x86_64", "hanafubuki-launcher-windows-x86_64.zip", f"https://x/{version}/win.zip", version),
                LauncherArtifact("linux", "x86_64", "hanafubuki-launcher-linux-x86_64.tar.gz", f"https://x/{version}/lin.tar.gz", version),
            )
            return LauncherManifest(version, artifacts, "Test")

        return LauncherCatalog((entry("0.1.28"), entry("0.1.27"), entry("0.1.1")), "Test")

    def test_versions_portable_lists_all_versions_with_latest_marker(self) -> None:
        out = io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(out),
            mock.patch("hanafubuki.cli.query.resolve_launcher_catalog", return_value=self._catalog()),
            mock.patch("hanafubuki.cli.query.resolve_release_catalog") as installer_cat,
        ):
            code = main(["versions", "--variant", "portable"])
        self.assertEqual(code, 0)
        installer_cat.assert_not_called()
        lines = [line for line in out.getvalue().splitlines() if line and not line.startswith("NET")]
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[0].startswith("0.1.28"))
        self.assertIn("(latest)", lines[0])
        self.assertIn("2 个目标", lines[0])
        self.assertNotIn("(latest)", lines[1])

    def test_versions_portable_json(self) -> None:
        out = io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(out),
            mock.patch("hanafubuki.cli.query.resolve_launcher_catalog", return_value=self._catalog()),
        ):
            code = main(["--json", "versions", "--variant", "portable"])
        self.assertEqual(code, 0)
        data = json.loads(out.getvalue())
        self.assertEqual(data["variant"], "portable")
        self.assertEqual(data["latest"], "0.1.28")
        self.assertEqual(data["versions"], ["0.1.28", "0.1.27", "0.1.1"])

    def test_versions_default_is_installer(self) -> None:
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
            mock.patch("hanafubuki.cli.query.resolve_launcher_catalog") as portable_cat,
            mock.patch("hanafubuki.cli.query.resolve_release_catalog") as installer_cat,
        ):
            code = main(["versions"])
        self.assertEqual(code, 0)
        installer_cat.assert_called_once()
        portable_cat.assert_not_called()

    def test_list_portable_default_shows_latest_only(self) -> None:
        out = io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(out),
            mock.patch("hanafubuki.cli.query.resolve_launcher_catalog", return_value=self._catalog()),
        ):
            code = main(["list", "--variant", "portable"])
        self.assertEqual(code, 0)
        self.assertIn("共 3 个版本", out.getvalue())
        self.assertIn("0.1.28", out.getvalue())
        self.assertNotIn("0.1.27", out.getvalue())
        self.assertNotIn("0.1.1", out.getvalue())

    def test_list_portable_all_and_platform_filter(self) -> None:
        out = io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(out),
            mock.patch("hanafubuki.cli.query.resolve_launcher_catalog", return_value=self._catalog()),
        ):
            code = main(["list", "--variant", "portable", "--all", "--platform", "linux"])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("0.1.1", text)
        self.assertIn("hanafubuki-launcher-linux-x86_64.tar.gz", text)
        self.assertNotIn("hanafubuki-launcher-windows-x86_64.zip", text)

    def test_list_portable_missing_version_exits_3(self) -> None:
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
            mock.patch("hanafubuki.cli.query.resolve_launcher_catalog", return_value=self._catalog()),
        ):
            code = main(["list", "--variant", "portable", "--version", "9.9.9"])
        self.assertEqual(code, 3)


if __name__ == "__main__":
    unittest.main()
