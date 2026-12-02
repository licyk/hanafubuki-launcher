"""utils 层测试：格式化、宽度计算、表格、进度条"""

from __future__ import annotations

import io
import unittest
from unittest import mock

from hanafubuki.utils import (
    AnsiPalette,
    ProgressBar,
    format_duration,
    format_size,
    format_speed,
    render_key_values,
    render_table,
    strip_ansi,
    terminal_width,
    visible_width,
)
from hanafubuki.utils.ansi import pad_visible, truncate_visible
from hanafubuki.utils.term import print_divider, set_color_enabled


class FormatTests(unittest.TestCase):
    def test_size(self) -> None:
        self.assertEqual(format_size(0), "0 B")
        self.assertEqual(format_size(1023), "1023 B")
        self.assertEqual(format_size(1024), "1 KB")
        self.assertEqual(format_size(1536), "1.5 KB")
        self.assertEqual(format_size(41254576), "39.3 MB")
        self.assertEqual(format_size(133691912), "127.5 MB")
        self.assertEqual(format_size(5 * 1024**3), "5 GB")
        self.assertEqual(format_size(-1024), "-1 KB")

    def test_speed_and_duration(self) -> None:
        self.assertEqual(format_speed(0), "--/s")
        self.assertIn("MB/s", format_speed(3.7 * 1024**2))
        self.assertEqual(format_duration(65), "01:05")
        self.assertEqual(format_duration(3725), "1:02:05")
        self.assertEqual(format_duration(-5), "00:00")

    def test_visible_width_handles_wide_chars_and_ansi(self) -> None:
        self.assertEqual(visible_width("abc"), 3)
        self.assertEqual(visible_width("版本"), 4)  # 中文全角按 2 列
        p = AnsiPalette(enabled=True)
        self.assertEqual(visible_width(p.red("abc")), 3)
        self.assertEqual(strip_ansi(p.red("abc")), "abc")

    def test_pad_and_truncate(self) -> None:
        self.assertEqual(pad_visible("ab", 5), "ab   ")
        self.assertEqual(pad_visible("版本", 6), "版本  ")
        self.assertEqual(pad_visible("ab", 5, "right"), "   ab")
        self.assertEqual(truncate_visible("abcdef", 4), "abc…")
        self.assertEqual(truncate_visible("版本号列表", 5), "版本…")
        p = AnsiPalette(enabled=True)
        self.assertEqual(visible_width(truncate_visible(p.green("abcdef"), 4)), 4)
        self.assertIn(AnsiPalette.RESET, truncate_visible(p.green("abcdef"), 4))

    def test_table_alignment_with_wide_and_colored_cells(self) -> None:
        p = AnsiPalette(enabled=True)
        text = render_table(
            ["版本", "平台", "大小"],
            [["0.4.25", "windows", p.cyan("39.3 MB")], ["0.4.24", "linux", "127.5 MB"]],
            aligns=["left", "left", "right"],
        )
        lines = text.splitlines()
        self.assertEqual(len(lines), 4)  # header + sep + 2 rows
        widths = {visible_width(line) for line in lines}
        self.assertEqual(len(widths), 1, f"表格行宽不一致: {widths}")

    def test_key_values(self) -> None:
        text = render_key_values([("版本", "1"), ("数据源", "x")], key_width=4)
        lines = text.splitlines()
        self.assertEqual(visible_width(lines[0].split(":")[0]), visible_width(lines[1].split(":")[0]))


class _FakeTty(io.StringIO):
    def isatty(self) -> bool:
        return True


class DividerTests(unittest.TestCase):
    """分隔线必须按终端显示宽度计算: 中文等全角字符占 2 列"""

    WIDTH = 60

    def setUp(self) -> None:
        set_color_enabled(False)
        self.addCleanup(set_color_enabled, None)

    def _render(self, title: str = "", char: str = "-", width: int = WIDTH) -> str:
        buf = io.StringIO()
        with mock.patch("hanafubuki.utils.term.terminal_width", return_value=width):
            print_divider(char, title=title, stream=buf)
        return buf.getvalue().rstrip("\n")

    def test_plain_line_fills_width(self) -> None:
        self.assertEqual(visible_width(self._render()), self.WIDTH)

    def test_ascii_title_is_centered_and_fills_width(self) -> None:
        line = self._render("INFO")
        self.assertEqual(visible_width(line), self.WIDTH)
        self.assertTrue(line.startswith("---"))
        self.assertTrue(line.endswith("---"))
        self.assertIn(" INFO ", line)

    def test_cjk_title_fills_width(self) -> None:
        """中文标题占 2 列: 若按字符数计算会超出终端宽度"""
        for title in ("安装包制品矩阵", "便携版 (最新 0.1.28, 来源 ModelScope)", "最新版本 · 来源 ModelScope"):
            with self.subTest(title=title):
                self.assertEqual(visible_width(self._render(title)), self.WIDTH)

    def test_cjk_title_is_visually_centered(self) -> None:
        line = self._render("安装包制品矩阵")
        left, _, right = line.partition(" 安装包制品矩阵 ")
        self.assertEqual(visible_width(left), visible_width(right))

    def test_overlong_title_is_truncated_to_width(self) -> None:
        long_title = "这是一个非常非常非常非常非常非常非常非常非常长的标题用来测试截断"
        line = self._render(long_title)
        self.assertEqual(visible_width(line), self.WIDTH)
        self.assertIn("…", line)

    def test_narrow_and_odd_widths_never_exceed(self) -> None:
        for width in (17, 61, 3):
            with self.subTest(width=width):
                line = self._render("安装包制品矩阵", width=width)
                self.assertLessEqual(visible_width(line), width)

    def test_wide_separator_char(self) -> None:
        # 分隔符本身也可能占多列, 重复次数应按其显示宽度折算
        line = self._render("AB", char="─")
        self.assertLessEqual(visible_width(line), self.WIDTH)
        self.assertIn("AB", line)

    def test_outputs_to_stream(self) -> None:
        buf = io.StringIO()
        with mock.patch("hanafubuki.utils.term.terminal_width", return_value=self.WIDTH):
            print_divider(stream=buf)
        self.assertEqual(visible_width(buf.getvalue().rstrip("\n")), self.WIDTH)

    def test_terminal_width_default_for_non_tty(self) -> None:
        self.assertEqual(terminal_width(io.StringIO()), 80)


class ProgressTests(unittest.TestCase):
    def test_renders_and_closes(self) -> None:
        buf = _FakeTty()
        with ProgressBar(total=100, desc="t", file=buf, color=False, ncols=40) as bar:
            bar.update(50)
            bar.update(50)
        out = buf.getvalue()
        self.assertIn("100%", strip_ansi(out))
        self.assertTrue(out.endswith("\n"))

    def test_unknown_total(self) -> None:
        buf = _FakeTty()
        with ProgressBar(total=None, desc="t", file=buf, color=False, ncols=40) as bar:
            bar.update(1234)
        self.assertIn("1.2 KB", strip_ansi(buf.getvalue()))

    def test_disabled_writes_nothing(self) -> None:
        buf = _FakeTty()
        with ProgressBar(total=10, file=buf, disable=True) as bar:
            bar.update(10)
        self.assertEqual(buf.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
