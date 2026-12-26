"""Offline nearest-neighbour model search and opt-in public profile retrieval.

Lookup produces small, typed facts only. It has no reference to a printer,
credentials, the local HTTP client or the monitor. No downloaded settings run.
"""

import json
import math
import os
import queue
import re
import tempfile
import threading
import time
from collections import Counter
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from urllib.parse import quote

import requests

from .catalog import ADAPTERS, PROFILES

BASE = "https://raw.githubusercontent.com/"
UPSTREAM = "OrcaSlicer/OrcaSlicer"
STATION = "postmanpat-303/printcam-station"
INDEX = STATION + "/main/docs/printers.json"
PROFILES_DIR = UPSTREAM + "/main/resources/profiles/"
TTL = 7 * 86400
LIMIT = 750_000
# Public OrcaSlicer vendor filenames. Query text is never interpolated into a URL.
VENDORS = [
    "Afinia",
    "Anker",
    "Anycubic",
    "Artillery",
    "BBL",
    "BIQU",
    "BenFab",
    "Blocks",
    "CONSTRUCT3D",
    "Chuanying",
    "Co Print",
    "CoLiDo",
    "Comgrow",
    "Creality",
    "Cubicon",
    "DeltaMaker",
    "Dremel",
    "Elegoo",
    "Eryone",
    "FELIX Printers",
    "FLSun",
    "Flashforge",
    "FlyingBear",
    "Folgertech",
    "Geeetech",
    "Ginger Additive",
    "Goofoo",
    "IdeaFormer",
    "InfiMech",
    "Kingroon",
    "LH",
    "LONGER",
    "Lulzbot",
    "M3D",
    "MagicMaker",
    "Mellow",
    "Meltingplot",
    "Namma",
    "OpenEYE",
    "OrcaArena",
    "Peopoly",
    "Phrozen",
    "Positron3D",
    "Pragostroj",
    "Printcepts",
    "Prusa",
    "Qidi",
    "RH3D",
    "Raise3D",
    "Ratrig",
    "RolohaunDesign",
    "SecKit",
    "SeeMeCNC",
    "Snapmaker",
    "Sovol",
    "Tiertime",
    "Tronxy",
    "TwoTrees",
    "UltiMaker",
    "Vivedino",
    "Volumic",
    "Voron",
    "Voxelab",
    "Vzbot",
    "WEMAKE3D",
    "Wanhao France",
    "Wanhao",
    "WonderMaker",
    "Z-Bolt",
    "iQ",
    "re3D",
]

ALIASES = {
    "bambulab": "BBL",
    "bambu": "BBL",
    "kobra": "Anycubic",
    "ender": "Creality",
    "neptune": "Elegoo",
    "centauri": "Elegoo",
    "saturn": "Elegoo",
    "mars": "Elegoo",
    "adventurer": "Flashforge",
    "originalprusa": "Prusa",
    "ankermake": "Anker",
}
BRANDS = {**{re.sub("[^a-z0-9]", "", vendor.lower()): vendor for vendor in VENDORS}, **ALIASES}
FAMILIES = sorted(BRANDS, key=len, reverse=True)


def norm(value):
    return re.sub("[^a-z0-9+]", "", value.casefold().replace("plus", "+"))


def manufacturer(query):
    name = norm(query)
    return next((BRANDS[v] for v in FAMILIES if name.startswith(v)), None)


def valid_name(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_ .()+-]{0,87}", value))


def valid_query(value):
    """Network addresses belong to local setup, never to the profile worker."""
    return (
        valid_name(value)
        and len(norm(value)) >= 2
        and not value.rstrip(".").casefold().endswith(".local")
        and not re.search(r"(?<!\d)(?:\d{1,3}\.){3}\d{1,3}(?!\d)", value)
    )


def sliced_model(value, library):
    """Recognise only a model field. Never search for a job or a preset name."""
    if (
        not valid_query(value)
        or len(value) > 64
        or value.casefold().endswith(
            (".gcode", ".gc", ".gco", ".3mf", ".bgcode", ".stl", ".gz", ".ini", ".json")
        )
    ):
        return ""
    known = library.known(value)
    if known:
        return known.name
    if manufacturer(value) and re.search(r"\d", value):
        return value
    return ""


