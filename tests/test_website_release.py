"""The optional Pages file checker only accepts a complete, verified release."""

import hashlib
import unittest
from pathlib import Path
from runpy import run_path
from unittest.mock import patch

from station import REPO

website = run_path(str(Path(__file__).resolve().parents[1] / "packaging" / "website_release.py"))
manifest = website["manifest"]
read_public = website["read_public"]
version = "7.0.2"
tag = "v" + version


def asset(name, payload):
    return {
        "name": name,
        "size": len(payload),
        "state": "uploaded",
        "digest": "sha256:" + hashlib.sha256(payload).hexdigest(),
        "browser_download_url": f"{REPO}/releases/download/{tag}/{name}",
    }


class PublicDownloads(unittest.TestCase):
    def setUp(self):
        packages = [asset(f"PrintCam-Station-{version}-file-{i}.zip", bytes([i])) for i in range(16)]
        self.sums = "".join(f"{p['digest'][7:]}  {p['name']}\n" for p in packages).encode()
        self.release = {
            "tag_name": tag,
            "draft": False,
            "prerelease": False,
            "assets": [*packages, asset("SHA256SUMS.txt", self.sums)],
        }

    def test_hashes_include_the_list_itself_but_the_website_only_lists_binaries(self):
        result = manifest(self.release, self.sums, version)
        self.assertEqual(len(result["files"]), 16)
        self.assertNotIn("SHA256SUMS.txt", result["files"])
        first = self.release["assets"][0]
        self.assertEqual(result["files"][first["name"]], {"bytes": 1, "sha256": first["digest"][7:]})

    def test_only_the_expected_final_release(self):
        for key, value in (("tag_name", "v0.0.1"), ("draft", True), ("prerelease", True)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                manifest({**self.release, key: value}, self.sums, version)

    def test_missing_duplicate_unexpected_and_changed_checksums(self):
        for invalid in [self.sums[1:], self.sums + self.sums, self.sums.replace(b"file-1.", b"../"), b""]:
            with self.assertRaises(ValueError):
                manifest(self.release, invalid, version)
        self.release["assets"].pop()
        with self.assertRaises(ValueError):
            manifest(self.release, self.sums, version)

    def test_wrong_size_type_or_mismatched_metadata(self):
        assets = self.release["assets"]
        first = assets[0]
        for key, value in (
            ("digest", "sha256:" + "0" * 64),
            ("state", "preparing"),
            ("size", 0),
            ("size", True),
            ("browser_download_url", "https://example.invalid/"),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                assets[0] = {**first, key: value}
                manifest(self.release, self.sums, version)

    @patch("requests.Session")
    def test_follows_only_public_release_hosts(self, session):
        client = session.return_value.__enter__.return_value
        response = client.get.return_value.__enter__.return_value
        response.is_redirect = True
        response.headers = {"Location": "https://example.invalid/redirected"}
        with self.assertRaisesRegex(ValueError, "Unexpected release URL"):
            read_public(REPO)
        self.assertEqual(client.get.call_count, 1)
        self.assertFalse(client.trust_env)
        self.assertFalse(client.get.call_args.kwargs["allow_redirects"])

    @patch("requests.Session")
    def test_bounds_manifest_size(self, session):
        response = session.return_value.__enter__.return_value.get.return_value.__enter__.return_value
        response.is_redirect = False
        response.raw.read.return_value = b"x" * (website["MAX_RESPONSE"] + 1)
        with self.assertRaisesRegex(ValueError, "Unexpected response size"):
            read_public(REPO)
