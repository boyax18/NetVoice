"""QR code and download-website checks (standard library only)."""

from __future__ import annotations

import html.parser
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import make_qr  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
WEBSITE = ROOT / "website"
QR_DIR = ROOT / "release" / "qr"


class ReedSolomonAndBchTest(unittest.TestCase):
    """Reference values published with ISO/IEC 18004 and in common QR tutorials, independent of this encoder."""

    def test_reed_solomon_matches_the_hello_world_1m_example(self):
        data = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17]
        self.assertEqual([196, 35, 39, 119, 235, 215, 231, 226, 93, 23], make_qr.rs_remainder(data, 10))

    def test_format_information_matches_the_standard_table(self):
        expected = {("L", 0): "111011111000100", ("M", 0): "101010000010010", ("Q", 0): "011010101011111",
                    ("H", 0): "001011010001001", ("H", 7): "000100000111011", ("M", 5): "100000011001110"}
        for (level, mask), bits in expected.items():
            self.assertEqual(bits, format(make_qr.format_bits(level, mask), "015b"), (level, mask))

    def test_version_information_matches_the_standard_table(self):
        self.assertEqual("000111110010010100", format(make_qr.version_bits(7), "018b"))
        self.assertEqual("001010010011010011", format(make_qr.version_bits(10), "018b"))


class PermanentQrTest(unittest.TestCase):
    def test_code_encodes_the_permanent_website(self):
        code = make_qr.QrCode(make_qr.WEBSITE)
        self.assertEqual("https://boyax18.github.io/NetVoice/", code.text)
        self.assertEqual((5, "H", 37), (code.version, code.level, code.size))

    def test_committed_files_match_the_generator(self):
        # The committed matrix was decoded independently (zxing-cpp 3.2.2) when generated; any drift fails here.
        code = make_qr.QrCode(make_qr.WEBSITE)
        self.assertEqual(code.text_matrix(), (QR_DIR / "netvoice-qr.txt").read_text(encoding="ascii"))
        self.assertEqual(code.svg(), (QR_DIR / "netvoice-qr.svg").read_text(encoding="utf-8"))
        self.assertEqual(code.png(), (QR_DIR / "netvoice-qr.png").read_bytes())
        self.assertEqual((QR_DIR / "netvoice-qr.svg").read_bytes(), (WEBSITE / "assets" / "netvoice-qr.svg").read_bytes())
        self.assertEqual((QR_DIR / "netvoice-qr.png").read_bytes(), (WEBSITE / "assets" / "netvoice-qr.png").read_bytes())

    def test_png_is_well_formed(self):
        data = (QR_DIR / "netvoice-qr.png").read_bytes()
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(b"IHDR", data[12:16])
        self.assertEqual((45 * 16, 45 * 16), (int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")))


class _Collector(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.text: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data):
        self.text.append(data)


def parse(name: str) -> _Collector:
    collector = _Collector()
    collector.feed((WEBSITE / name).read_text(encoding="utf-8"))
    return collector


class WebsiteTest(unittest.TestCase):
    def test_required_content_is_present(self):
        page = parse("index.html")
        text = " ".join(" ".join(page.text).split())
        for phrase in ("NetVoice", "Developed by Ronald C. Arias", "OJT trainees", "computer laboratory", "Features",
                       "Requirements", "Android 8.0", "Install", "Release notes", "Security and privacy",
                       "Latest stable version", "Download netvoice.apk", "Source code on GitHub"):
            self.assertIn(phrase, text, phrase)
        hrefs = {attrs.get("href") for tag, attrs in page.tags if tag == "a"}
        self.assertIn("https://github.com/boyax18/NetVoice/releases/latest/download/netvoice.apk", hrefs)
        self.assertIn("https://github.com/boyax18/NetVoice/releases/latest", hrefs)
        self.assertIn("https://github.com/boyax18/NetVoice", hrefs)
        self.assertIn("print.html", hrefs)

    def test_pages_load_nothing_from_third_parties(self):
        for name in ("index.html", "print.html"):
            page = parse(name)
            for tag, attrs in page.tags:
                for attribute in ("src",):
                    value = attrs.get(attribute)
                    if value:
                        self.assertFalse(re.match(r"^(https?:)?//", value), f"{name}: external {tag} {value}")
                if tag == "link":
                    self.assertFalse(re.match(r"^(https?:)?//", attrs.get("href") or ""), f"{name}: external stylesheet")
            csp = [attrs.get("content") for tag, attrs in page.tags if tag == "meta" and attrs.get("http-equiv") == "Content-Security-Policy"]
            self.assertEqual(1, len(csp), name)
            self.assertIn("default-src 'none'", csp[0])
            self.assertNotIn("unsafe-inline", csp[0])

    def test_script_reads_only_the_latest_stable_release_and_never_injects_html(self):
        script = (WEBSITE / "app.js").read_text(encoding="utf-8")
        self.assertEqual({"https://api.github.com/repos/boyax18/NetVoice/releases/latest"},
                         set(re.findall(r"https://api\.github\.com[^\"']*", script)))
        self.assertNotIn("innerHTML", script)
        self.assertNotIn("eval(", script)
        self.assertIn("release.prerelease", script)
        self.assertIn("release.draft", script)
        self.assertIn("No stable NetVoice release has been published yet", script)

    def test_every_local_reference_exists(self):
        for name in ("index.html", "print.html"):
            for tag, attrs in parse(name).tags:
                for attribute in ("src", "href"):
                    value = attrs.get(attribute)
                    if value and not re.match(r"^(https?:|#|mailto:)", value):
                        self.assertTrue((WEBSITE / value).is_file(), f"{name}: missing {value}")

    def test_printable_sheet_has_the_qr_and_steps(self):
        text = " ".join(" ".join(parse("print.html").text).split())
        for phrase in ("Install", "Connect and talk", "Developed by Ronald C. Arias", "1.3.0"):
            self.assertIn(phrase, text)
        source = (WEBSITE / "print.html").read_text(encoding="utf-8").replace("<wbr>", "")
        self.assertIn('<p class="url">boyax18.github.io/NetVoice</p>', source)
        self.assertIn(("img", "assets/netvoice-qr.svg"), [(t, a.get("src")) for t, a in parse("print.html").tags])


if __name__ == "__main__":
    unittest.main()
