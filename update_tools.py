#!/usr/bin/env python3
"""Resolve official upstreams, verify/cache downloads and record exact provenance.

No downloaded tool is executed. Unsupported artifacts retain their local copies
with an explicit status. Package/target updates still use normal signed Armory.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from managed_resources import winpeas_regex_compatibility
from lse_review import reviewed_cves

ROOT = Path(__file__).resolve().parent
MAX_DOWNLOAD = 256 * 1024 * 1024
MAX_MEMBER = 128 * 1024 * 1024


def digest(data):
    return hashlib.sha256(data).hexdigest()


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError(f"Refusing symlink destination: {path}")
    fd, stage = tempfile.mkstemp(prefix=".update-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(stage, path)
    finally:
        if os.path.exists(stage):
            os.unlink(stage)


def safe_target(root, relative):
    p = PurePosixPath(relative)
    if p.is_absolute() or not p.parts or any(x in (".", "..") for x in p.parts) or "\\" in relative:
        raise ValueError("Unsafe tool destination")
    path = root.joinpath(*p.parts)
    if path.is_symlink() or root.resolve() not in path.resolve().parents:
        raise ValueError("Tool destination escapes root")
    return path


class OfficialClient:
    def __init__(self, cache, ttl=21600, refresh=False):
        self.cache, self.ttl, self.refresh = cache, ttl, refresh
        self.cache.mkdir(parents=True, exist_ok=True)

    def fetch(self, url, api=False):
        parsed = urllib.parse.urlsplit(url)
        allowed = {"api.github.com", "github.com", "raw.githubusercontent.com"}
        if parsed.scheme != "https" or parsed.hostname not in allowed or parsed.username or parsed.password:
            raise ValueError("Nonofficial download URL rejected")
        headers = {"User-Agent": "oscp-official-tool-updater", "Accept": "application/vnd.github+json" if api else "application/octet-stream"}
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if api and parsed.hostname == "api.github.com" and token:
            headers["Authorization"] = "Bearer " + token
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=90) as response:
            if urllib.parse.urlsplit(response.url).scheme != "https":
                raise ValueError("Insecure download redirect")
            data = response.read(MAX_DOWNLOAD + 1)
        if len(data) > MAX_DOWNLOAD:
            raise ValueError("Download exceeds configured size limit")
        return data

    def metadata(self, url):
        path = self.cache / (digest(url.encode()) + ".json")
        if not self.refresh and path.is_file() and time.time() - path.stat().st_mtime < self.ttl:
            return json.loads(path.read_text())
        data = self.fetch(url, api=True)
        value = json.loads(data)
        atomic_write(path, data)
        return value

    def asset(self, asset):
        url = asset["browser_download_url"]
        expected = asset.get("digest") or ""
        if expected and not re.fullmatch(r"sha256:[0-9a-fA-F]{64}", expected):
            raise ValueError("Unsupported upstream asset digest")
        identity = json.dumps({"url": url, "id": asset.get("id"), "updated_at": asset.get("updated_at"),
                               "size": asset.get("size"), "digest": expected}, sort_keys=True).encode()
        path = self.cache / (digest(identity) + ".asset")
        marker = path.with_suffix(".sha256")
        data = path.read_bytes() if path.is_file() else None
        local_hash = marker.read_text().strip() if marker.is_file() else None
        if data is None or digest(data) != local_hash or (expected and digest(data) != expected[7:].lower()):
            data = self.fetch(url)
            if expected and digest(data) != expected[7:].lower():
                raise ValueError("Official release asset failed SHA-256 verification")
            if asset.get("size") is not None and len(data) != asset["size"]:
                raise ValueError("Official release asset size mismatch")
            atomic_write(path, data)
            atomic_write(marker, digest(data).encode())
        return data, "upstream-sha256" if expected else "official-https-local-sha256"


def archive_member(data, asset_name, member):
    if asset_name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            matches = [i for i in archive.infolist() if i.filename == member or i.filename.endswith("/" + member)]
            if len(matches) != 1 or matches[0].is_dir() or matches[0].file_size > MAX_MEMBER or stat.S_ISLNK(matches[0].external_attr >> 16):
                raise ValueError("Archive member missing, ambiguous or too large")
            return archive.read(matches[0])
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        matches = [i for i in archive if i.name == member or i.name.endswith("/" + member)]
        if len(matches) != 1 or not matches[0].isfile() or matches[0].size > MAX_MEMBER:
            raise ValueError("Archive member missing, ambiguous or too large")
        return archive.extractfile(matches[0]).read()


def resolve(tool, client):
    repo = tool["repo"]
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError("Invalid upstream repository")
    api = "https://api.github.com/repos/" + repo
    files = []
    if tool["kind"] == "file":
        commits = client.metadata(api + "/commits?path=" + urllib.parse.quote(tool["path"], safe="") + "&per_page=1")
        revision = commits[0]["sha"]
        if not re.fullmatch(r"[a-f0-9]{40}", revision):
            raise ValueError("Invalid source revision")
        url = "https://raw.githubusercontent.com/" + repo + "/" + revision + "/" + tool["path"]
        asset = {"browser_download_url": url}
        data, integrity = client.asset(asset)
        files.append((tool["targets"], data, {"url": url, "upstream_sha256": digest(data), "integrity": integrity}))
        return revision, files
    release = client.metadata(api + "/releases/latest")
    if release.get("draft") or release.get("prerelease"):
        raise ValueError("Latest stable release resolver returned a draft/prerelease")
    for definition in tool["assets"]:
        assets = [a for a in release["assets"] if re.fullmatch(definition["pattern"], a["name"])]
        if len(assets) != 1:
            if definition.get("optional"):
                continue
            raise ValueError("No unique compatible official release asset: " + definition["pattern"])
        asset = assets[0]
        data, integrity = client.asset(asset)
        upstream_hash = digest(data)
        if definition.get("member"):
            try:
                data = archive_member(data, asset["name"], definition["member"])
            except ValueError:
                if definition.get("optional"):
                    continue
                raise
        meta = {"url": asset["browser_download_url"], "upstream_sha256": upstream_hash,
                "integrity": integrity, "asset": asset["name"]}
        if definition.get("member"):
            meta["member"] = definition["member"]
        if definition.get("transform") == "winpeas-regex":
            data, meta["compatibility"] = winpeas_regex_compatibility(data)
        elif definition.get("transform") == "lse-reviewed-cves":
            data, meta["cve_review"] = reviewed_cves(data)
        files.append((definition["targets"], data, meta))
    return release["tag_name"], files


def update(tools, registry, client, only=None):
    tools.mkdir(parents=True, exist_ok=True)
    report_path = tools / ".upstream-tools.json"
    previous = json.loads(report_path.read_text()) if report_path.is_file() else {"tools": {}}
    report = {"schema": 1, "checked_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "tools": dict(previous.get("tools", {}))}
    failures = []
    for tool in registry["tools"]:
        if only and tool["id"] not in only:
            continue
        record = {"commands": tool["commands"], "repository": tool.get("repo"), "status": tool["kind"]}
        if tool["kind"] in ("retained", "local"):
            record["reason"] = tool["reason"]
            record["files"] = []
            for relative in tool.get("targets", []):
                path = safe_target(tools, relative)
                if path.is_file():
                    data = path.read_bytes()
                    record["files"].append({"path": relative, "sha256": digest(data), "bytes": len(data), "integrity": "local-retained-not-upstream-verified"})
        else:
            try:
                version, files = resolve(tool, client)
                # Resolve/verify the whole tool first; an invalid later asset must
                # never partially install an earlier one from that tool.
                pending = [(safe_target(tools, target), data, target, meta)
                           for targets, data, meta in files for target in targets]
                for path, data, target, meta in pending:
                    if path.exists() and path.read_bytes() != data:
                        old = path.read_bytes()
                        backup = tools / ".upstream-backups" / (digest(old) + "-" + path.name)
                        if not backup.exists():
                            atomic_write(backup, old)
                    atomic_write(path, data)
                    if path.suffix in (".sh", ""):
                        path.chmod(0o700)
                record.update({"status": "resolved", "version": version,
                               "files": [dict(meta, path=target, sha256=digest(data), bytes=len(data))
                                         for path, data, target, meta in pending]})
            except (OSError, ValueError, KeyError, IndexError, RuntimeError, zipfile.BadZipFile, tarfile.TarError) as error:
                record.update({"status": "unavailable", "reason": str(error)})
                prior = previous.get("tools", {}).get(tool["id"], {})
                if prior.get("status") != "resolved":
                    prior = prior.get("previous", {})
                if prior:
                    record["previous"] = prior
                failures.append(tool["id"])
        report["tools"][tool["id"]] = record
        print(f"{tool['id']}: {record['status']} {record.get('version', record.get('reason', ''))}")
    atomic_write(report_path, (json.dumps(report, indent=2) + "\n").encode())
    return report, failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tools", type=Path, required=True)
    parser.add_argument("--registry", type=Path, default=ROOT / "upstream-tools.json")
    parser.add_argument("--cache", type=Path, default=Path.home() / ".cache/oscp-upstreams")
    parser.add_argument("--refresh", action="store_true", help="Resolve metadata now instead of using the six-hour cache")
    parser.add_argument("--only", help="Comma-separated registry IDs")
    parser.add_argument("--strict", action="store_true", help="Fail if an automatic resolver is unavailable; retained/local tools are reported separately")
    args = parser.parse_args()
    registry = json.loads(args.registry.read_text())
    only = set(args.only.split(",")) if args.only else None
    if only and only - {t["id"] for t in registry["tools"]}:
        parser.error("Unknown tool ID")
    _, failures = update(args.tools.resolve(), registry, OfficialClient(args.cache, refresh=args.refresh), only)
    if args.strict and failures:
        raise SystemExit("Automatic update incomplete: " + ", ".join(failures))


if __name__ == "__main__":
    main()
