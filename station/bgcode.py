"""Read local Prusa binary G-code v1, one validated block at a time.

Format reference: https://github.com/prusa3d/libbgcode/blob/main/doc/specifications.md
Thumbnails are skipped. Metadata only becomes comments in the passive parser.
No commands are executed, written to disk or sent to a device.
"""

import io
import struct
import zlib

MAX_BLOCK = 4 * 1024 * 1024
MAX_BLOCKS = 65_536
BAD = "Incomplete or invalid binary G-code. Try a new slice or a text G-code export."
LIMIT = "This binary slice exceeds the preview limits. Try a plain G-code export."
UNKNOWN = "Unsupported binary G-code format. Export version 1 or a text G-code file."
TABLES = (b"0123456789. \nGX", b"0123456789.E\nGX")


def exact(stream, count):
    data = stream.read(count)
    if len(data) != count:
        raise ValueError(BAD)
    return data


def heatshrink(data, size, window, stop):
    """Expand MSB-first literals or a distance / length pair. The initial window is zero."""
    result = bytearray()
    bits = pending = 0
    distance_mask = (1 << window) - 1
    for i, octet in enumerate(data):
        if not i % 16384 and stop():
            raise InterruptedError()
        bits = bits << 8 | octet
        pending += 8
        # The shortest token is nine bits, so at most one finishes per input byte.
        if pending < 9:
            continue
        if bits >> (pending - 1):
            pending -= 9
            result.append((bits >> pending) & 255)
        elif pending >= 5 + window:
            pending -= 5 + window
            pair = bits >> pending
            back = 1 + ((pair >> 4) & distance_mask)
            length = 1 + (pair & 15)
            if back > len(result):
                zeros = min(length, back - len(result))
                result.extend(bytes(zeros))
                length -= zeros
            if length:
                start = len(result) - back
                if length <= back:
                    result.extend(result[start : start + length])
                else:
                    # Overlap repeats bytes that have just been produced.
                    result.extend((result[start:] * ((length + back - 1) // back))[:length])
        else:
            continue
        if len(result) > size:
            raise ValueError(BAD)
        bits &= (1 << pending) - 1
    if pending > 7 or bits or len(result) != size:
        raise ValueError(BAD)
    return result


def expand(codec, data, size, stop):
    if codec == 0:
        return data
    if codec in (2, 3):
        return heatshrink(data, size, 9 + codec, stop)
    if codec != 1:
        raise ValueError(UNKNOWN)
    try:
        reader = zlib.decompressobj()
        block = reader.decompress(data, size + 1)
    except zlib.error as exc:
        raise ValueError(BAD) from exc
    if len(block) != size or not reader.eof or reader.unused_data or reader.unconsumed_tail:
        raise ValueError(BAD)
    return block


def meatpack(data, stop):
    """Decode low nibble first. Nibble 15 takes its character from the following bytes."""
    result = bytearray()
    table = TABLES[0]
    packed = False
    length = len(data)
    pos = 0
    check = 0
    while pos < length:
        if pos >= check:
            if stop():
                raise InterruptedError()
            check = pos + 16384
        token = data[pos]
        pos += 1
        if token == 255 and pos < length and data[pos] == 255:
            if pos + 1 >= length:
                raise ValueError(BAD)
            cmd = data[pos + 1]
            pos += 2
            if cmd in (249, 250, 251):
                packed = cmd == 251
            elif cmd in (246, 247):
                table = TABLES[cmd - 246]
            elif cmd != 248:
                raise ValueError(UNKNOWN)
        elif packed:
            for index in (token & 15, token >> 4):
                if index == 15:
                    if pos >= length:
                        raise ValueError(BAD)
                    c = data[pos]
                    pos += 1
                else:
                    c = table[index]
                result.append(c)
                if c == 10:
                    break
        else:
            result.append(token)
    return result


def blocks(stream, file_size, stop, limit):
    magic, version, crc = struct.unpack("<4sIH", exact(stream, 10))
    if magic != b"GCDE" or version != 1 or crc not in (0, 1):
        raise ValueError(UNKNOWN)
    total = 0
    has_code = False
    for _ in range(MAX_BLOCKS):
        if stop():
            raise InterruptedError()
        header = exact(stream, 8)
        kind, codec, size = struct.unpack("<HHI", header)
        if kind > 5 or codec > 3 or (has_code and kind != 1):
            raise ValueError(UNKNOWN)
        stored = size
        if codec:
            header += exact(stream, 4)
            stored = int.from_bytes(header[-4:], "little")
        total += size
        if total > limit or max(stored, size) > MAX_BLOCK:
            raise ValueError(LIMIT)
        params = exact(stream, 6 if kind == 5 else 2)
        data = exact(stream, stored)
        if crc:
            check = zlib.crc32(data, zlib.crc32(header + params))
            if int.from_bytes(exact(stream, 4), "little") != check:
                raise ValueError("Binary G-code checksum mismatch. Export this file again.")
        if kind != 5:
            encoding = int.from_bytes(params, "little")
            if encoding > (2 if kind == 1 else 0):
                raise ValueError(UNKNOWN)
            decoded = expand(codec, data, size, stop)
            if kind == 1:
                has_code = True
                if encoding:
                    decoded = meatpack(decoded, stop)
            if b"\x00" in decoded:
                raise ValueError(BAD)
            yield kind, decoded
        if stream.tell() == file_size:
            if not has_code:
                raise ValueError(BAD)
            return
    raise ValueError(LIMIT)


def binary_lines(stream, size, stop, progress, limit, max_line):
    """Report progress in file bytes. Apply a second budget to unpacked text."""
    count = 0
    tail = b""
    last = -1
    for kind, decoded in blocks(stream, size, stop, limit):
        count += len(decoded)
        if count > limit:
            raise ValueError(LIMIT)
        position = stream.tell()
        if progress:
            percent = min(99, round(100 * position / size))
            if percent > last:
                progress(percent)
                last = percent
        lines = io.BytesIO(tail + decoded if tail else decoded)
        tail = b""
        while raw := lines.readline(max_line + 1):
            if len(raw) > max_line:
                raise ValueError(LIMIT)
            if stop():
                raise InterruptedError()
            if kind == 1 and not raw.endswith(b"\n"):
                tail = raw
                break
            text = raw.decode("utf-8", "replace").lstrip("\ufeff \t")
            if kind != 1:
                key, sep, value = text.partition("=")
                if not sep or len(text) > 1020:
                    continue
                text = "; generated by " + value if key.strip().lower() == "producer" else "; " + text
            yield position, text
    if tail:
        yield size, tail.decode("utf-8", "replace").lstrip("\ufeff \t")
