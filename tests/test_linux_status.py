#!/usr/bin/env python3
"""Exercise status transitions with a harmless short-lived target script."""

import ctypes
from pathlib import Path
import subprocess
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]


def invoke(library, command, argument=b""):
    chunks = []
    callback_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_int)

    def collect(pointer, length):
        chunks.append(ctypes.string_at(pointer, length).decode(errors="replace"))
        return 0

    callback = callback_type(collect)
    function = getattr(library, command)
    function.argtypes = [ctypes.c_char_p, ctypes.c_uint32, callback_type]
    function.restype = ctypes.c_int
    function(argument or None, len(argument), callback)
    assert len(chunks) == 1, (command, len(chunks))
    return "".join(chunks)


def main():
    with tempfile.TemporaryDirectory(prefix="oscp-tool-status-") as temp:
        work = Path(temp)
        stage = work / "stage"
        stage.mkdir()
        (stage / ".complete").touch()
        (stage / "linpeas.sh").write_text("#!/bin/sh\nsleep 2\necho status-test-done\n")
        source = work / "linux.c"
        source.write_bytes((ROOT / "linux.c").read_bytes().replace(
            b"/tmp/oscp-linux-tools-1.0.1", str(stage).encode()))
        assembly = work / "kit.S"
        assembly.write_text(".section .rodata\n.globl toolkit_start\ntoolkit_start:\n.byte 0\n.globl toolkit_end\ntoolkit_end:\n.section .note.GNU-stack,\"\",@progbits\n")
        binary = work / "linux-test.so"
        subprocess.run(["gcc", "-std=c11", "-fPIC", "-shared", "-DOSCP_SCAN_WAIT_MS=50", "-I", str(ROOT), "-o", str(binary),
                        str(source), str(assembly)], check=True)
        library = ctypes.CDLL(str(binary))
        assert "NOT_STARTED" in invoke(library, "OsCpLinuxStatus", b"oscp-linpeas")
        listing = invoke(library, "OsCpLinuxStatus", b"--all")
        assert all(name in listing for name in ("linpeas", "lse", "pspy", "ligolo-agent"))
        partial = invoke(library, "OsCpLinPEAS")
        assert "Scan still running" in partial and "Log:" in partial, partial
        assert "RUNNING" in invoke(library, "OsCpLinuxStatus", b"oscp-linpeas")
        time.sleep(2.5)
        result = invoke(library, "OsCpLinuxStatus", b"oscp-linpeas")
        assert "FINISHED" in result and "bytes=" in result and "Log:" in result, result
        assert "status-test-done" in invoke(library, "OsCpLinuxOutput", b"oscp-linpeas")
        (stage / "oscp-linpeas.log").write_bytes(b"x" * 300000 + b"status-test-tail\n")
        large = invoke(library, "OsCpLinuxOutput", b"oscp-linpeas --all")
        assert "Preview:" in large and "status-test-tail" in large
        print("Linux status transitions: NOT_STARTED -> RUNNING -> FINISHED; output readable")


if __name__ == "__main__":
    main()
