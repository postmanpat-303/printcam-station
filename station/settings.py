"""Versioned non-secret settings and explicit native credential stores."""

import contextlib
import json
import os
import sys
import tempfile
from dataclasses import asdict, replace
from pathlib import Path

from .alerts import AlertOptions
from .catalog import ADAPTERS, PROFILES
from .devices import PAGE_INTERVALS, Device, Wall, same_endpoint, token, validate_pin

SERVICE = "org.printcamstation.desktop"


def data_dir():
    if sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"]) / "PrintCamStation"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "PrintCamStation"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "printcam-station"


def backend():
    # Only use a known OS vault. Avoid keyring's plaintext and third-party fallbacks.
    if sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring

        return WinVaultKeyring()
    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring

        return Keyring()
    from keyring.backends.SecretService import Keyring

    return Keyring()


def vault_id(d):
    target = [*d.service, d.model, d.serial]
    if d.prusa_user:
        target.extend(["digest", d.prusa_user])
    return token(d.uid, json.dumps(target))


class Vault:
    def __init__(self, provider=backend):
        self.provider = provider
        self.session = {}

    def get(self, d):
        k = vault_id(d)
        if k not in self.session and d.saved:
            try:
                self.session[k] = self.provider().get_password(SERVICE, k) or ""
            except Exception:
                return ""
        return self.session.get(k, "")

    def keep(self, d, secret, persist):
        k = vault_id(d)
        self.session[k] = secret
        if persist and secret:
            try:
                self.provider().set_password(SERVICE, k, secret)
                return replace(d, saved=True)
            except Exception:
                pass
        return replace(d, saved=False)

    def remove(self, d, clear_session=True):
        k = vault_id(d)
        if clear_session:
            self.session.pop(k, None)
        if d.saved:
            try:
                provider = self.provider()
                if provider.get_password(SERVICE, k) is not None:
                    provider.delete_password(SERVICE, k)
            except Exception:
                return False
        return True


def _legacy_secret(blob):
    # Preview builds used Windows DPAPI for the signed-in user.
    import base64
    import ctypes as c

    class Blob(c.Structure):
        _fields_ = [("size", c.c_uint32), ("data", c.c_void_p)]

    data = base64.b64decode(blob, validate=True)
    buf = c.create_string_buffer(data)
    original = Blob(len(data), c.cast(buf, c.c_void_p))
    out = Blob()
    if not c.windll.crypt32.CryptUnprotectData(c.byref(original), None, None, None, None, 1, c.byref(out)):
        return ""
    try:
        return c.string_at(out.data, out.size).decode("utf8")
    finally:
        c.windll.kernel32.LocalFree(c.c_void_p(out.data))


