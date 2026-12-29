#!/usr/bin/env python3
"""Build signed Sliver extension packages from the local OSCP tool copies."""

import argparse
import base64
import json
import hashlib
from pathlib import Path
import subprocess
import tarfile
import zipfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REPO_URL = "https://github.com/dimasma0305/oscp-toolbox-extension"
WINDOWS_FILES = [
    "GodPotato-NET4.exe", "Invoke-ConPtyShell.ps1", "mimikatz.exe", "ncat.exe",
    "libeay32.dll", "ssleay32.dll", "powercat.ps1", "PowerUp.ps1",
    "PrintSpoofer64.exe", "PrivescCheck.ps1", "Rubeus.exe", "SharpDPAPI.exe",
    "SharpDPAPI.exe.config", "SharpGPOAbuse.exe", "CommandLine.dll",
    "SharpHound.exe", "SharpHound.exe.config", "Show-SnafflerColor.ps1",
    "Snaffler.exe", "winPEAS.bat", "winPEASany.exe",
]
WIN_COMMANDS = [
    ("oscp-godpotato", "OsCpGodPotato"),
    ("oscp-mimikatz", "OsCpMimikatz"),
    ("oscp-ncat", "OsCpNcat"),
    ("oscp-printspoofer", "OsCpPrintSpoofer"),
    ("oscp-rubeus", "OsCpRubeus"),
    ("oscp-sharpdpapi", "OsCpSharpDPAPI"),
    ("oscp-sharpgpoabuse", "OsCpSharpGPOAbuse"),
    ("oscp-sharphound", "OsCpSharpHound"),
    ("oscp-snaffler", "OsCpSnaffler"),
    ("oscp-winpeas", "OsCpWinPEAS"),
    ("oscp-winpeas-bat", "OsCpWinPEASBat"),
    ("oscp-powerup", "OsCpPowerUp"),
    ("oscp-privesccheck", "OsCpPrivescCheck"),
    ("oscp-conpty", "OsCpConPty"),
    ("oscp-powercat", "OsCpPowercat"),
    ("oscp-snaffler-color", "OsCpSnafflerColor"),
    ("oscp-tool-output", "OsCpToolOutput"),
    ("oscp-tool-status", "OsCpToolStatus"),
]
LINUX_COMMANDS = [
    ("oscp-linpeas", "OsCpLinPEAS"),
    ("oscp-lse", "OsCpLSE"),
    ("oscp-pspy", "OsCpPspy"),
    ("oscp-ligolo-agent", "OsCpLinuxLigolo"),
    ("oscp-les", "OsCpLES"),
    ("oscp-syft", "OsCpSyft"),
    ("oscp-grype", "OsCpGrype"),
    ("oscp-linux-output", "OsCpLinuxOutput"),
    ("oscp-linux-status", "OsCpLinuxStatus"),
]
SIFT_COMMANDS = [("oscp-sift", "OsCpSift"), ("oscp-sift-output", "OsCpSiftOutput"), ("oscp-sift-status", "OsCpSiftStatus")]
CORE_VERSION = "1.4.0"
UPLOAD_VERSION = "1.4.0"
LINUX_FILES = ["linpeas.sh", "lse.sh", "pspy64", "linux-exploit-suggester.sh", "syft", "grype"]
UPLOAD_WINDOWS_EXTRA = {
    "sift.exe": "sift.exe",
    "ligolo-agent.exe": "ligolo-ng-0.9.2/agent.exe",
}


def call(*argv):
    subprocess.run(argv, check=True)