def safe_path(path):
    if not isinstance(path, str) or not path.startswith("machine/") or not path.endswith(".json"):
        return False
    return valid_name(path[8:-5]) and ".." not in path


def features(name):
    """Trigrams retain family spelling. Numeric tokens distinguish model variants."""
    name = "^" + norm(name) + "$"
    return {name[i : i + k] for k in (2, 3) for i in range(len(name) - k + 1)} | {
        "#" + n for n in re.findall("[0-9]+", name)
    }


class Neighbours:
    """A local k-nearest-neighbours search trained on the available model names."""

    def __init__(self, names):
        self.features = {name: features(name) for name in names}
        count = Counter(f for fs in self.features.values() for f in fs)
        self.weights = {
            f: (1 + math.log((1 + len(self.features)) / (1 + n))) ** 2 for f, n in count.items()
        }

    def near(self, query, limit=4):
        if len(norm(query)) < 2:
            return []
        q = features(query)

        def size(fs):
            return sum(self.weights.get(f, 6) for f in fs)

        length = size(q)
        scores = []
        for name, fs in self.features.items():
            shared = size(fs & q)
            if not shared:
                continue
            score = shared / math.sqrt(length * size(fs))
            if norm(query) in norm(name):
                score += 0.18
            if score >= 0.26:
                scores.append((-round(score, 6), name))
        return [s for _, s in sorted(scores)[:limit]]


@dataclass(frozen=True)
class Facts:
    name: str
    source: str
    volume: str = ""
    nozzles: str = ""
    flavor: str = ""
    camera: str = ""
    adapter: str = ""
    vendor: str = ""
    path: str = ""

    @property
    def url(self):
        if self.source == "Built in":
            return PROFILES[self.name].source
        if self.source == "OrcaSlicer" and self.vendor in VENDORS and safe_path(self.path):
            return f"https://github.com/{UPSTREAM}/blob/main/resources/profiles/{quote(self.vendor)}/{quote(self.path)}"
        return f"https://github.com/{STATION}/blob/main/docs/printers.json"

    def valid(self):
        return (
            valid_name(self.name)
            and self.source in {"OrcaSlicer", "PrintCam"}
            and all(
                isinstance(s, str) and len(s) <= 140 and s.isprintable()
                for s in (self.volume, self.nozzles, self.flavor, self.camera)
            )
            and self.adapter in {"", *ADAPTERS}
            and (self.source == "PrintCam" or (self.vendor in VENDORS and safe_path(self.path)))
        )

    @property
    def description(self):
        return "  ·  ".join(filter(None, [self.volume, self.nozzles, self.flavor, self.camera]))


@dataclass(frozen=True)
class Result:
    facts: Facts | None
    suggestions: tuple = ()
    note: str = ""


def builtins():
    return {
        p.title: Facts(p.title, "Built in", volume=p.size, camera=p.camera, adapter=p.adapter)
        for p in PROFILES.values()
        if p.brand
    }


def exact(query, names):
    clean = norm(query)
    if not clean:
        return None
    direct = [title for title in names if norm(title) == clean]
    if len(direct) == 1:
        return direct[0]
    # Accept an unambiguous shortened name, never a partial number or suffix.
    matches = [
        title
        for title in names
        if norm(title.split(" ", 1)[-1]) == clean
        or (title.lower().startswith("bambu lab ") and norm(title[10:]) == clean)
    ]
    if len(clean) >= 3 and (re.search(r"\d", clean) or len(clean) >= 5) and len(matches) == 1:
        return matches[0]
    return None


