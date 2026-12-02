"""sources 层测试：清单解析校验与制品选择 (基于真实快照)"""

from __future__ import annotations

import copy
import unittest

from hanafubuki.sources import (
    ArtifactUnavailableError,
    ManifestFormatError,
    parse_latest_manifest,
    parse_launcher_catalog,
    parse_launcher_manifest,
    parse_release_catalog,
    resolve_installer,
    resolve_launcher_version,
    resolve_version,
)
from hanafubuki.sources.exceptions import ManifestError
from tests.fixtures import load


class CatalogParseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.raw = load("versions")

    def test_parses_real_snapshot(self) -> None:
        catalog = parse_release_catalog(self.raw, provider="ModelScope")
        self.assertEqual(len(catalog.versions), 34)
        latest = catalog.latest
        assert latest is not None
        self.assertEqual(latest.version, "0.4.25")
        self.assertEqual(catalog.provider, "ModelScope")
        # 最新版含全部 13 个矩阵目标
        self.assertEqual(len(latest.artifacts), 13)

    def test_rejects_wrong_product(self) -> None:
        raw = copy.deepcopy(self.raw)
        raw["product"]["identifier"] = "org.evil.app"
        with self.assertRaises(ManifestFormatError):
            parse_release_catalog(raw)

    def test_rejects_wrong_schema(self) -> None:
        raw = copy.deepcopy(self.raw)
        raw["schemaVersion"] = 2
        with self.assertRaises(ManifestFormatError):
            parse_release_catalog(raw)

    def test_rejects_unknown_top_level_key(self) -> None:
        raw = copy.deepcopy(self.raw)
        raw["extra"] = 1
        with self.assertRaises(ManifestFormatError):
            parse_release_catalog(raw)

    def test_rejects_duplicate_versions(self) -> None:
        raw = copy.deepcopy(self.raw)
        raw["versions"].insert(1, copy.deepcopy(raw["versions"][0]))
        with self.assertRaises(ManifestFormatError):
            parse_release_catalog(raw)

    def test_rejects_ascending_order(self) -> None:
        raw = copy.deepcopy(self.raw)
        raw["versions"].reverse()
        with self.assertRaises(ManifestFormatError):
            parse_release_catalog(raw)

    def test_rejects_filename_mismatch(self) -> None:
        raw = copy.deepcopy(self.raw)
        raw["versions"][0]["artifacts"][0]["filename"] = "evil.AppImage"
        with self.assertRaises(ManifestFormatError):
            parse_release_catalog(raw)

    def test_rejects_http_url(self) -> None:
        raw = copy.deepcopy(self.raw)
        raw["versions"][0]["artifacts"][0]["url"] = "http://example.com/" + raw["versions"][0]["artifacts"][0]["filename"]
        with self.assertRaises(ManifestFormatError):
            parse_release_catalog(raw)

    def test_rejects_bad_artifact_matrix_order(self) -> None:
        raw = copy.deepcopy(self.raw)
        artifacts = raw["versions"][0]["artifacts"]
        # 把矩阵中靠后的目标挪到前面, 破坏升序
        artifacts.insert(0, artifacts.pop())
        with self.assertRaises(ManifestFormatError):
            parse_release_catalog(raw)

    def test_allows_missing_targets(self) -> None:
        raw = copy.deepcopy(self.raw)
        raw["versions"][0]["artifacts"] = raw["versions"][0]["artifacts"][:3]
        catalog = parse_release_catalog(raw)
        latest = catalog.latest
        assert latest is not None
        self.assertEqual(len(latest.artifacts), 3)


