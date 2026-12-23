#!/usr/bin/env python3
"""Exercise the Linux extension UX: status transitions, the hybrid auto-wait
(inline output for fast tools, background for slow ones), default-to-last
output, and the readable output header."""

import ctypes
from pathlib import Path
import subprocess
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]


def invoke(library, command, argument=b""):
    """Call an export and return everything it emitted (joined). Unlike the
    old contract, commands may now emit more than one chunk (e.g. a header
    followed by the log body), so we no longer assert a single chunk."""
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
    assert chunks, (command, "no output")
    return "".join(chunks)


def main():
    with tempfile.TemporaryDirectory(prefix="oscp-tool-status-") as temp:
        work = Path(temp)
        stage = work / "stage"
        stage.mkdir()
        (stage / ".complete").touch()
        # Sleeps well past the (test) auto-wait so we can observe the
        # "still running" path and the RUNNING status before it finishes.
        (stage / "linpeas.sh").write_text("#!/bin/sh\nsleep 2\necho status-test-done\n")
        source = work / "linux.c"
        source.write_text((ROOT / "linux.c").read_text().replace(
            "/tmp/oscp-linux-tools-1.0.1", str(stage)))
        assembly = work / "kit.S"
        assembly.write_text(".section .rodata\n.globl toolkit_start\ntoolkit_start:\n.byte 0\n.globl toolkit_end\ntoolkit_end:\n.section .note.GNU-stack,\"\",@progbits\n")
        binary = work / "linux-test.so"
        # Build with a short auto-wait so the launch returns promptly on the
        # "still running" path instead of blocking for the production 10s.
        subprocess.run(["gcc", "-std=c11", "-fPIC", "-shared", "-DAUTO_WAIT_MS=300",
                        "-o", str(binary), str(source), str(assembly)], check=True)
        library = ctypes.CDLL(str(binary))

        # Before launch: NOT_STARTED, and the listing has a header + every tool.
        assert "NOT_STARTED" in invoke(library, "OsCpLinuxStatus", b"oscp-linpeas")
        listing = invoke(library, "OsCpLinuxStatus")
        assert "Tool" in listing and "Status" in listing, listing
        assert all(name in listing for name in ("oscp-linpeas", "oscp-lse", "oscp-pspy", "oscp-ligolo-agent")), listing

        # Launch: the 2s target outlives the 300ms auto-wait, so we get the
        # background "still running" message (not inline output).
        launched = invoke(library, "OsCpLinPEAS")
        assert "is still running" in launched and "oscp-linpeas" in launched, launched
        assert "RUNNING" in invoke(library, "OsCpLinuxStatus", b"oscp-linpeas")

        time.sleep(2.5)
        done = invoke(library, "OsCpLinuxStatus", b"oscp-linpeas")
        assert "FINISHED" in done and "pid=" in done, done

        # Explicit tool name: output carries the readable header + the data.
        named = invoke(library, "OsCpLinuxOutput", b"oscp-linpeas")
        assert "=== oscp-linpeas" in named and "status-test-done" in named, named

        # No argument: defaults to the most recently launched tool.
        defaulted = invoke(library, "OsCpLinuxOutput")
        assert "status-test-done" in defaulted, defaulted

        # Large log: still tail-truncated to the last 256 KiB.
        (stage / "oscp-linpeas.log").write_bytes(b"x" * 300000 + b"status-test-tail\n")
        large = invoke(library, "OsCpLinuxOutput", b"oscp-linpeas")
        assert "[showing last 256 KiB]" in large and "status-test-tail" in large, large[:200]

        print("Linux UX: NOT_STARTED -> RUNNING -> FINISHED; inline/background, "
              "default-to-last, readable header, tail-truncation all OK")


if __name__ == "__main__":
    main()
