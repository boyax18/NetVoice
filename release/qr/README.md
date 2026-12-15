# Permanent NetVoice QR code

These files encode exactly `https://boyax18.github.io/NetVoice/`, the permanent download website. The address does
not change between releases, so printed copies stay valid; the website always offers the latest stable release.

| File | Use |
| --- | --- |
| `netvoice-qr.svg` | Vector, for printing at any size |
| `netvoice-qr.png` | 720 × 720 px raster (16 px per module, 4-module quiet zone) |
| `netvoice-qr.txt` | Module matrix, used by the regression test |

QR version 5 (37 × 37 modules), error correction level H (about 30 % of the code can be damaged or covered),
byte mode, mask 0. A printable A4 sheet with installation steps is `website/print.html` (open it in a browser and
print, or visit `https://boyax18.github.io/NetVoice/print.html` once the site is published).

Regenerate with `python release/tools/make_qr.py` (Python standard library only). The output was decoded with an
independent decoder (zxing-cpp 3.2.2) to the exact URL; `release/tools/tests/test_qr_and_website.py` checks the
encoder against published ISO/IEC 18004 reference values and guards the committed files against drift.

When printing, keep at least the white border around the code and print no smaller than 2.5 cm (1 in) square.
Test a printed copy with a phone camera before distributing it.
