#!/usr/bin/env python3
"""Build signed Sliver extension packages from the local OSCP tool copies."""

import argparse
import base64
import json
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
    ("oscp-linux-output", "OsCpLinuxOutput"),
    ("oscp-linux-status", "OsCpLinuxStatus"),
]
SIFT_COMMANDS = [("oscp-sift", "OsCpSift"), ("oscp-sift-output", "OsCpSiftOutput"), ("oscp-sift-status", "OsCpSiftStatus")]
CORE_VERSION = "1.2.0"
UPLOAD_VERSION = "1.1.0"
UPLOAD_WINDOWS_EXTRA = {
    "sift.exe": "sift.exe",
    "ligolo-agent.exe": "ligolo-ng-0.9.2/agent.exe",
}


def call(*argv):
    subprocess.run(argv, check=True)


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
        if command["command_name"].endswith("-output"):
            command["help"] = "Read selected/latest tool log with paging options"
            command["long_help"] = "TOOL accepts short names or IDs. Options: --all --head N --tail N --reset --wait S --path --list. See oscp-tool help."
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
    with zipfile.ZipFile(kit, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name in WINDOWS_FILES:
            source = tools / name
            if not source.is_file():
                raise FileNotFoundError(source)
            archive.write(source, name)
        for source in sorted((HERE / "windows-wrappers").glob("*.ps1")):
            archive.write(source, source.name)
    resource = out / "windows.rc"
    resource.write_text(f'1 RCDATA "{kit.as_posix()}"\n')
    object_path = out / "windows.res.o"
    call("x86_64-w64-mingw32-windres", str(resource), "-O", "coff", "-o", str(object_path))
    dll = out / "windows-toolbox.dll"
    call("x86_64-w64-mingw32-gcc", "-std=c11", "-O2", "-shared", "-s", "-o", str(dll), str(HERE / "windows.c"), str(object_path))
    packages = []
    for name, commands in [("oscp-windows-tools-a", WIN_COMMANDS[:8]),
                           ("oscp-windows-tools-b", WIN_COMMANDS[8:])]:
        manifest = package_manifest(name, commands, dll.name, "windows", "OSCP target tool")
        packages.append(create_archive(out, commands[0][0], manifest, dll))
    return packages


def linux_core(tools, out):
    kit = out / "linux-target-kit.tar.gz"
    with tarfile.open(kit, "w:gz") as archive:
        for name in ["linpeas.sh", "lse.sh", "pspy64"]:
            source = tools / "linux-oscp-kit" / name
            if not source.is_file():
                raise FileNotFoundError(source)
            archive.add(source, arcname=name)
        archive.add(tools / "ligolo-ng-0.9.2-linux" / "agent", arcname="ligolo-agent")
    assembly = out / "kit.S"
    assembly.write_text(
        ".section .rodata\n.global toolkit_start\n.global toolkit_end\n"
        f'toolkit_start:\n.incbin "{kit.as_posix()}"\ntoolkit_end:\n'
        '.section .note.GNU-stack,"",@progbits\n'
    )
    binary = out / "linux-toolbox.so"
    call("gcc", "-std=c11", "-O2", "-fPIC", "-shared", "-s", "-o", str(binary), str(HERE / "linux.c"), str(assembly))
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
    command["long_help"] = (
        "\nList, select and read runs on the selected Sliver session. No Sliver client patch is required.\n\n"
        "  oscp-tool                         List recorded runs\n"
        "  oscp-tool list --all              Include unused tools\n"
        "  oscp-tool use <ID|NAME>            Select and display output\n"
        "  oscp-tool output                  Next unread 64 KiB page\n"
        "  oscp-tool output --all            Replay from top (max 4 MiB)\n"
        "  oscp-tool output --head 40        First 40 lines\n"
        "  oscp-tool output --tail 40        Last 40 lines\n"
        "  oscp-tool output --reset          Restart reading\n"
        "  oscp-tool output --wait 10        Wait for new output (0-45 seconds)\n"
        "  oscp-tool path                    Log path and Loot command\n\n"
        "Names accept winpeas or oscp-winpeas. TAB completes actions and names. "
        "Head/tail/all are previews and do not advance the normal reader. "
        "UTF-16 logs are decoded. Output is returned per command, not live streaming. "
        "Interactive arrow-key menus require client UI support; this package uses IDs/names.\n"
    )
    choices = sorted({name.removeprefix("oscp-") for name, _ in WIN_COMMANDS[:16] + LINUX_COMMANDS[:4]} | {"sift"})
    command["arguments"] = [
        {"name": "action", "type": "string", "desc": "list/use/output/path/help", "optional": True,
         "choices": ["list", "use", "output", "path", "help"]},
        {"name": "tool", "type": "string", "desc": "Name or list ID", "optional": True, "choices": choices},
        {"name": "options", "type": "string", "desc": "Output options", "optional": True,
         "choices": ["--all", "--head", "--tail", "--reset", "--wait", "--path"]},
    ]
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
    call("x86_64-w64-mingw32-gcc", "-std=c11", "-O2", "-shared", "-s", "-DTOOLBOX_SIFT", "-o", str(dll), str(HERE / "windows.c"), str(object_path))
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
        sources.update({p.name: p for p in sorted((HERE / "windows-wrappers").glob("*.ps1"))})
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
         "-I", str(out), "-o", str(dll), str(HERE / "windows.c"), str(object_path))

    kit = out / "upload-linux.tar.gz"
    linux_members = []
    with tarfile.open(kit, "w:gz") as archive:
        sources = {name: tools / "linux-oscp-kit" / name for name in ["linpeas.sh", "lse.sh", "pspy64", "README.md"]}
        sources["ligolo-agent"] = tools / "ligolo-ng-0.9.2-linux" / "agent"
        for name, source in sources.items():
            if not source.is_file():
                raise FileNotFoundError(source)
            info = archive.gettarinfo(str(source), arcname=name)
            info.mode = 0o600 if name == "README.md" else 0o700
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tools", type=Path, default=ROOT / "tools")
    parser.add_argument("--out", type=Path, default=HERE / "dist")
    parser.add_argument("--key", type=Path, help="minisign private key for signed release assets")
    parser.add_argument("--only", choices=["windows", "linux", "sift", "upload", "ui", "all"], default="all")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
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