def catalog(rows):
    if not isinstance(rows, list) or len(rows) > 2000:
        raise ValueError()
    found = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        brand = row.get("brand")
        model = row.get("model")
        if not valid_name(brand) or not valid_name(model):
            continue
        volume = row.get("volume")
        if (
            not isinstance(volume, list)
            or len(volume) != 3
            or not all(type(v) in (float, int) and 0 < v < 10000 for v in volume)
        ):
            continue
        entry = Facts(
            brand + " " + model,
            "PrintCam",
            " × ".join(str(v) for v in volume) + " mm",
            camera=row.get("camera", ""),
            adapter=row.get("adapter", ""),
        )
        if (
            not isinstance(entry.adapter, str)
            or not entry.valid()
            or entry.adapter in {"mirror", "identify"}
        ):
            continue
        found[norm(entry.name)] = entry
        if isinstance(row.get("codes"), list):
            for code in row["codes"][:12]:
                if valid_name(code) and len(code) < 25:
                    found[norm(brand + " " + code)] = entry
    return found


def public_json(path, allowed):
    """Use only the two fixed repositories. Never follow URLs from a profile."""
    if not allowed():
        raise InterruptedError()
    if path != INDEX:
        if not path.startswith(PROFILES_DIR):
            raise ValueError()
        name = path[len(PROFILES_DIR) :]
        folder, sep, filename = name.partition("/")
        if not (
            (not sep and name.endswith(".json") and name[:-5] in VENDORS)
            or (sep and folder in VENDORS and safe_path(filename))
        ):
            raise ValueError()
    with requests.Session() as session:
        session.trust_env = False
        with session.get(
            BASE + quote(path),
            timeout=(3, 5),
            allow_redirects=False,
            stream=True,
            headers={"Accept-Encoding": "identity", "User-Agent": "PrintCam-Station"},
        ) as r:
            if r.status_code != 200 or r.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise ValueError()
            payload = bytearray()
            start = time.monotonic()
            for chunk in r.iter_content(16384):
                if not allowed():
                    raise InterruptedError()
                if len(payload) + len(chunk) > LIMIT or time.monotonic() - start > 10:
                    raise ValueError()
                payload.extend(chunk)
            return json.loads(payload.decode("utf-8-sig"))


def dimensions(values):
    points = values.get("printable_area")
    if not isinstance(points, list) or not 3 <= len(points) <= 256:
        return ""

    def num(value):
        if not re.fullmatch(r"-?\d{1,5}(?:\.\d{1,9})?", str(value)):
            raise ValueError()
        return float(value)

    try:
        xy = [tuple(map(num, p.split("x"))) for p in points]
        xs, ys = zip(*xy, strict=True)
        spans = max(xs) - min(xs), max(ys) - min(ys), num(values.get("printable_height"))
    except (AttributeError, TypeError, ValueError):
        return ""
    if not all(0 < n < 10000 for n in spans):
        return ""
    return " × ".join(f"{n:g}" for n in spans) + " mm (profile)"


def extract_machine(vendor, title, model_path, model, machines, get):
    if not isinstance(model, dict) or model.get("type") != "machine_model" or model.get("name") != title:
        raise ValueError()
    raw = model.get("nozzle_diameter", "")
    diameters = sorted(
        {n for n in str(raw)[:240].split(";") if re.fullmatch(r"[0-2](?:\.\d{1,2})?", n) and float(n) > 0}
    )
    nozzles = ", ".join(diameters) + " mm nozzles" if diameters else ""
    basic = Facts(title, "OrcaSlicer", nozzles=nozzles, vendor=vendor, path=model_path)
    # Machine profiles may include G-code. Read dimensions and flavour only.
    presets = [
        item
        for item in machines
        if isinstance(item, dict)
        and safe_path(item.get("sub_path"))
        and isinstance(item.get("name"), str)
        and re.fullmatch(re.escape(title) + r"\s+\(?[0-2]\.\d{1,2}\s+nozzle\)?", item["name"], re.I)
    ]
    if not presets:
        return basic
    preset = min(presets, key=lambda item: "0.4 nozzle" not in item["name"].lower())
    try:
        values = get(PROFILES_DIR + vendor + "/" + preset["sub_path"])
    except (ValueError, requests.RequestException):
        return basic
    if (
        not isinstance(values, dict)
        or values.get("type") != "machine"
        or values.get("printer_model") != title
    ):
        return basic
    # Inheritance is common. Resolve at most three parents by name through the
    # same vendor manifest. Keep only the three fields we can actually use.
    seen = {preset["name"]}
    fields = {"printable_area", "printable_height", "gcode_flavor"}
    resolved = {key: values[key] for key in fields if key in values}
    for _ in range(3):
        parent = values.get("inherits")
        if not valid_name(parent) or parent in seen or len(resolved) == 3:
            break
        seen.add(parent)
        path = next(
            (
                item.get("sub_path")
                for item in machines
                if isinstance(item, dict) and item.get("name") == parent
            ),
            None,
        )
        if not safe_path(path):
            break
        try:
            values = get(PROFILES_DIR + vendor + "/" + path)
        except (ValueError, requests.RequestException):
            break
        if not isinstance(values, dict) or values.get("type") != "machine" or values.get("name") != parent:
            break
        for key in fields.intersection(values):
            resolved.setdefault(key, values[key])
    flavor = resolved.get("gcode_flavor")
    if not valid_name(flavor) or len(flavor) > 34:
        flavor = ""
    return replace(
        basic,
        path=preset["sub_path"],
        volume=dimensions(resolved),
        flavor=flavor.replace("klipper", "Klipper")
        .replace("marlin2", "Marlin 2")
        .replace("marlin", "Marlin")
        + " G-code"
        if flavor
        else "",
    )


