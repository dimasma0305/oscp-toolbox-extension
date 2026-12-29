"""Bounded PE/CLR resource inspection; never loads or executes an assembly.

Layout: Microsoft PE format and IMAGE_COR20_HEADER in dotnet/runtime corhdr.h.
Only embedded-resource bytes are changed, with no section/header relocation.
"""
import struct


def managed_resources(data):
    def get(fmt, offset):
        size = struct.calcsize(fmt)
        if offset < 0 or offset + size > len(data):
            raise ValueError("Truncated PE structure")
        return struct.unpack_from(fmt, data, offset)

    if data[:2] != b"MZ":
        raise ValueError("Not a PE file")
    pe, = get("<I", 0x3C)
    if data[pe:pe + 4] != b"PE\0\0":
        raise ValueError("Invalid PE signature")
    sections, = get("<H", pe + 6)
    optional_size, = get("<H", pe + 20)
    optional = pe + 24
    magic, = get("<H", optional)
    directory = {0x10B: 96, 0x20B: 112}.get(magic)
    if directory is None or optional_size < directory + 15 * 8:
        raise ValueError("No CLR data directory")

    def rva_to_file(rva, size):
        for i in range(sections):
            header = optional + optional_size + 40 * i
            virtual_size, virtual, raw_size, raw = get("<IIII", header + 8)
            if virtual <= rva and rva + size <= virtual + raw_size:
                offset = raw + rva - virtual
                if offset + size <= len(data):
                    return offset
        raise ValueError("Resource RVA is outside file-backed sections")

    cli_rva, cli_size = get("<II", optional + directory + 14 * 8)
    if cli_size < 32:
        raise ValueError("Truncated CLR header")
    cli = rva_to_file(cli_rva, cli_size)
    resource_rva, resource_size = get("<II", cli + 24)
    if not resource_size:
        return []
    base = rva_to_file(resource_rva, resource_size)
    out, cursor = [], 0
    while cursor + 4 <= resource_size:
        length, = get("<I", base + cursor)
        if not length and not any(data[base + cursor:base + resource_size]):
            break
        start = base + cursor + 4
        if length > resource_size - cursor - 4:
            raise ValueError("Embedded resource length exceeds CLR resources")
        out.append((start, data[start:start + length]))
        cursor += 4 + length
    if any(data[base + cursor:base + resource_size]):
        raise ValueError("Unparsed nonzero resource data")
    return out


def winpeas_regex_compatibility(data):
    candidates = [(offset, body) for offset, body in managed_resources(data)
                  if b"regular_expresions:" in body[:1024]]
    if len(candidates) != 1:
        raise ValueError("Expected exactly one embedded regex YAML resource")
    offset, body = candidates[0]
    count = body.count(b"(?P<")
    if not count:
        return data, {"transform": "none", "python_named_groups": 0}
    # Do not invalidate a publisher's Authenticode or CLR strong-name signature.
    pe, = struct.unpack_from("<I", data, 0x3c)
    optional = pe + 24
    magic, = struct.unpack_from("<H", data, optional)
    directory = 96 if magic == 0x10b else 112
    if any(struct.unpack_from("<II", data, optional + directory + 4 * 8)):
        raise ValueError("Signed winPEAS needs an upstream fix; resource transform refused")
    # CLR strong-name flags are found in the validated CLI header's section.
    cli_rva, = struct.unpack_from("<I", data, optional + directory + 14 * 8)
    sections, = struct.unpack_from("<H", data, pe + 6)
    optional_size, = struct.unpack_from("<H", data, pe + 20)
    for i in range(sections):
        _, virtual, raw_size, raw = struct.unpack_from("<IIII", data, optional + optional_size + 40 * i + 8)
        if virtual <= cli_rva and cli_rva + 40 <= virtual + raw_size:
            cli = raw + cli_rva - virtual
            flags, = struct.unpack_from("<I", data, cli + 16)
            strong_name = struct.unpack_from("<II", data, cli + 32)
            if flags & 8 or any(strong_name):
                raise ValueError("Strong-named winPEAS needs an upstream fix; transform refused")
            break
    fixed = body.replace(b"(?P<", b"(?<")
    # Trailing YAML whitespace preserves the allocated managed-resource length.
    fixed += b" " * (len(body) - len(fixed))
    patched = data[:offset] + fixed + data[offset + len(body):]
    assert len(patched) == len(data)
    return patched, {"transform": "dotnet-named-groups-v1", "python_named_groups": count,
                     "resource_offset": offset, "resource_bytes": len(body)}
