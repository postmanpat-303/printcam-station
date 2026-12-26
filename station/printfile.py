"""Read bounded, local print files without extracting an archive or interpreting its XML.

OrcaSlicer and Bambu Studio store each sliced plate as plain G-code inside
the project. Select a single member by its plate number. Nothing else in the
archive is opened, including images, projects, links or slicer configuration.
"""

import gzip
import io
import re
import stat
import zipfile
import zlib
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

PLAIN = (".gcode", ".gco", ".gc")
EXTENSIONS = (*PLAIN, ".3mf", ".bgcode", *(ext + ".gz" for ext in PLAIN))
MAX_BYTES = 512 * 1024 * 1024
MAX_LINE = 65_536
MAX_MEMBERS = 4096
MAX_PLATES = 128
MAX_DIRECTORY = 2 * 1024 * 1024
PLATE = re.compile(r"Metadata/plate_([1-9]\d{0,3})\.gcode", re.ASCII | re.I)
TEXT_FILE = "Choose local text G-code, G-code.gz, Prusa .bgcode or a sliced .3mf."
SIZE_ERROR = "Choose a non-empty file and plate up to 512 MiB each."


@dataclass(frozen=True)
class Document:
    size: int
    plates: tuple[int, ...] = ()
    selected: int | None = None
    binary: bool = False


def supported(path):
    name = str(path)
    return not name.startswith(("\\\\", "//")) and name.casefold().endswith(EXTENSIONS)


def printer_path(value):
    """Only plain files below a print server's G-code root, never URLs or encoded paths."""
    if not isinstance(value, str) or not 1 <= len(value) <= 512 or not value.lower().endswith(PLAIN):
        return ""
    if not value.isprintable() or any(ch in value for ch in "\\:?#%|<>"):
        return ""
    parts = value.split("/")
    if len(parts) > 24 or any(
        not part or part != part.strip() or part.startswith(".") or part.endswith(".") for part in parts
    ):
        return ""
    return value


class _BoundedZipInput:
    """ZipFile reads the entire central directory in one go. Cap that allocation."""

    def __init__(self, stream, length):
        self.stream = stream
        self.length = length
        self.seek = stream.seek
        self.tell = stream.tell
        self.seekable = stream.seekable

    def read(self, n=-1):
        if (self.length - self.tell() if n < 0 else n) > MAX_DIRECTORY:
            raise ValueError("This project's directory is too large. Export the plate as G-code.")
        return self.stream.read(n)


def _members(archive):
    if len(archive.infolist()) > MAX_MEMBERS:
        raise ValueError("Too many files in this project. Export a single sliced plate.")
    plates = {}
    for entry in archive.infolist():
        match = PLATE.fullmatch(entry.orig_filename)
        if not match or entry.filename != entry.orig_filename:
            continue
        number = int(match[1])
        if number in plates:
            raise ValueError("Duplicate plate number in this project. Export the plate again.")
        if len(plates) >= MAX_PLATES:
            raise ValueError("Too many plates. Export a smaller project or one G-code file.")
        plates[number] = entry
    if not plates:
        raise ValueError(
            "No sliced plates found. Slice in OrcaSlicer or Bambu Studio and export a sliced plate or G-code."
        )
    return plates


def _validate(entry):
    if not 0 < entry.file_size <= MAX_BYTES:
        raise ValueError(SIZE_ERROR)
    if entry.flag_bits & 1 or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise ValueError("This plate uses unsupported compression or encryption. Export plain G-code.")
    if stat.S_ISLNK(entry.external_attr >> 16):
        raise ValueError("Expected an ordinary G-code plate inside this project.")


@contextmanager
def source(path, plate=None):
    if not supported(path) or not Path(path).is_file():
        raise ValueError(TEXT_FILE)
    path = Path(path)
    size = path.stat().st_size
    if not 0 < size <= MAX_BYTES:
        raise ValueError(SIZE_ERROR)
    try:
        with path.open("rb") as file:
            if path.suffix.casefold() == ".3mf":
                with zipfile.ZipFile(_BoundedZipInput(file, size), "r") as archive:
                    members = _members(archive)
                    selected = min(members) if plate is None else plate
                    if selected not in members:
                        raise ValueError("Plate no longer present. Reopen this file to refresh the list.")
                    entry = members[selected]
                    _validate(entry)
                    with archive.open(entry) as raw, io.BufferedReader(raw, 131072) as stream:
                        yield stream, Document(entry.file_size, tuple(sorted(members)), selected)
            elif plate is not None:
                raise ValueError("Choose a sliced .3mf to select a plate.")
            elif path.suffix.casefold() == ".gz":
                # ISIZE provides a progress hint only. The reader always counts
                # actual expanded bytes, including concatenated gzip members.
                if size < 18:
                    raise ValueError("Incomplete gzip file.")
                file.seek(-4, 2)
                hint = int.from_bytes(file.read(4), "little")
                file.seek(0)
                with (
                    gzip.GzipFile(fileobj=file, mode="rb") as raw,
                    io.BufferedReader(raw, 131072) as stream,
                ):
                    yield stream, Document(max(1, min(hint, MAX_BYTES)))
            else:
                yield file, Document(size, binary=path.suffix.casefold() == ".bgcode")
    except (
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        gzip.BadGzipFile,
        zlib.error,
        EOFError,
        NotImplementedError,
    ) as ex:
        raise ValueError(
            "This print archive is incomplete or unreadable. Export a new sliced file."
        ) from ex


def lines(stream, info, cancelled, progress):
    if info.binary:
        from .bgcode import binary_lines

        yield from binary_lines(stream, info.size, cancelled, progress, MAX_BYTES, MAX_LINE)
        return
    if stream.peek(4)[:4] in (b"GCDE", b"PK\x03\x04"):
        raise ValueError("Binary or nested data in a text slice. " + TEXT_FILE)
    count = 0
    last = -1
    while raw := stream.readline(MAX_LINE + 1):
        count += len(raw)
        if len(raw) > MAX_LINE or b"\x00" in raw or count > MAX_BYTES:
            raise ValueError("Binary or oversized G-code. " + TEXT_FILE)
        if cancelled():
            raise InterruptedError()
        if progress and count % 65536 < len(raw):
            current = min(99, round(100 * count / info.size))
            if current > last:
                progress(current)
                last = current
        yield count, raw.decode("utf-8", "replace").lstrip("\ufeff \t")
    if info.selected is not None and count != info.size:
        raise ValueError("This plate is incomplete. Export it again.")