class LatestParseTests(unittest.TestCase):
    def test_installer_latest(self) -> None:
        version, platforms = parse_latest_manifest(load("latest"))
        self.assertEqual(version, "0.4.25")
        self.assertIn("windows-x86_64-nsis", platforms)
        self.assertTrue(platforms["windows-x86_64-nsis"][0])  # signature 非空

    def test_launcher_latest(self) -> None:
        manifest = parse_launcher_manifest(load("launcher_latest"))
        self.assertEqual(manifest.version, "0.1.28")
        targets = {a.target for a in manifest.artifacts}
        self.assertEqual(targets, {"linux-aarch64", "linux-x86_64", "macos-aarch64", "macos-x86_64", "windows-x86_64"})
        win = manifest.find("windows", "x86_64")
        assert win is not None
        self.assertEqual(win.filename, "hanafubuki-launcher-windows-x86_64.zip")
        self.assertIsNone(manifest.find("windows", "aarch64"))

    def test_rejects_non_base64_signature(self) -> None:
        raw = copy.deepcopy(load("launcher_latest"))
        raw["platforms"]["windows"]["x86_64"]["signature"] = "not base64!!!"
        with self.assertRaises(ManifestFormatError):
            parse_launcher_manifest(raw)

    def test_rejects_launcher_url_without_filename(self) -> None:
        raw = copy.deepcopy(load("launcher_latest"))
        raw["platforms"]["windows"]["x86_64"]["url"] = "https://example.com/other.zip"
        with self.assertRaises(ManifestFormatError):
            parse_launcher_manifest(raw)

    def test_rejects_unknown_platform_key(self) -> None:
        raw = copy.deepcopy(load("latest"))
        raw["platforms"]["windows-arm64-nsis"] = raw["platforms"]["windows-x86_64-nsis"]
        with self.assertRaises(ManifestFormatError):
            parse_latest_manifest(raw)


class LauncherCatalogParseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.raw = load("launcher_versions")

    def test_parses_real_snapshot(self) -> None:
        catalog = parse_launcher_catalog(self.raw, provider="ModelScope")
        self.assertEqual(catalog.provider, "ModelScope")
        self.assertEqual(len(catalog.versions), 28)
        latest = catalog.latest
        assert latest is not None
        self.assertEqual(latest.version, "0.1.28")
        self.assertEqual(catalog.versions[-1].version, "0.1.1")
        # 每个版本都是一份完整的 latest 格式清单, 5 个目标齐全
        for manifest in catalog.versions:
            self.assertEqual(len(manifest.artifacts), 5, manifest.version)
            self.assertEqual(manifest.provider, "ModelScope")

    def test_latest_entry_matches_latest_json(self) -> None:
        """目录 versions[0] 必须与 latest.json 完全一致 (上游保证, 这里做契约校验)"""
        catalog = parse_launcher_catalog(self.raw)
        latest_json = parse_launcher_manifest(load("launcher_latest"))
        latest = catalog.latest
        assert latest is not None
        self.assertEqual(latest.version, latest_json.version)
        self.assertEqual({a.target: (a.url, a.signature) for a in latest.artifacts}, {a.target: (a.url, a.signature) for a in latest_json.artifacts})

    def test_rejects_top_level_extra_key(self) -> None:
        raw = copy.deepcopy(self.raw)
        raw["schemaVersion"] = 1  # 便携版目录没有这个键
        with self.assertRaises(ManifestFormatError):
            parse_launcher_catalog(raw)

    def test_rejects_empty_versions(self) -> None:
        raw = copy.deepcopy(self.raw)
        raw["versions"] = []
        with self.assertRaises(ManifestFormatError):
            parse_launcher_catalog(raw)

    def test_rejects_entry_with_artifacts_key(self) -> None:
        """便携版条目是 platforms 而非 artifacts, 混入安装包格式应被拒绝"""
        raw = copy.deepcopy(self.raw)
        raw["versions"][0]["artifacts"] = []
        with self.assertRaises(ManifestFormatError):
            parse_launcher_catalog(raw)

    def test_rejects_duplicate_versions(self) -> None:
        raw = copy.deepcopy(self.raw)
        raw["versions"].insert(1, copy.deepcopy(raw["versions"][0]))
        with self.assertRaises(ManifestFormatError):
            parse_launcher_catalog(raw)

    def test_rejects_ascending_order(self) -> None:
        raw = copy.deepcopy(self.raw)
        raw["versions"].reverse()
        with self.assertRaises(ManifestFormatError):
            parse_launcher_catalog(raw)

    def test_rejects_bad_entry_platform(self) -> None:
        raw = copy.deepcopy(self.raw)
        raw["versions"][0]["platforms"]["windows-arm64"] = raw["versions"][0]["platforms"]["windows"]
        with self.assertRaises(ManifestFormatError):
            parse_launcher_catalog(raw)


class LauncherResolveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = parse_launcher_catalog(load("launcher_versions"), provider="ModelScope")

    def test_latest(self) -> None:
        self.assertEqual(resolve_launcher_version(self.catalog, None).version, "0.1.28")
        self.assertEqual(resolve_launcher_version(self.catalog, "latest").version, "0.1.28")

    def test_specific_and_v_prefix(self) -> None:
        self.assertEqual(resolve_launcher_version(self.catalog, "0.1.1").version, "0.1.1")
        self.assertEqual(resolve_launcher_version(self.catalog, "v0.1.5").version, "0.1.5")

    def test_missing_and_invalid(self) -> None:
        with self.assertRaises(ArtifactUnavailableError):
            resolve_launcher_version(self.catalog, "9.9.9")
        with self.assertRaises(ArtifactUnavailableError):
            resolve_launcher_version(self.catalog, "0.1")

    def test_version_urls_point_at_own_release_dir(self) -> None:
        """每个版本的 URL 必须指向自己的 releases/<version>/ 目录, 不能被 latest 覆盖"""
        from urllib.parse import parse_qs, unquote, urlparse

        for manifest in self.catalog.versions:
            for artifact in manifest.artifacts:
                path = unquote(parse_qs(urlparse(artifact.url).query).get("FilePath", [""])[0])
                self.assertIn(f"/releases/{manifest.version}/", path, f"{manifest.version} {artifact.target}")


class ResolveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = parse_release_catalog(load("versions"), provider="ModelScope")

    def test_latest(self) -> None:
        self.assertEqual(resolve_version(self.catalog, None).version, "0.4.25")
        self.assertEqual(resolve_version(self.catalog, "latest").version, "0.4.25")

    def test_specific(self) -> None:
        self.assertEqual(resolve_version(self.catalog, "0.4.9").version, "0.4.9")
        self.assertEqual(resolve_version(self.catalog, "v0.4.9").version, "0.4.9")

    def test_missing_version(self) -> None:
        with self.assertRaises(ArtifactUnavailableError):
            resolve_version(self.catalog, "9.9.9")
        with self.assertRaises(ArtifactUnavailableError):
            resolve_version(self.catalog, "not-a-version")

    def test_installer_selection(self) -> None:
        result = resolve_installer(version="0.4.9", platform="windows", arch="x86_64", kind="msi", catalog=self.catalog)
        self.assertEqual(result.artifact.filename, "Hanafubuki-0.4.9-windows-x86_64.msi")
        self.assertEqual(result.provider, "ModelScope")

    def test_installer_platform_default_kind(self) -> None:
        # 不指定 kind 时按平台推荐
        self.assertEqual(resolve_installer(platform="macos", arch="aarch64", catalog=self.catalog).artifact.kind, "dmg")
        self.assertEqual(resolve_installer(platform="linux", arch="x86_64", catalog=self.catalog).artifact.kind, "appimage")

    def test_installer_unsupported_combination(self) -> None:
        with self.assertRaises(ArtifactUnavailableError):
            resolve_installer(platform="linux", arch="x86_64", kind="nsis", catalog=self.catalog)
        with self.assertRaises(ArtifactUnavailableError):
            resolve_installer(platform="windows", arch="aarch64", catalog=self.catalog)

    def test_manifest_error_hierarchy(self) -> None:
        self.assertTrue(issubclass(ArtifactUnavailableError, ManifestError))
        self.assertTrue(issubclass(ManifestFormatError, ManifestError))


if __name__ == "__main__":
    unittest.main()
