#!/usr/bin/env python3
"""Exercise only harmless local fixture children, never bundled target tools."""
import ctypes
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("completion_ui", ROOT / "tests/test_tool_ui.py")
ui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui)


def main():
    with tempfile.TemporaryDirectory(prefix="oscp-completion-") as temporary:
        work = Path(temporary)
        stage = work / "stage"
        stage.mkdir()
        (stage / ".complete").touch()
        fixture = """#!/bin/sh
if [ "$1" = empty ]; then exit 0; fi
if [ "$1" = quiet ]; then sleep 0.8; exit 0; fi
printf 'fixture-start\\n'
printf 'fixture-stderr\\n' >&2
printf 'argument=%s\\n' "$1"
if [ "$1" = slow ]; then sleep 0.8; fi
if [ "$1" = signal ]; then kill -TERM $$; fi
printf 'fixture-complete\\n'
if [ "$1" = fail ]; then exit 7; fi
"""
        for name in ("linpeas.sh", "lse.sh", "pspy64", "ligolo-agent", "linux-exploit-suggester.sh", "syft", "grype"):
            path = stage / name
            path.write_text(fixture)
            path.chmod(0o700)
        source = work / "linux.c"
        source.write_bytes((ROOT / "linux.c").read_bytes().replace(
            b"/tmp/oscp-linux-tools-1.0.1", str(stage).encode()))
        assembly = work / "kit.S"
        assembly.write_text('.section .rodata\n.globl toolkit_start\ntoolkit_start:\n.byte 0\n.globl toolkit_end\ntoolkit_end:\n.section .note.GNU-stack,"",@progbits\n')
        for name, timeout in (("normal", 2000), ("timeout", 50)):
            out = work / (name + ".so")
            subprocess.run(["gcc", "-std=c11", "-shared", "-fPIC", "-I", str(ROOT),
                            f"-DOSCP_SCAN_WAIT_MS={timeout}", f"-DOSCP_TOOL_WAIT_MS={timeout}",
                            f"-DOSCP_FOLLOW_WAIT_MS={timeout}", f"-DOSCP_BACKGROUND_WAIT_MS={timeout}", "-o", str(out),
                            str(source), str(assembly)], check=True)
        library = ctypes.CDLL(str(work / "normal.so"))
        short = ctypes.CDLL(str(work / "timeout.so"))
        for command, argument in (("OsCpLinPEAS", '"hello world"'), ("OsCpLSE", ""),
                                  ("OsCpPspy", ""), ("OsCpLinuxLigolo", "127.0.0.1:1"),
                                  ("OsCpLES", '"hello world"'), ("OsCpSyft", '"hello world"'),
                                  ("OsCpGrype", '"hello world"')):
            # Even the agent-shaped fixture is a local printf-only shell script.
            result = ui.invoke(library, argument, command)
            assert all(x in result for x in ("fixture-complete", "fixture-stderr", "exited with code 0", "Log:")), result
            if argument.startswith('"'):
                assert "argument=hello world" in result, result
        result = ui.invoke(library, "fail", "OsCpLSE")
        assert "exited with code 7" in result and "fixture-complete" in result, result
        assert "Grype needs an SBOM" in ui.invoke(library, "", "OsCpGrype")
        assert "argument=dir:/" in ui.invoke(library, "", "OsCpSyft")
        for command in ("OsCpLES", "OsCpSyft", "OsCpGrype"):
            result = ui.invoke(short, "slow", command)
            assert "Scan still running" in result and "fixture-start" in result, result
            result = ui.invoke(short, "slow", command)
            assert "Existing scan still running" in result, result
            time.sleep(1)
        result = ui.invoke(library, "empty", "OsCpLSE")
        assert "No output was produced" in result and "exited with code 0" in result, result
        result = ui.invoke(library, "signal", "OsCpLSE")
        assert "terminated by signal 15" in result and "fixture-start" in result, result
        started = time.monotonic()
        result = ui.invoke(short, "slow", "OsCpLinPEAS")
        assert "Scan still running" in result and "same command again" in result and "fixture-start" in result, result
        assert time.monotonic() - started < 0.6
        followed = ui.invoke(short, "", "OsCpLinPEAS")
        assert "Existing scan still running" in followed and "fixture-start" in followed, followed
        time.sleep(1)
        result = ui.invoke(short, "linpeas all", "OsCpLinuxOutput")
        assert "fixture-complete" in result, result
        result = ui.invoke(short, "quiet", "OsCpLSE")
        assert "No output captured yet" in result and "(0 bytes)" in result, result
        assert "No output was produced" not in result, result
        time.sleep(1)
        (stage / "pspy64").unlink()
        result = ui.invoke(library, "", "OsCpPspy")
        assert "exited with code 127" in result and "Tool execution failed" in result, result
        print("PASS: all seven Linux tool exports: stdout/stderr, quoted arguments, defaults, exits, signals, empty output, launch failure, bounded wait and duplicate prevention")


if __name__ == "__main__":
    main()
