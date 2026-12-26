import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import codeforces_badge


class CodeforcesBadgeTests(unittest.TestCase):
    def test_refresh_saves_rating_and_preserves_badge_on_upstream_failure(self):
        profile = json.dumps({"status": "OK", "result": [
            {"handle": "Sakura_Love", "maxRating": 1725}
        ]}).encode()
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" aria-label="Codeforces: 1725"><title>Codeforces: 1725</title></svg>'
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "codeforces.svg"
            with patch.object(codeforces_badge, "urlopen", side_effect=[io.BytesIO(profile), io.BytesIO(svg)]) as request:
                codeforces_badge.refresh(output)
            self.assertEqual(output.read_bytes(), svg)
            self.assertEqual(request.call_args_list[0].args[0],
                             "https://codeforces.com/api/user.info?handles=Sakura_Love")
            badge_request = request.call_args_list[1].args[0]
            parsed = urlsplit(badge_request.full_url)
            self.assertEqual(parsed.netloc, "img.shields.io")
            self.assertEqual(parsed.path, "/badge/Codeforces-1725-E0AF68")
            self.assertEqual(parse_qs(parsed.query), {
                "logo": ["codeforces"], "logoColor": ["white"], "style": ["flat-square"],
                "labelColor": ["131824"], "color": ["E0AF68"],
            })
            for responses in (
                [OSError("API unavailable")],
                [io.BytesIO(b'{"status":"FAILED"}')],
                [io.BytesIO(profile), io.BytesIO(b'<svg aria-label="Codeforces: inaccessible"/>')],
                [io.BytesIO(profile), io.BytesIO(b'<html>rate limited</html>')],
            ):
                with self.subTest(responses=responses):
                    with patch.object(codeforces_badge, "urlopen", side_effect=responses):
                        with self.assertRaises((OSError, ValueError)):
                            codeforces_badge.refresh(output)
                    self.assertEqual(output.read_bytes(), svg)

    def test_invalid_user_or_rating_keeps_the_saved_badge(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "codeforces.svg"
            output.write_bytes(b"last valid badge")
            for handle, rating in (("someone_else", 1725), ("Sakura_Love", None),
                                   ("Sakura_Love", True), ("Sakura_Love", -1),
                                   ("Sakura_Love", 0), ("Sakura_Love", "1725")):
                with self.subTest(handle=handle, rating=rating):
                    profile = json.dumps({"status": "OK", "result": [
                        {"handle": handle, "maxRating": rating}]}).encode()
                    with patch.object(codeforces_badge, "urlopen", return_value=io.BytesIO(profile)) as request:
                        with self.assertRaises(ValueError):
                            codeforces_badge.refresh(output)
                    self.assertEqual(request.call_count, 1)
                    self.assertEqual(output.read_bytes(), b"last valid badge")

    def test_saved_badge_is_a_real_rating_in_the_midnight_palette(self):
        output = Path(__file__).resolve().parents[1] / "assets/codeforces.svg"
        root = ElementTree.parse(output).getroot()
        self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")
        self.assertRegex(root.get("aria-label", ""), r"^Codeforces: [1-9][0-9]*$")
        content = output.read_text(encoding="utf-8").lower()
        self.assertIn("#131824", content)
        self.assertIn("#e0af68", content)


if __name__ == "__main__":
    unittest.main()
