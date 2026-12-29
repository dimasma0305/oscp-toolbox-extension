#!/usr/bin/env python3
"""Exercise upload-only packaging and staging with harmless embedded fixtures."""

import argparse
import ctypes
import importlib.util
import json
import os
import re
from pathlib import Path
import subprocess
import tarfile
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("toolbox_build", ROOT / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)
build.stage_suffix = lambda version, sources: "1.1.0"


def invoke(library, argument=b""):
    chunks = []
    callback_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_int)

    def collect(pointer, length):
        chunks.append(ctypes.string_at(pointer, length).decode("utf-8"))
        return 0

    callback = callback_type(collect)
    function = library.OsCpUpload
    function.argtypes = [ctypes.c_char_p, ctypes.c_uint32, callback_type]
    function.restype = ctypes.c_int
    function(argument or None, len(argument), callback)
    assert len(chunks) == 1, chunks
    return chunks[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep-build", type=Path, help="keep harmless package fixtures for native Windows testing")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="oscp-upload-test-") as temporary:
        work = Path(temporary)
        tools = work / "tools"
        out = args.keep_build.resolve() if args.keep_build else work / "build"
        out.mkdir(parents=True, exist_ok=True)
        for relative in [*build.WINDOWS_FILES, *build.UPLOAD_WINDOWS_EXTRA.values()]:
            path = tools / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"Harmless upload test fixture; not an executable.\n")
        for name in build.LINUX_FILES + ["README.md"]:
            path = tools / "linux-oscp-kit" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("#!/bin/sh\nprintf EXECUTED > \"$HOME/SHOULD_NOT_EXECUTE\"\n")
        agent = tools / "ligolo-ng-0.9.2-linux" / "agent"
        agent.parent.mkdir(parents=True, exist_ok=True)
        agent.write_bytes(b"Harmless upload test fixture.\n")
        packages = build.upload_only(tools, out)
        assert len(packages) == 1
        with tarfile.open(packages[0][0], "r:gz") as package:
            manifest = json.load(package.extractfile("extension.json"))
            command, = manifest["commands"]
            assert manifest["name"] == command["command_name"] == "oscp-upload"
            assert command["entrypoint"] == "OsCpUpload" and command["arguments"] == []
            assert {(f["os"], f["arch"]) for f in command["files"]} == {("windows", "amd64"), ("linux", "amd64")}
            assert all(f["path"] in package.getnames() for f in command["files"])
        inventory = json.loads((out / "oscp-upload-inventory.json").read_text())
        with zipfile.ZipFile(out / "upload-windows.zip") as kit:
            assert dict((i.filename, i.file_size) for i in kit.infolist()) == inventory["windows"]
            assert "sift.exe" in kit.namelist() and "ligolo-agent.exe" in kit.namelist()
            assert "libeay32.dll" in kit.namelist() and "PowerUp-CLI.ps1" in kit.namelist()
        print("PASS: cross-platform manifest and complete Windows inventory (Sift, agent, dependencies, wrappers)")

        # Compile an isolated copy so no real /tmp staging path is touched.
        source = (ROOT / "linux.c").read_bytes()
        pattern = b"/tmp/oscp-upload-linux-%lu-1.1.0"
        assert source.count(pattern) == 1
        stage_format = str(work / "stage-%lu").encode()
        source = source.replace(pattern, stage_format)
        isolated = work / "linux.c"
        isolated.write_bytes(source)
        binary = work / "upload-test.so"
        subprocess.run(["gcc", "-std=c11", "-O2", "-fPIC", "-shared", "-DTOOLBOX_UPLOAD", "-I", str(out),
                        "-o", str(binary), str(isolated), str(out / "upload-kit.S")], check=True)
        library = ctypes.CDLL(str(binary))
        stage = work / ("stage-" + str(os.geteuid()))
        assert "takes no positional arguments" in invoke(library, b"unexpected")
        assert not stage.exists()
        old_options = os.environ.get("TAR_OPTIONS")
        os.environ["TAR_OPTIONS"] = "--this-option-must-not-be-inherited"
        try:
            result = invoke(library)
        finally:
            if old_options is None:
                del os.environ["TAR_OPTIONS"]
            else:
                os.environ["TAR_OPTIONS"] = old_options
        assert result.startswith(f"READY linux/amd64 files={len(inventory['linux'])}"), result
        assert f"Path: {stage}\n" in result and "No tools or agents were started" in result
        expected = inventory["linux"]
        assert {"linux-exploit-suggester.sh", "lse.sh", "syft", "grype"} <= set(expected)
        assert set(p.name for p in stage.iterdir()) == set(expected)
        assert all((stage / name).stat().st_size == length for name, length in expected.items())
        assert stage.stat().st_mode & 0o777 == 0o700
        assert all((stage / name).stat().st_mode & 0o100 for name in expected if name not in ("README.md", "tool-versions.json"))
        before = {name: (stage / name).stat().st_mtime_ns for name in expected}
        assert invoke(library).startswith("READY ")
        assert before == {name: (stage / name).stat().st_mtime_ns for name in expected}
        print("PASS: upload only, private destination, executable modes, no extra archive, idempotent rerun")

        (stage / "lse.sh").unlink()
        (stage / "linpeas.sh").write_bytes(b"partial")
        assert invoke(library).startswith("READY ")
        assert all((stage / name).stat().st_size == length for name, length in expected.items())
        print("PASS: missing and truncated files repaired")
        victim = work / "untouched.txt"
        victim.write_text("keep me")
        (stage / "linpeas.sh").unlink()
        (stage / "linpeas.sh").symlink_to(victim)
        assert invoke(library).startswith("ERROR:")
        assert victim.read_text() == "keep me"
        (stage / "linpeas.sh").unlink()
        assert invoke(library).startswith("READY ")
        (stage / "lse.sh").unlink()
        os.link(victim, stage / "lse.sh")
        assert invoke(library).startswith("ERROR:") and victim.read_text() == "keep me"
        (stage / "lse.sh").unlink()
        stage.chmod(0o777)
        assert "private directory" in invoke(library)
        stage.chmod(0o700)
        print("PASS: symlinks, hard links and unsafe staging permissions rejected")
        assert not (Path.home() / "SHOULD_NOT_EXECUTE").exists()
        for filename, export, tool in [("upload-linux.so", "OsCpUpload", "nm"),
                                       ("upload-windows.dll", "OsCpUpload", "x86_64-w64-mingw32-objdump")]:
            flags = ["-D", "--defined-only"] if tool == "nm" else ["-p"]
            symbols = subprocess.check_output([tool, *flags, str(out / filename)], text=True)
            assert export in symbols
        print("PASS: Windows and Linux entrypoint exports; embedded tools never executed")
        versions = subprocess.check_output(["readelf", "--version-info", str(out / "upload-linux.so")], text=True)
        required = {tuple(map(int, version.split('.'))) for version in re.findall(r"GLIBC_([0-9.]+)", versions)}
        assert required and max(required) <= (2, 17), required
        print("PASS: Linux uploader requires no glibc newer than 2.17")
        if args.keep_build:
            print(f"Harmless Windows test DLL retained at {out / 'upload-windows.dll'}")


if __name__ == "__main__":
    main()
