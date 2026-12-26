"""Build the download metadata from a published PrintCam Station release.

Run after publishing, before updating Pages. This is a maintainer tool. The
desktop app never calls it or contacts a release server at startup.
"""

import hashlib
import json
import re
import sys
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from station import REPO, __version__  # noqa: E402

MAX_RESPONSE = 1_048_576
PUBLIC_SOURCES = {
    "api.github.com",
    "github.com",
    "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
}


def read_public(url):
    with requests.Session() as session:
        # Check public downloads anonymously, without any maintainer credentials.
        session.trust_env = False
        session.headers.update(
            {"User-Agent": "PrintCam-Station/website-release", "Accept-Encoding": "identity"}
        )
        for _ in range(3):
            target = urlsplit(url)
            if target.scheme != "https" or target.netloc not in PUBLIC_SOURCES:
                raise ValueError("Unexpected release URL")
            with session.get(url, timeout=30, stream=True, allow_redirects=False) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers["Location"])
                    continue
                response.raise_for_status()
                body = response.raw.read(MAX_RESPONSE + 1)
                if len(body) > MAX_RESPONSE:
                    raise ValueError("Unexpected response size")
                return body
    raise ValueError("Too many redirects")


def manifest(release, sums, version):
    """Match the published checksums to GitHub's independent upload metadata."""
    tag = "v" + version
    if release["tag_name"] != tag or release["draft"] or release["prerelease"]:
        raise ValueError("Expected a published stable release for this version.")
    expected = {}
    prefix = f"PrintCam-Station-{version}-"
    for line in sums.decode("ascii").splitlines():
        checksum, name = line.split()
        if (
            name in expected
            or not name.startswith(prefix)
            or not re.fullmatch(r"[a-zA-Z0-9._-]+", name)
            or not re.fullmatch(r"[0-9a-f]{64}", checksum)
        ):
            raise ValueError("Unexpected checksum entry")
        expected[name] = checksum
    if len(expected) != 16:
        raise ValueError("Expected all 16 desktop packages")
    expected["SHA256SUMS.txt"] = hashlib.sha256(sums).hexdigest()
    files = {}
    for asset in release["assets"]:
        name = asset["name"]
        if (
            name not in expected
            or asset["browser_download_url"] != f"{REPO}/releases/download/{tag}/{name}"
            or asset["state"] != "uploaded"
            or asset["digest"] != "sha256:" + expected[name]
            or type(asset["size"]) is not int
            or asset["size"] <= 0
        ):
            raise ValueError("Release asset or digest mismatch")
        sha = expected.pop(name)
        if name != "SHA256SUMS.txt":
            files[name] = {"bytes": asset["size"], "sha256": sha}
    if expected:
        raise ValueError("Incomplete set of published assets")
    return {"version": version, "files": dict(sorted(files.items()))}


def main():
    owner = REPO.removeprefix("https://github.com/")
    release = json.loads(read_public(f"https://api.github.com/repos/{owner}/releases/tags/v{__version__}"))
    sums = read_public(f"{REPO}/releases/download/v{__version__}/SHA256SUMS.txt")
    data = manifest(release, sums, __version__)
    (ROOT / "docs" / "downloads.json").write_text(
        json.dumps(data, indent=2) + "\n", encoding="ascii", newline="\n"
    )
    print(f"Recorded {len(data['files'])} checked packages for {__version__}")


if __name__ == "__main__":
    main()
