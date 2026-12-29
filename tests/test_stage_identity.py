#!/usr/bin/env python3
"""A same-size tool update must bypass a prior .complete marker (local fixtures)."""
import ctypes
import importlib.util
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import build
spec = importlib.util.spec_from_file_location("stage_ui", ROOT / "tests/test_tool_ui.py")
ui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui)


def main():
    with tempfile.TemporaryDirectory(prefix="oscp-stage-identity-") as temporary:
        work = Path(temporary)
        tools = work / "tools"
        kit = tools / "linux-oscp-kit"
        kit.mkdir(parents=True)
        for name in ("linpeas.sh", "lse.sh", "pspy64"):
            (kit / name).write_text("#!/bin/sh\necho VERSION_A\n")
        agent = tools / "ligolo-ng-0.9.2-linux/agent"
        agent.parent.mkdir()
        agent.write_text("#!/bin/sh\necho harmless-agent-fixture\n")
        original_call = build.call
        def private_compile(*args):
            args = [a.replace("/tmp/oscp-linux-tools-", str(work / "stage-"))
                    if a.startswith("-DOSCP_CORE_STAGE=") else a for a in args]
            original_call(*args)
        build.call = private_compile
        libraries = []
        for version in ("A", "B"):
            (kit / "linpeas.sh").write_text("#!/bin/sh\necho VERSION_" + version + "\n")
            out = work / version
            out.mkdir()
            build.linux_core(tools, out)
            library = ctypes.CDLL(str(out / "linux-toolbox.so"))
            libraries.append(library)
            result = ui.invoke(library, "", "OsCpLinPEAS")
            assert "VERSION_" + version in result and "exited with code 0" in result, result
            assert "wrapper_version" in ui.invoke(library, "versions")
        stages = sorted(work.glob("stage-*"))
        assert len(stages) == 2 and all((p / ".complete").exists() for p in stages), stages
        contents = {(p / "linpeas.sh").read_text() for p in stages}
        assert len(contents) == 2, "An old .complete marker hid the changed tool"
        print("PASS: real compiled adapters use distinct content-addressed stages for same-size updates; prior tools/logs retained; version inventory readable")


if __name__ == "__main__":
    main()