def stage_suffix(version, sources):
    identity = hashlib.sha256()
    for name, path in sorted(sources.items()):
        identity.update(name.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return version + "-" + identity.hexdigest()[:16]


def tool_source(tools, name):
    if name == "ligolo-windows":
        updated = tools / "upstream/ligolo/windows/agent.exe"
        return updated if updated.is_file() else tools / "ligolo-ng-0.9.2/agent.exe"
    if name == "ligolo-linux":
        updated = tools / "upstream/ligolo/linux/agent"
        return updated if updated.is_file() else tools / "ligolo-ng-0.9.2-linux/agent"
    return tools / name


def version_inventory(tools, out):
    path = tools / ".upstream-tools.json"
    status = json.loads(path.read_text()) if path.is_file() else {"schema": 1, "tools": {}, "notice": "Upstream resolution was not run for this build."}
    status.pop("checked_at_utc", None)
    status["wrapper_version"] = CORE_VERSION
    inventory = out / "tool-versions.json"
    inventory.write_text(json.dumps(status, indent=2) + "\n")
    return inventory


def package_manifest(name, commands, filename, os_name, description):
    return {
        "name": name,
        "version": CORE_VERSION,
        "extension_author": "OSCP workspace",
        "original_author": "Third-party tool authors; see THIRD_PARTY.md",
        "repo_url": REPO_URL,
        "commands": [
            {
                "command_name": command,
                "help": description,
                "entrypoint": entrypoint,
                "files": [{"os": os_name, "arch": "amd64", "path": filename}],
                "arguments": [{"name": "args", "type": "string", "desc": "Tool name or arguments", "optional": True}],
            }
            for command, entrypoint in commands
        ],
    }


def create_archive(out, base, manifest, binary):
    for command in manifest["commands"]:
        if command["command_name"] in ("oscp-linpeas", "oscp-lse", "oscp-les", "oscp-syft", "oscp-grype"):
            command["help"] = "Start or follow scan"
        if command["command_name"] == "oscp-syft":
            command["help"] = "Inventory packages; default: / to saved SBOM and table"
        if command["command_name"] == "oscp-grype":
            command["help"] = "Match SBOM against vulnerability DB; prefer local Kali"
        if command["command_name"].endswith("-output"):
            command["help"] = "Read selected/latest tool log with paging options"
            command["long_help"] = "Latest log. Options: all, tail N, head N, wait S, reset, path, list, TOOL."
        elif command["command_name"].endswith("-status"):
            command["help"] = "List recorded tool runs; --all includes unused tools"
    manifest_path = out / f"{base}.json"
    # Sliver stores the manifest in the Minisign trusted comment. Keep it
    # compact enough for Minisign's 4 KiB comment limit.
    manifest_path.write_text(json.dumps(manifest, separators=(",", ":")))
    target = out / f"{base}.tar.gz"
    with tarfile.open(target, "w:gz") as archive:
        archive.add(manifest_path, arcname="extension.json")
        binaries = [binary] if isinstance(binary, Path) else binary
        for item in binaries:
            archive.add(item, arcname=item.name)
        archive.add(HERE / "THIRD_PARTY.md", arcname="THIRD_PARTY.md")
        archive.add(HERE / "licenses", arcname="licenses")
    return target, manifest_path


def sign(target, manifest_path, key):
    comment = base64.b64encode(manifest_path.read_bytes()).decode()
    if len(comment) > 4000:
        raise ValueError(f"Manifest too large for Minisign trusted comment: {manifest_path} ({len(comment)} bytes)")
    signature = target.with_suffix("").with_suffix(".minisig")
    call("minisign", "-S", "-W", "-s", str(key), "-m", str(target), "-x", str(signature), "-t", comment, "-q")
    return signature


def windows_core(tools, out):
    kit = out / "windows-target-kit.zip"
    sources = {name: tools / name for name in WINDOWS_FILES}
    sources.update({p.name: p for p in sorted((HERE / "windows-wrappers").glob("*.ps1"))})
    sources["tool-versions.json"] = version_inventory(tools, out)
    with zipfile.ZipFile(kit, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name, source in sources.items():
            if not source.is_file():
                raise FileNotFoundError(source)
            archive.write(source, name)
    resource = out / "windows.rc"
    resource.write_text(f'1 RCDATA "{kit.as_posix()}"\n')
    object_path = out / "windows.res.o"
    call("x86_64-w64-mingw32-windres", str(resource), "-O", "coff", "-o", str(object_path))
    dll = out / "windows-toolbox.dll"
    stage = stage_suffix(CORE_VERSION, sources)
    sift = stage_suffix(CORE_VERSION, {"sift.exe": tools / "sift.exe"}) if (tools / "sift.exe").is_file() else "1.0.1"
    call("x86_64-w64-mingw32-gcc", "-std=c11", "-O2", "-shared", "-s",
         '-DOSCP_CORE_STAGE=L"' + stage + '"', '-DOSCP_SIFT_STAGE=L"' + sift + '"',
         "-o", str(dll), str(HERE / "windows.c"), str(object_path))
    packages = []
    for name, commands in [("oscp-windows-tools-a", WIN_COMMANDS[:8]),
                           ("oscp-windows-tools-b", WIN_COMMANDS[8:])]:
        manifest = package_manifest(name, commands, dll.name, "windows", "OSCP target tool")
        packages.append(create_archive(out, commands[0][0], manifest, dll))
    return packages


def linux_core(tools, out):
    kit = out / "linux-target-kit.tar.gz"
    sources = {name: tools / "linux-oscp-kit" / name for name in LINUX_FILES}
    sources["ligolo-agent"] = tool_source(tools, "ligolo-linux")
    sources["tool-versions.json"] = version_inventory(tools, out)
    with tarfile.open(kit, "w:gz") as archive:
        for name, source in sources.items():
            if not source.is_file():
                raise FileNotFoundError(source)
            archive.add(source, arcname=name)
    assembly = out / "kit.S"
    assembly.write_text(
        ".section .rodata\n.global toolkit_start\n.global toolkit_end\n"
        f'toolkit_start:\n.incbin "{kit.as_posix()}"\ntoolkit_end:\n'
        '.section .note.GNU-stack,"",@progbits\n'
    )
    binary = out / "linux-toolbox.so"
    stage = "/tmp/oscp-linux-tools-" + stage_suffix(CORE_VERSION, sources)
    call("gcc", "-std=c11", "-O2", "-fPIC", "-shared", "-s", '-DOSCP_CORE_STAGE="' + stage + '"',
         "-o", str(binary), str(HERE / "linux.c"), str(assembly))
    manifest = package_manifest("oscp-linux-tools", LINUX_COMMANDS, binary.name, "linux", "OSCP target tool")
    return [create_archive(out, "oscp-linpeas", manifest, binary)]


def tools_ui(tools, out):
    binaries = [out / "windows-toolbox.dll", out / "linux-toolbox.so"]
    if not all(p.is_file() for p in binaries):
        raise FileNotFoundError("Build the Windows and Linux core adapters before the tools UI")
    commands = [("oscp-tool", "OsCpTools"), ("oscp-tool-output", "OsCpToolOutput"), ("oscp-tool-status", "OsCpToolStatus")]
    manifest = package_manifest("oscp-tool", commands, binaries[0].name, "windows", "Select tool runs and read their output")
    for command in manifest["commands"]:
        command["files"].append({"os": "linux", "arch": "amd64", "path": binaries[1].name})
    command = manifest["commands"][0]
    command["long_help"] = "Run a tool, then oscp-tool-output. No selection needed. Optional: oscp-tool use NAME pins a run; oscp-tool lists runs."
    choices = sorted({name.removeprefix("oscp-") for name, _ in WIN_COMMANDS[:16] + LINUX_COMMANDS[:-2]} | {"sift"})
    command["arguments"] = [
        {"name": "action", "type": "string", "desc": "list/use/output/path/versions/help", "optional": True,
         "choices": ["list", "use", "output", "path", "versions", "help"]},
        {"name": "tool", "type": "string", "desc": "Name or list ID", "optional": True, "choices": choices},
        {"name": "options", "type": "string", "desc": "Output options", "optional": True,
         "choices": ["--all", "--head", "--tail", "--reset", "--wait", "--path"]},
    ]
    reader = manifest["commands"][1]
    reader["arguments"] = [{"name": "tool", "type": "string", "desc": "Optional tool; defaults to latest", "optional": True, "choices": choices}]
    reader["arguments"] = [
        {"name": "view", "type": "string", "desc": "Optional: all, tail, head, wait, path or tool name", "optional": True,
         "choices": ["all", "tail", "head", "wait", "path", "list", "reset"] + choices},
        {"name": "value", "type": "string", "desc": "Line count or seconds, when needed", "optional": True},
    ]
    manifest["commands"][2]["arguments"] = [{"name": "view", "type": "string", "desc": "Optional: all", "optional": True, "choices": ["all"]}]
    return [create_archive(out, "oscp-tool", manifest, binaries)]


def windows_sift(tools, out):
    source = tools / "sift.exe"
    if not source.is_file():
        raise FileNotFoundError(source)
    resource = out / "sift.rc"
    resource.write_text(f'1 RCDATA "{source.as_posix()}"\n')
    object_path = out / "sift.res.o"
    call("x86_64-w64-mingw32-windres", str(resource), "-O", "coff", "-o", str(object_path))
    dll = out / "sift-toolbox.dll"
    stage = stage_suffix(CORE_VERSION, {"sift.exe": source})
    call("x86_64-w64-mingw32-gcc", "-std=c11", "-O2", "-shared", "-s", "-DTOOLBOX_SIFT",
         '-DOSCP_SIFT_STAGE=L"' + stage + '"', "-o", str(dll), str(HERE / "windows.c"), str(object_path))
    manifest = package_manifest("oscp-sift", SIFT_COMMANDS, dll.name, "windows", "OSCP target tool")
    return [create_archive(out, "oscp-sift", manifest, dll)]


def upload_header(out, name, members, windows=False):
    """Generate the exact file inventory used to verify upload-only staging."""
    literal = "L" if windows else ""
    character = "wchar_t" if windows else "char"
    rows = [f'    {{{literal}{json.dumps(filename)}, {size}ULL}},' for filename, size in members]
    header = out / name
    header.write_text(
        f"static const struct {{ const {character} *name; unsigned long long size; }} upload_files[] = {{\n"
        + "\n".join(rows) + "\n};\n"
    )
    return header


def upload_only(tools, out):
    """A single command with Windows and Linux binaries; never launch a tool."""
    kit = out / "upload-windows.zip"
    with zipfile.ZipFile(kit, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        sources = {name: tools / name for name in WINDOWS_FILES}
        sources.update({name: tools / relative for name, relative in UPLOAD_WINDOWS_EXTRA.items()})
        sources["ligolo-agent.exe"] = tool_source(tools, "ligolo-windows")
        sources.update({p.name: p for p in sorted((HERE / "windows-wrappers").glob("*.ps1"))})
        sources["tool-versions.json"] = version_inventory(tools, out)
        for name, source in sources.items():
            if not source.is_file():
                raise FileNotFoundError(source)
            archive.write(source, name)
        windows_members = [(item.filename, item.file_size) for item in archive.infolist()]
    upload_header(out, "upload-windows-files.h", windows_members, windows=True)
    resource = out / "upload-windows.rc"
    resource.write_text(f'1 RCDATA "{kit.as_posix()}"\n')
    object_path = out / "upload-windows.res.o"
    call("x86_64-w64-mingw32-windres", str(resource), "-O", "coff", "-o", str(object_path))
    dll = out / "upload-windows.dll"
    call("x86_64-w64-mingw32-gcc", "-std=c11", "-O2", "-shared", "-s", "-DTOOLBOX_UPLOAD",
         '-DOSCP_UPLOAD_STAGE=L"' + stage_suffix(UPLOAD_VERSION, sources) + '"',
         "-I", str(out), "-o", str(dll), str(HERE / "windows.c"), str(object_path))

    kit = out / "upload-linux.tar.gz"
    linux_members = []
    with tarfile.open(kit, "w:gz") as archive:
        sources = {name: tools / "linux-oscp-kit" / name for name in LINUX_FILES + ["README.md"]}
        sources["ligolo-agent"] = tool_source(tools, "ligolo-linux")
        sources["tool-versions.json"] = version_inventory(tools, out)
        for name, source in sources.items():
            if not source.is_file():
                raise FileNotFoundError(source)
            info = archive.gettarinfo(str(source), arcname=name)
            info.mode = 0o600 if name in ("README.md", "tool-versions.json") else 0o700
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            with source.open("rb") as stream:
                archive.addfile(info, stream)
            linux_members.append((name, info.size))
    upload_header(out, "upload-linux-files.h", linux_members)
    assembly = out / "upload-kit.S"
    assembly.write_text(
        ".section .rodata\n.global toolkit_start\n.global toolkit_end\n"
        f'toolkit_start:\n.incbin "{kit.as_posix()}"\ntoolkit_end:\n'
        '.section .note.GNU-stack,"",@progbits\n'
    )
    binary = out / "upload-linux.so"
    call("gcc", "-std=c11", "-O2", "-fPIC", "-shared", "-s", "-DTOOLBOX_UPLOAD",
         '-DOSCP_UPLOAD_FORMAT="/tmp/oscp-upload-linux-%lu-' + stage_suffix(UPLOAD_VERSION, sources) + '"',
         "-I", str(out), "-o", str(binary), str(HERE / "linux.c"), str(assembly))
    manifest = package_manifest("oscp-upload", [("oscp-upload", "OsCpUpload")], dll.name, "windows",
                                "Stage all OSCP target tools for the selected session OS without running them")
    manifest["version"] = UPLOAD_VERSION
    command = manifest["commands"][0]
    command["files"].append({"os": "linux", "arch": "amd64", "path": binary.name})
    command["arguments"] = []
    command["long_help"] = (
        "oscp-upload stages the embedded Windows or Linux target toolkit over the selected session. "
        "No HTTP server or callback route is required. It prints the destination and verifies the expected file sizes. "
        "Windows includes Sift, tool dependencies and the Ligolo agent. No tools or agents are started. "
        "Only amd64 Windows and Linux sessions are supported. Large Windows transfers may need --timeout 300."
    )
    inventory = {"version": UPLOAD_VERSION, "windows": dict(windows_members), "linux": dict(linux_members)}
    (out / "oscp-upload-inventory.json").write_text(json.dumps(inventory, indent=2) + "\n")
    return [create_archive(out, "oscp-upload", manifest, [dll, binary])]


def main():
    global CORE_VERSION, UPLOAD_VERSION
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tools", type=Path, default=ROOT / "tools")
    parser.add_argument("--out", type=Path, default=HERE / "dist")
    parser.add_argument("--key", type=Path, help="minisign private key for signed release assets")
    parser.add_argument("--only", choices=["windows", "linux", "sift", "upload", "ui", "all"], default="all")
    parser.add_argument("--no-update-tools", action="store_true", help="Offline/reproducible build from local inputs; provenance does not claim current upstreams")
    parser.add_argument("--refresh-upstreams", action="store_true", help="Bypass the six-hour upstream metadata cache")
    parser.add_argument("--strict-updates", action="store_true", help="Stop when an automatic resolver fails; source-only/local tools remain explicitly retained")
    parser.add_argument("--version", help="Release semver override for all packages, including uploader")
    args = parser.parse_args()
    if args.version:
        import re
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", args.version):
            parser.error("--version must be MAJOR.MINOR.PATCH")
        CORE_VERSION = UPLOAD_VERSION = args.version
    args.out.mkdir(parents=True, exist_ok=True)
    if not args.no_update_tools:
        from update_tools import OfficialClient, update
        registry = json.loads((HERE / "upstream-tools.json").read_text())
        _, failures = update(args.tools.resolve(), registry, OfficialClient(Path.home() / ".cache/oscp-upstreams", refresh=args.refresh_upstreams))
        if (args.strict_updates or args.key) and failures:
            raise SystemExit("Automatic updates unavailable: " + ", ".join(failures))
    builders = {"windows": windows_core, "linux": linux_core, "sift": windows_sift, "upload": upload_only, "ui": tools_ui}
    selected = set(builders) if args.only == "all" else {"windows", "linux", "ui"} if args.only == "ui" else {args.only}
    for platform, builder in builders.items():
        if platform not in selected:
            continue
        for target, manifest in builder(args.tools, args.out):
            if args.key:
                sig = sign(target, manifest, args.key)
                print(f"Built and signed {target} ({target.stat().st_size:,} bytes), {sig}")
            else:
                print(f"Built unsigned {target} ({target.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
