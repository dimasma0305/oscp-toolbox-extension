#!/usr/bin/env python3
"""Native Linux output/selection regressions; build harmless Windows fixtures too."""
import argparse
import base64
import ctypes
import importlib.util
import json
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_ui", ROOT / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)
# Fixtures use known private staging paths; production IDs are separately tested.
build.stage_suffix = lambda version, sources: "1.0.1"
CALLBACK = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_int)


def invoke(library, argument="", command="OsCpTools"):
    results = []
    def receive(pointer, size):
        raw = ctypes.string_at(pointer, size)
        assert b"\0" not in raw, "Embedded NUL would hide the log body"
        assert ctypes.string_at(pointer + size, 1) == b"\0", "Callback must also support C-string readers"
        results.append(raw.decode("utf-8", errors="strict"))
        return 0
    callback = CALLBACK(receive)
    function = getattr(library, command)
    function.argtypes = [ctypes.c_char_p, ctypes.c_uint32, CALLBACK]
    data = argument.encode()
    function(data or None, len(data), callback)
    assert len(results) == 1, (command, len(results))
    return results[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep-build", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="oscp-tool-ui-") as temporary:
        work = Path(temporary); tools = work / "tools"
        out = args.keep_build.resolve() if args.keep_build else work / "build"
        out.mkdir(parents=True, exist_ok=True)
        for filename in build.WINDOWS_FILES:
            p = tools / filename; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b"Fixture only.\n")
        for filename in ["linpeas.sh", "lse.sh", "pspy64"]:
            p = tools / "linux-oscp-kit" / filename; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b"#!/bin/sh\necho fixture\n")
        p = tools / "ligolo-ng-0.9.2-linux" / "agent"; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b"Fixture only.\n")
        build.windows_core(tools, out); build.linux_core(tools, out); build.tools_ui(tools, out)
        child = out / "completion-fixture.c"
        child.write_text('#include <stdio.h>\n#include <windows.h>\nint main(int argc,char **argv){if(argc>1 && argv[1][0]==\'e\') return 0;puts("fixture-start");fflush(stdout);Sleep(300);fprintf(stderr,"fixture-stderr\\n");fflush(stderr);if(argc>1) printf("argument=%s\\n",argv[1]);if(argc>1 && argv[1][0]==\'s\') Sleep(1500);puts("fixture-complete");return argc>1 && argv[1][0]==\'f\' ? 7 : 0;}\n')
        subprocess.run(["x86_64-w64-mingw32-gcc", "-o", str(out / "completion-fixture.exe"), str(child)], check=True)
        subprocess.run(["x86_64-w64-mingw32-gcc", "-std=c11", "-O2", "-shared", "-s", "-DOSCP_WINPEAS_WAIT_MS=50", "-DOSCP_TOOL_WAIT_MS=50", "-o", str(out / "timeout-toolbox.dll"), str(ROOT / "windows.c"), str(out / "windows.res.o")], check=True)
        subprocess.run(["x86_64-w64-mingw32-gcc", "-std=c11", "-O2", "-shared", "-s", "-DTOOLBOX_SIFT", "-o", str(out / "sift-toolbox.dll"), str(ROOT / "windows.c"), str(out / "windows.res.o")], check=True)
        versions = subprocess.check_output(["readelf", "--version-info", str(out / "linux-toolbox.so")], text=True)
        required = {tuple(map(int, v.split('.'))) for v in re.findall(r"GLIBC_([0-9.]+)", versions)}
        assert max(required) <= (2, 17), required
        for path in out.glob("oscp-*.json"):
            if path.name == "oscp-upload-inventory.json": continue
            assert len(base64.b64encode(path.read_bytes())) <= 4000, path
        manifest = json.loads((out / "oscp-tool.json").read_text())
        assert len(manifest["commands"]) == 3
        assert "use" in manifest["commands"][0]["arguments"][0]["choices"]
        assert "winpeas" in manifest["commands"][0]["arguments"][1]["choices"]
        assert all(len(c["files"]) == 2 for c in manifest["commands"])
        assert all("flags" not in c for c in manifest["commands"])
        assert "all" in manifest["commands"][1]["arguments"][0]["choices"]
        print("PASS: cross-platform UI manifest, completions, detailed help, signing-comment limits")

        stage = work / "stage"; stage.mkdir()
        source = work / "linux.c"
        source.write_bytes((ROOT / "linux.c").read_bytes().replace(b"/tmp/oscp-linux-tools-1.0.1", str(stage).encode()))
        library_path = work / "ui.so"
        subprocess.run(["gcc", "-std=c11", "-fPIC", "-shared", "-I", str(ROOT), "-o", str(library_path), str(source), str(out / "kit.S")], check=True)
        library = ctypes.CDLL(str(library_path))
        assert "No recorded runs" in invoke(library)
        assert "ligolo-agent" in invoke(library, "list --all")
        primary = stage / "oscp-linpeas.log"
        body = "╔ Finding\nfirst line\nsecond line\nlast line\n"
        primary.write_bytes(b"\xff\xfe" + body.encode("utf-16-le"))
        result = invoke(library, "", "OsCpLinuxOutput")
        assert body in result and "linpeas | UNTRACKED" in result, result[:500]
        assert "No new output" in invoke(library, "output")
        assert body in invoke(library, "output --all")
        assert body in invoke(library, "all", "OsCpToolOutput")
        assert "last line" in invoke(library, "tail 1", "OsCpToolOutput")
        assert str(primary) in invoke(library, "path", "OsCpToolOutput")
        assert body in invoke(library, "linpeas")
        assert "last line" in invoke(library, "--tail 1")
        assert body in invoke(library, "--use linpeas")
        assert "ligolo-agent" not in invoke(library, "list").split("Select and read:")[0]
        assert "first line" in invoke(library, "use 1 --head 2")
        assert "last line" not in invoke(library, "output --head 2")
        tail = invoke(library, "output --tail 2")
        assert "second line\nlast line\n" in tail and "first line" not in tail
        assert body in invoke(library, "linpeas --reset", "OsCpToolOutput")
        assert str(primary) in invoke(library, "path") and "loot remote" in invoke(library, "path")
        print("PASS: default/latest selection, short names, list IDs, active-only status, UTF-16 body, head/tail/replay/path")

        primary.write_bytes(b"A" * 65535 + "€DONE\n".encode())
        first = invoke(library, "output --reset"); second = invoke(library, "output")
        assert "€" not in first and "€DONE" in second and "�" not in first + second
        primary.write_bytes(b"\xff\xfe" + ("A" * 32766 + "😀DONE\n").encode("utf-16-le"))
        first = invoke(library, "output --reset"); second = invoke(library, "output")
        assert "😀" not in first and "😀DONE" in second and "�" not in first + second
        primary.write_bytes(b"\xfe\xff" + "UTF16-BE works\n".encode("utf-16-be"))
        assert "UTF16-BE works" in invoke(library, "output --reset")
        primary.write_bytes("UTF16 without BOM\n".encode("utf-16-le"))
        assert "UTF16 without BOM" in invoke(library, "output --reset")
        primary.write_bytes(b"first\0second\n")
        assert "first\\0second" in invoke(library, "output --reset")
        print("PASS: UTF-8/UTF-16 split characters, surrogate pairs, both byte orders, BOM-less UTF-16 and embedded NUL")

        primary.write_text("new run\n")
        assert "new run\n" in invoke(library, "output")
        assert "No new output" in invoke(library, "output")
        def append():
            time.sleep(0.35)
            with primary.open("a") as f: f.write("delayed output\n")
        writer = threading.Thread(target=append); writer.start()
        result = invoke(library, "output --wait 2"); writer.join()
        assert "delayed output" in result
        assert "new run\n" not in result
        assert "ERROR:" in invoke(library, "output --wait 46")
        assert "ERROR:" in invoke(library, "use does-not-exist")
        assert "--tail 40" in invoke(library, "help")
        print("PASS: truncated/replaced log recovery, bounded wait, no duplicate unread data, option validation")

        time.sleep(0.01)
        (stage / "oscp-lse.log").write_text("SECOND SESSION DEFAULT\n")
        other_path = work / "other-session.so"; shutil.copyfile(library_path, other_path)
        other = ctypes.CDLL(str(other_path))
        assert "SECOND SESSION DEFAULT" in invoke(other, "output")
        time.sleep(0.01)
        primary.write_text("NEWEST RUN DEFAULT\n")
        assert "NEWEST RUN DEFAULT" in invoke(other, "", "OsCpToolOutput")
        assert "linpeas |" in invoke(library, "output")
        assert "SECOND SESSION DEFAULT" not in invoke(library, "output")
        print("PASS: independent loaded-extension selections and read cursors")
        primary.write_bytes(b"L" * 300000 + b"COMPLETE_LOG_TAIL\n")
        result = invoke(library, "linpeas --all", "OsCpToolOutput")
        assert "COMPLETE_LOG_TAIL" in result and result.count("L") >= 300000
        assert "COMPLETE_LOG_TAIL" in invoke(library, "use linpeas")
        assert "No new output" in invoke(library, "output")
        print("PASS: full logs larger than the old 256 KiB limit; one complete NUL-terminated callback")
        if args.keep_build: print(f"Harmless native Windows UI fixture: {out / 'windows-toolbox.dll'}")


if __name__ == "__main__": main()
