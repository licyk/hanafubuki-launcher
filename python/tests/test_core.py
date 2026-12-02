"""core 层测试：版本解析、模型、平台检测"""

from __future__ import annotations

import unittest

from hanafubuki.core import (
    ARTIFACT_MATRIX,
    Artifact,
    ReleaseCatalog,
    ReleaseVersion,
    compare_semver,
    default_kind_for,
    expected_filename,
    host_platform,
    parse_semver,
)
from hanafubuki.core.platform import HostPlatform


class SemverTests(unittest.TestCase):
    def test_parse_valid(self) -> None:
        self.assertEqual(parse_semver("0.4.25"), (0, 4, 25))
        self.assertEqual(parse_semver("1.0.0"), (1, 0, 0))

    def test_parse_rejects_prerelease_and_garbage(self) -> None:
        for bad in ("0.4.25-beta", "v0.4.25", "0.4", "01.2.3", "", "abc"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_semver(bad)

    def test_compare(self) -> None:
        self.assertEqual(compare_semver("0.4.25", "0.4.9"), 1)
        self.assertEqual(compare_semver("0.3.28", "0.4.0"), -1)
        self.assertEqual(compare_semver("1.2.3", "1.2.3"), 0)


class ModelTests(unittest.TestCase):
    def test_expected_filename_matches_official_naming(self) -> None:
        self.assertEqual(expected_filename("0.4.25", "windows", "x86_64", "nsis"), "Hanafubuki-0.4.25-windows-x86_64-setup.exe")
        self.assertEqual(expected_filename("0.4.25", "windows", "x86_64", "portable-zip"), "Hanafubuki-0.4.25-windows-x86_64-portable.zip")
        self.assertEqual(expected_filename("0.4.25", "macos", "aarch64", "app-tar-gz"), "Hanafubuki-0.4.25-macos-aarch64.app.tar.gz")
        self.assertEqual(expected_filename("0.4.25", "linux", "x86_64", "appimage"), "Hanafubuki-0.4.25-linux-x86_64.AppImage")

    def test_artifact_matrix_matches_official_order(self) -> None:
        self.assertEqual(len(ARTIFACT_MATRIX), 13)
        self.assertEqual(ARTIFACT_MATRIX[0], ("linux", "aarch64", "appimage"))
        self.assertEqual(ARTIFACT_MATRIX[-1], ("windows", "x86_64", "portable-zip"))

    def test_catalog_lookup(self) -> None:
        a_new = Artifact("windows", "x86_64", "nsis", "f-new", 1, "https://x/f-new", "0.4.25")
        a_old = Artifact("windows", "x86_64", "msi", "f-old", 1, "https://x/f-old", "0.4.9")
        catalog = ReleaseCatalog(
            versions=(ReleaseVersion("0.4.9", (a_old,)), ReleaseVersion("0.4.25", (a_new,))),
            provider="test",
        )
        # 目录故意乱序, latest 仍应选版本号最高者
        latest = catalog.latest
        assert latest is not None
        self.assertEqual(latest.version, "0.4.25")
        old_release = catalog.get("0.4.9")
        assert old_release is not None
        self.assertEqual(old_release.find("windows", "x86_64", "msi"), a_old)
        self.assertIsNone(catalog.get("9.9.9"))
        self.assertIsNone(catalog.find_artifact("0.4.25", "linux", "x86_64", "appimage"))
        self.assertEqual(a_new.target, "windows-x86_64-nsis")


class PlatformTests(unittest.TestCase):
    def test_default_kind_for(self) -> None:
        self.assertEqual(default_kind_for(HostPlatform("windows", "x86_64"), "installer"), "nsis")
        self.assertEqual(default_kind_for(HostPlatform("macos", "aarch64"), "installer"), "dmg")
        self.assertEqual(default_kind_for(HostPlatform("linux", "x86_64"), "installer"), "appimage")
        self.assertEqual(default_kind_for(HostPlatform("windows", "x86_64"), "portable"), "portable-zip")

    def test_host_platform_is_supported(self) -> None:
        host = host_platform()
        self.assertIn(host.platform, ("windows", "macos", "linux"))
        self.assertIn(host.arch, ("x86_64", "aarch64"))


if __name__ == "__main__":
    unittest.main()