def remote_models(vendor, idx):
    if not isinstance(idx, dict):
        raise ValueError()
    items = idx.get("machine_model_list")
    if not isinstance(items, list) or len(items) > 600:
        raise ValueError()
    return {
        item["name"]: item["sub_path"]
        for item in items
        if isinstance(item, dict) and valid_name(item.get("name")) and safe_path(item.get("sub_path"))
    }


FAIL = (requests.RequestException, ValueError, TypeError, KeyError, OSError, AttributeError, RecursionError)


class Library:
    """The worker stores only an exact model's display facts, never raw profile files."""

    def __init__(self, folder=None, reader=public_json):
        self.database = builtins()
        self.reader = reader
        self.responses = {}
        self.cache = {}
        self.path = Path(folder) / "model-facts.json" if folder else None
        self.cache_lock = threading.Lock()
        if self.path:
            try:
                if self.path.stat().st_size > 500_000:
                    return
                rows = json.loads(self.path.read_text(encoding="utf-8"))
                for item in rows[:250]:
                    record = Facts(**item["facts"])
                    stamp = float(item["time"])
                    if record.valid() and 0 < stamp <= time.time() + 60:
                        self.cache[norm(record.name)] = (stamp, record)
            except FAIL:
                return

    def remember(self, facts):
        if not facts.valid():
            return
        with self.cache_lock:
            self.cache[norm(facts.name)] = (time.time(), facts)
            latest = sorted(self.cache.items(), key=lambda item: item[1][0], reverse=True)[:250]
            self.cache = dict(latest)
            if not self.path:
                return
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with tempfile.NamedTemporaryFile(
                    "w", encoding="utf-8", dir=self.path.parent, delete=False
                ) as out:
                    json.dump([{"facts": asdict(fact), "time": stamp} for _, (stamp, fact) in latest], out)
                os.replace(out.name, self.path)
            except OSError:
                return

    def known(self, query):
        title = exact(query, self.database)
        if title:
            return self.database[title]
        return self.cache.get(norm(query), (0, None))[1]

    def search(self, query, allowed, refresh=False):
        if not valid_query(query):
            return Result(None, note="Enter a manufacturer and model, for example Creality K1.")
        found = self.known(query)
        previous = self.cache.get(norm(query))
        if (
            not refresh
            and found
            and (found.source == "Built in" or (previous and time.time() - previous[0] < TTL))
        ):
            return Result(
                found, note="Included profile" if found.source == "Built in" else "Saved model details"
            )
        names = dict(self.database)
        names.update({data.name: data for _, data in tuple(self.cache.values())})

        def nearby(note):
            return Result(found, tuple(Neighbours(names).near(query)), note)

        if not allowed():
            return nearby("Offline results. Enable online lookups in Discovery to check public profiles.")

        def get(path):
            if not allowed():
                raise InterruptedError()
            saved = self.responses.get(path)
            if not refresh and saved and time.monotonic() - saved[0] < 3600:
                return saved[1]
            data = self.reader(path, allowed)
            if not allowed():
                raise InterruptedError()
            # Cache only the public name indexes. Never retain full machine files.
            if path == INDEX or "/machine/" not in path:
                if len(self.responses) >= 16:
                    self.responses.pop(next(iter(self.responses)))
                self.responses[path] = (time.monotonic(), data)
            return data

        failed = False
        try:
            available = catalog(get(INDEX))
            names.update({row.name: row for row in available.values()})
            if norm(query) in available:
                record = available[norm(query)]
                self.remember(record)
                return Result(record, note="Exact match in the public PrintCam catalogue")
        except FAIL:
            failed = True
        vendor = manufacturer(query)
        if vendor:
            try:
                idx = get(PROFILES_DIR + vendor + ".json")
                models = remote_models(vendor, idx)
                names.update(dict.fromkeys(models))
                match = exact(query, models)
                # Bambu announcements contain model codes. Only fetch new public
                # entries from the vendor index, never use an announced code in a URL.
                if not match and vendor == "BBL" and re.fullmatch(r"Bambu Lab [A-Za-z0-9_-]{2,18}", query):
                    new = [model for model in models if model not in self.database]
                    for model_name in new[-4:]:
                        check = get(PROFILES_DIR + vendor + "/" + models[model_name])
                        if (
                            isinstance(check, dict)
                            and str(check.get("model_id", "")).upper() == query.split()[-1].upper()
                        ):
                            match = model_name
                            break
                if match:
                    path = models[match]
                    model = get(PROFILES_DIR + vendor + "/" + path)
                    record = extract_machine(
                        vendor, match, path, model, idx.get("machine_list", [])[:2000], get
                    )
                    if allowed() and record.valid():
                        self.remember(record)
                        return Result(
                            record, note="Exact slicer profile. Network support is a separate check."
                        )
            except FAIL:
                failed = True
        if failed:
            return nearby("One or more sources were unavailable. Local matches are still available.")
        return nearby("No exact profile found. Check the names below or connect by IP.")


