"""installer 层测试：解压安全性、格式检测"""

from __future__ import annotations

import os
import shutil
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

from hanafubuki.installer import (
    detect_archive_format,
    extract_archive,
    find_executable,
    supported_install_kinds,
)
from hanafubuki.installer.exceptions import ExtractError, UnsupportedArchiveError


class ArchiveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="hfbk-test-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def _make_zip(self, name: str, entries: dict[str, bytes]) -> Path:
        path = self.tmp / name
        with zipfile.ZipFile(path, "w") as archive:
            for member, data in entries.items():
                archive.writestr(member, data)
        return path

    def test_detect_format(self) -> None:
        self.assertEqual(detect_archive_format(Path("a.zip")), "zip")
        self.assertEqual(detect_archive_format(Path("a.tar.gz")), "tar-gz")
        self.assertEqual(detect_archive_format(Path("a.TGZ")), "tar-gz")
        self.assertEqual(detect_archive_format(Path("a.tar.xz")), "tar-xz")
        self.assertEqual(detect_archive_format(Path("a.tar")), "tar")
        with self.assertRaises(UnsupportedArchiveError):
            detect_archive_format(Path("a.rar"))

    def test_extract_zip(self) -> None:
        src = self._make_zip("ok.zip", {"a.txt": b"hello", "sub/b.txt": b"world"})
        out = self.tmp / "out"
        count = extract_archive(src, out, progress=False)
        self.assertEqual(count, 2)
        self.assertEqual((out / "a.txt").read_bytes(), b"hello")
        self.assertEqual((out / "sub" / "b.txt").read_bytes(), b"world")

    def test_rejects_zip_slip(self) -> None:
        for evil in ("../escape.txt", "sub/../../escape.txt", "/abs.txt", "C:/abs.txt"):
            with self.subTest(evil=evil):
                src = self._make_zip("evil.zip", {evil: b"pwned"})
                with self.assertRaises(ExtractError):
                    extract_archive(src, self.tmp / "evil_out", progress=False)
        self.assertFalse((self.tmp / "escape.txt").exists())

    def test_rejects_symlink_escaping(self) -> None:
        path = self.tmp / "link.zip"
        info = zipfile.ZipInfo("link.txt")
        info.external_attr = 0o120777 << 16  # S_IFLNK | 0777
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(info, "../../outside.txt")
        with self.assertRaises(ExtractError):
            extract_archive(path, self.tmp / "link_out", progress=False)

    def test_extract_tar_gz_with_strip(self) -> None:
        src_dir = self.tmp / "src" / "top"
        src_dir.mkdir(parents=True)
        (src_dir / "run.sh").write_bytes(b"#!/bin/sh\n")
        (src_dir / "d").mkdir()
        (src_dir / "d" / "x.bin").write_bytes(os.urandom(2048))
        tgz = self.tmp / "p.tar.gz"
        with tarfile.open(tgz, "w:gz") as archive:
            archive.add(src_dir, arcname="top")

        out = self.tmp / "strip"
        count = extract_archive(tgz, out, progress=False, strip_components=1)
        self.assertEqual(count, 2)
        self.assertTrue((out / "run.sh").is_file())
        self.assertTrue((out / "d" / "x.bin").is_file())
        self.assertFalse((out / "top").exists())
        self.assertFalse((out / ".p.strip-tmp").exists())
        self.assertEqual(find_executable(out, names=("run.sh",)), out / "run.sh")

    def test_extract_missing_file(self) -> None:
        with self.assertRaises(ExtractError):
            extract_archive(self.tmp / "nope.zip", self.tmp / "x", progress=False)

    def test_supported_install_kinds(self) -> None:
        self.assertIn("nsis", supported_install_kinds())
        self.assertIn("msi", supported_install_kinds())
        # portable-zip 不是"安装", 而是"解压"
        self.assertNotIn("portable-zip", supported_install_kinds())


if __name__ == "__main__":
    unittest.main()
