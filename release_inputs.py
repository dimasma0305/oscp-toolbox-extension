#!/usr/bin/env python3
"""Preserve only explicit, generic build inputs between signed upstream releases."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile
import zipfile

import build
from update_tools import atomic_write, safe_target

MAX_INPUT = 128 * 1024 * 1024


def sources(tools):
    files = {name: tools / name for name in build.WINDOWS_FILES}
    files["sift.exe"] = tools / "sift.exe"
    for name in build.LINUX_FILES + ["README.md"]:
        files["linux-oscp-kit/" + name] = tools / "linux-oscp-kit" / name
    files["upstream/ligolo/windows/agent.exe"] = build.tool_source(tools, "ligolo-windows")
    files["upstream/ligolo/linux/agent"] = build.tool_source(tools, "ligolo-linux")
    files[".upstream-tools.json"] = tools / ".upstream-tools.json"
    return files


def content(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_INPUT:
        raise ValueError("Missing, linked or oversized input: " + str(path))
    data = path.read_bytes()
    if path.name == ".upstream-tools.json":
        report = json.loads(data)
        report.pop("checked_at_utc", None)
        data = (json.dumps(report, sort_keys=True, indent=2) + "\n").encode()
    return data


def fingerprint(tools):
    value = hashlib.sha256()
    for name, path in sorted(sources(tools).items()):
        value.update(name.encode() + b"\0" + hashlib.sha256(content(path)).digest())
    return value.hexdigest()


def pack(tools, destination):
    inventory = {}
    with tarfile.open(destination, "w:gz") as archive:
        for name, path in sorted(sources(tools).items()):
            data = content(path)
            inventory[name] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode = len(data), 0o600
            archive.addfile(entry, io.BytesIO(data))
        data = (json.dumps(inventory, sort_keys=True, indent=2) + "\n").encode()
        entry = tarfile.TarInfo("input-inventory.json")
        entry.size, entry.mode = len(data), 0o600
        archive.addfile(entry, io.BytesIO(data))


def unpack(package, destination, public_key):
    # Signature verification precedes all archive parsing and writes.
    subprocess.run(["minisign", "-V", "-m", str(package), "-x", str(package) + ".minisig",
                    "-p", str(public_key), "-q"], check=True)
    allowed = set(sources(destination))
    with tarfile.open(package, "r:gz") as archive:
        members = archive.getmembers()
        names = [m.name for m in members]
        if len(names) != len(set(names)) or set(names) != allowed | {"input-inventory.json"}:
            raise ValueError("Build input bundle has unexpected or duplicate files")
        if any(not m.isfile() or m.size > MAX_INPUT for m in members):
            raise ValueError("Invalid input bundle member")
        inventory = json.load(archive.extractfile("input-inventory.json"))
        if set(inventory) != allowed:
            raise ValueError("Input inventory does not match expected paths")
        pending = []
        for member in members:
            if member.name == "input-inventory.json":
                continue
            data = archive.extractfile(member).read()
            expected = inventory[member.name]
            if len(data) != expected["bytes"] or hashlib.sha256(data).hexdigest() != expected["sha256"]:
                raise ValueError("Input bundle digest mismatch")
            pending.append((safe_target(destination, member.name), data))
        for path, data in pending:
            atomic_write(path, data)


def refresh_zips(tools, backups):
    """Replace known members, preserve unrelated archive members, add provenance."""
    backups.mkdir(parents=True, exist_ok=True)
    inventory = content(tools / ".upstream-tools.json")
    reports = []
    for name, replacements in (
        ("windows-oscp-kit.zip", {n: tools / n for n in build.WINDOWS_FILES}),
        ("linux-oscp-kit.zip", {n: tools / "linux-oscp-kit" / n for n in build.LINUX_FILES + ["README.md"]}),
    ):
        target = tools / name
        original = target.read_bytes()
        backup = backups / (hashlib.sha256(original).hexdigest() + "-" + name)
        if not backup.exists():
            atomic_write(backup, original)
        output = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(original)) as old, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as new:
            seen = set()
            for entry in old.infolist():
                if entry.filename in seen:
                    raise ValueError("Duplicate existing toolkit member")
                seen.add(entry.filename)
                if entry.filename in replacements:
                    new.writestr(entry, content(replacements[entry.filename]))
                elif entry.filename != "tool-versions.json":
                    if not entry.filename.startswith("toolkit-licenses/"):
                        new.writestr(entry, old.read(entry))
            for member, path in replacements.items():
                if member not in seen:
                    new.writestr(member, content(path))
            new.writestr("tool-versions.json", inventory)
            for license_file in sorted((build.HERE / "licenses").glob("*.txt")):
                new.writestr("toolkit-licenses/" + license_file.name, license_file.read_bytes())
        atomic_write(target, output.getvalue())
        with zipfile.ZipFile(target) as archive:
            for member, path in replacements.items():
                assert archive.read(member) == content(path), member
        reports.append({"archive": name, "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                        "backup": backup.name, "updated_members": sorted(replacements)})
    print(json.dumps(reports, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("pack", "unpack", "fingerprint", "refresh-zips"))
    parser.add_argument("--tools", required=True, type=Path)
    parser.add_argument("--file", type=Path)
    parser.add_argument("--public-key", type=Path, default=Path(__file__).with_name("release.pub"))
    parser.add_argument("--backups", type=Path)
    args = parser.parse_args()
    if args.action in ("pack", "unpack") and not args.file:
        parser.error("--file is required")
    if args.action == "pack":
        pack(args.tools, args.file)
    elif args.action == "unpack":
        unpack(args.file, args.tools, args.public_key)
    elif args.action == "fingerprint":
        print(fingerprint(args.tools))
    elif args.action == "refresh-zips":
        if not args.backups:
            parser.error("--backups is required")
        refresh_zips(args.tools, args.backups)


if __name__ == "__main__":
    main()
