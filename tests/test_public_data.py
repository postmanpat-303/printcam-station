"""Check the actual public data with the release's own lookup and model picker."""

import base64
import hashlib
import json
import re
import unittest
from datetime import date
from runpy import run_path
from urllib.parse import urlsplit

from station.catalog import ADAPTERS, CHECKS, PROFILES, ROOT, matches
from station.smart import builtins, catalog, exact, norm


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return result


def read(name):
    return json.loads(
        (ROOT / "docs" / name).read_text(encoding="utf-8-sig"), object_pairs_hook=unique_object
    )


class PublishedProfiles(unittest.TestCase):
    def test_every_title_and_alias_survives_the_remote_parser(self):
        rows = read("printers.json")
        online = catalog(rows)
        local = builtins()
        self.assertEqual(len(local), len(rows))
        for row in rows:
            title = row["brand"] + " " + row["model"]
            with self.subTest(model=title):
                self.assertEqual(exact(title, local), title)
                self.assertEqual(next(iter(matches(title)))[0], title)
                model = online[norm(title)]
                self.assertEqual(model.name, title)
                self.assertEqual(model.volume, local[title].volume)
                self.assertEqual(model.adapter, local[title].adapter)
                self.assertEqual(model.camera, local[title].camera)
                for code in row.get("codes", []):
                    self.assertEqual(online[norm(row["brand"] + " " + code)], model)

    def test_source_links_and_service_types(self):
        for row in read("printers.json"):
            with self.subTest(model=row["model"]):
                source = urlsplit(row["source"])
                self.assertEqual(source.scheme, "https")
                self.assertTrue(source.hostname)
                self.assertIsNone(source.username)
                self.assertIsNone(source.password)
                self.assertIn(row["adapter"], ADAPTERS)
                self.assertNotIn(row["adapter"], {"mirror", "identify"})

    def test_hardware_evidence_identifies_a_version_and_separate_results(self):
        records = read("verification.json")
        self.assertEqual(records, CHECKS)
        for name, result in records.items():
            with self.subTest(model=name):
                self.assertTrue(PROFILES[name].brand)
                self.assertEqual(date.fromisoformat(result["date"]).isoformat(), result["date"])
                self.assertRegex(result["version"], r"^\d+\.\d+\.\d+$")
                for key in ("platform", "firmware", "mode", "summary"):
                    self.assertTrue(result[key].strip())
                for key in ("discovery", "camera", "progress", "mirror"):
                    self.assertTrue(result[key].strip())
                if result["mirror"] == "Verified":
                    self.assertIn("mirror", PROFILES[name].choices(True))
                if result["camera"] == result["progress"] == "Verified":
                    self.assertIn("Direct camera and status verified", PROFILES[name].tier)

    def test_all_published_desktop_themes_have_previews(self):
        ui = read("ui.json")
        self.assertEqual(ui["themes"][0]["name"], "Standard Dark")
        for i in range(len(ui["themes"])):
            self.assertTrue((ROOT / "docs" / f"preview-{i}.jpg").read_bytes().startswith(b"\xff\xd8"))


class OfflineGuide(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bundle = run_path(str(ROOT / "packaging" / "offline_guide.py"))["bundle"]
        cls.page = bundle()

    def test_no_remote_script_style_font_or_image_requirements(self):
        self.assertNotIn("<script src=", self.page)
        self.assertNotIn('rel="stylesheet"', self.page)
        self.assertIn("connect-src 'none'", self.page)
        self.assertIn("font-src data:", self.page)
        self.assertIn("img-src data:", self.page)
        self.assertIn("Font and icon licences", self.page)
        self.assertNotIn("unsafe-inline", self.page)
        for path in (ROOT / "docs").glob("setup-*.jpg"):
            self.assertIn(base64.b64encode(path.read_bytes()).decode("ascii"), self.page)

    def test_only_the_bundled_script_and_style_are_authorised(self):
        for element in ("script", "style"):
            (content,) = re.findall(f"<{element}>(.*?)</{element}>", self.page, re.S)
            checksum = base64.b64encode(hashlib.sha256(content.encode("utf-8")).digest()).decode("ascii")
            self.assertIn(f"{element}-src 'sha256-{checksum}'", self.page)