class Store:
    def __init__(self, folder=None, vault=None):
        self.folder = Path(folder) if folder else data_dir()
        self.path = self.folder / "station-v2.json"
        self.previous = self.folder / "station-v1.json"
        self.vault = vault or Vault()
        self.warning = ""
        self.readonly = False

    def load(self):
        try:
            path = self.path if self.path.exists() else self.previous
            if not path.exists():
                if sys.platform == "win32" and (self.folder / "devices.json").exists():
                    return self.migrate()
                return Wall()
            if path.stat().st_size > 4_194_304:
                raise ValueError()
            cfg = json.loads(path.read_text(encoding="utf-8-sig"))
            if cfg.get("version") != (2 if path == self.path else 1):
                raise ValueError()
            if not isinstance(cfg.get("devices"), list) or not isinstance(cfg.get("hidden", []), list):
                raise ValueError()
            if any(not isinstance(s, str) or not 1 <= len(s) <= 512 for s in cfg.get("hidden", [])):
                raise ValueError()
            wall = Wall(
                theme=str(cfg.get("theme", "Standard Dark")),
                scan=cfg.get("scan", True) is True,
                hidden=set(cfg.get("hidden", [])),
                lookup=cfg.get("lookup") if type(cfg.get("lookup")) is bool else None,
                alerts=AlertOptions.load(cfg.get("alerts")) if path == self.path else AlertOptions(),
            )
            if cfg.get("capacity") in (4, 6, 9):
                wall.capacity = cfg["capacity"]
            cycle = cfg.get("cycle_seconds")
            if path == self.path and type(cycle) is int and cycle in PAGE_INTERVALS:
                wall.cycle_seconds = cycle
            for row in cfg["devices"]:
                d = Device(**row).validation(windows=sys.platform == "win32")
                if any(old.uid == d.uid for old in wall.devices):
                    raise ValueError()
                wall.set_device(d)
            return wall
        except (ValueError, TypeError, KeyError, OSError, AttributeError, RecursionError):
            self.warning = "Could not read settings. Your file is untouched. Changes are temporary."
            self.readonly = True
            return Wall(scan=False)

    def migrate(self):
        wall = Wall()
        names = {
            "Snapmaker": "Snapmaker U1",
            "P2S": "Bambu Lab P2S",
            "A1 mini": "Bambu Lab A1 mini",
            "Kobra X": "Anycubic Kobra X",
        }
        rows = json.loads((self.folder / "devices.json").read_text(encoding="utf-8-sig"))
        if not isinstance(rows, list):
            raise ValueError()
        skipped = 0
        keys = 0
        for row in rows:
            try:
                model = names[row["kind"]]
                adapter = PROFILES[model].adapter
                ip = (row.get("ip") or "").strip()
                source = (row.get("source") or "").strip()
                if (
                    source
                    and "mirror" in PROFILES[model].choices(True)
                    # The preview saved Studio titles against more than one device.
                    # A project name cannot tell us which printer is now selected.
                    and (not ip or adapter == "kobra")
                ):
                    adapter = "mirror"
                else:
                    source = ""
                d = Device(
                    row["name"], model, ip, adapter, ADAPTERS[adapter].port, source=source
                ).validation(windows=True)
                if any(same_endpoint(d, old) for old in wall.devices):
                    raise ValueError()
            except (TypeError, KeyError, AttributeError, ValueError):
                skipped += 1
                continue
            if adapter.startswith("bambu"):
                old = self.folder / ("pin-" + ip)
                try:
                    fp = old.read_text().strip()
                    d = replace(d, pin=fp) if fp and validate_pin(fp) else replace(d, confirmed=False)
                except FileNotFoundError:
                    pass
                except (OSError, ValueError):
                    d = replace(d, confirmed=False)
                if row.get("key"):
                    with contextlib.suppress(TypeError, ValueError, OSError):
                        d = self.vault.keep(d, _legacy_secret(row["key"]), True)
                    if not d.saved:
                        keys += 1
            wall.set_device(d)
        if self.save(wall):
            self.warning = f"Imported {len(wall.devices)} preview devices. Original settings were kept."
        if skipped:
            self.warning += f" Skipped {skipped} duplicate or incomplete entries."
        if keys:
            self.warning += f" Check access codes on {keys} imported printers."
        return wall

    def save(self, wall):
        if self.readonly:
            return False
        temp = None
        try:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            data = {
                "version": 2,
                "theme": wall.theme,
                "scan": wall.scan,
                "lookup": wall.lookup,
                "alerts": asdict(wall.alerts),
                "capacity": wall.capacity,
                "cycle_seconds": wall.cycle_seconds,
                "hidden": sorted(wall.hidden),
                "devices": [asdict(d) for d in wall.devices],
            }
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.folder, delete=False) as out:
                temp = Path(out.name)
                json.dump(data, out, ensure_ascii=False, indent=2)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temp, self.path)
            return True
        except OSError:
            self.warning = "Settings could not be saved. Check access to your settings folder."
            return False
        finally:
            if temp is not None:
                with contextlib.suppress(OSError):
                    temp.unlink(missing_ok=True)