class Assistant:
    """Serial, cancellable lookups with an explicit consent boundary and no printer access."""

    def __init__(self, library, online=False):
        self.library = library
        self.online = online is True
        self.generation = 0
        self.results = {}
        self.pending = set()
        self.completed = queue.SimpleQueue()
        self.work = queue.Queue(maxsize=32)
        self.worker = None

    def consent(self, enabled):
        self.generation += 1
        self.online = enabled is True
        self.results.clear()
        self.pending.clear()
        self.work = queue.Queue(maxsize=32)
        self.worker = None

    def request(self, query, refresh=False):
        query = query.strip()
        if query in self.pending or (not refresh and query in self.results):
            return
        if not valid_query(query):
            self.results[query] = Result(
                None, note="Enter a model name. Use Connect by IP for local addresses."
            )
            return
        if not self.online:
            self.results[query] = self.library.search(query, lambda: False)
            return
        self.results.pop(query, None)
        try:
            self.work.put_nowait((query, refresh))
        except queue.Full:
            self.results[query] = Result(None, note="Other profiles are still loading. Try again shortly.")
            return
        self.pending.add(query)
        if not self.worker or not self.worker.is_alive():
            self.worker = threading.Thread(
                target=self.run,
                args=(self.generation, self.work),
                daemon=True,
                name="Public printer profiles",
            )
            self.worker.start()

    def run(self, generation, work):
        def allowed():
            return self.online and generation == self.generation

        while allowed():
            try:
                q, refresh = work.get(timeout=1)
            except queue.Empty:
                continue
            if not allowed():
                return
            try:
                result = self.library.search(q, allowed, refresh)
            except Exception:
                result = Result(None, note="Profile unavailable. Connect by IP or try again later.")
            if allowed():
                self.completed.put((generation, q, result))

    def drain(self):
        completed = []
        while not self.completed.empty():
            gen, q, result = self.completed.get()
            if gen == self.generation:
                self.results[q] = result
                self.pending.discard(q)
                completed.append(q)
        return completed
