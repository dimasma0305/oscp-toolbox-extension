# OSCP target tool extensions

Six standard Sliver Armory packages wrap Windows and Linux amd64 target tools. They embed their payloads; the selected session needs no download server. Sliver itself is unchanged.

## Install or update

**Sliver console:**

```text
armory refresh --ignore-cache
armory install oscp-all --armory oscp-armory --force
```

Reopen the client after updating so it loads the new extensions. An already-loaded extension keeps its old embedded tools until reloaded. The separate Ligolo extension has its own release cycle.

## Run tools

**Sliver console, selected session:**

```text
oscp-winpeas
oscp-sharpdpapi --timeout 120 -- credentials /password:EXAMPLE_PASSWORD
oscp-linpeas
oscp-tool versions
```

Arguments after `--` belong to the tool. Commands return decoded stdout/stderr and exit status in one completion callback, up to 4 MiB. The full log stays on the target. This is completion output, not continuous streaming.

| Tool | Maximum completion wait |
| --- | --- |
| WinPEAS EXE/BAT, linPEAS, LSE, LES, Syft, Grype | 20 seconds, then returns current output while the detached scan and log continue |
| Other short tools, including SharpDPAPI, Rubeus, Snaffler, Sift | 30 seconds; use `--timeout 120` |
| Ncat, ConPty, Powercat, pspy, Linux agent adapter | 1.5 seconds; then startup output and retained process log |

Sliver's timeout includes transfer and staging. Long scanners deliberately return before stock Sliver's 60-second default RPC deadline. Run `oscp-linpeas` again while LinPEAS is active to follow the same process instead of starting a duplicate. A client timeout does not terminate the child process. Timeout zero is not an infinite cancellable run. Stock extension callbacks provide no Ctrl+C cancellation channel.

For incomplete or old runs:

```text
oscp-tool-status
oscp-tool-output winpeas all
oscp-tool use winpeas
```

`oscp-tool` also provides ordinary positional actions and completion choices. Command registration and TAB display follow the installed stock Sliver version.

## Linux CVE reports and package inventory

**Sliver console, selected Linux amd64 session:**

```text
oscp-les --timeout 300
oscp-lse --timeout 300 -- -i -p 0 -l 2 -s cve
oscp-syft --timeout 300 -- dir:/ -o syft-json=/tmp/oscp-sbom.json -o syft-table
oscp-tool-output syft all
download /tmp/oscp-sbom.json ./output/host-sbom.json
```

Repeat a scanner command while it is active to follow the same run. Arguments on a follow call do not start another scan; wait for completion before changing the scan. Plain `oscp-syft` scans `/`, saves `sbom.json` in its printed stage directory and prints a table. For large filesystems choose a smaller `dir:/PATH`. Only readable files are inventoried. The initial extension transfer now includes two substantial binaries; allow `--timeout 300` for transfer/staging even though the execution wait is bounded.

**Local Kali**, use the same official Grype binary from the toolkit:

```sh
/home/kali/OSCP/tools/linux-oscp-kit/grype db update
/home/kali/OSCP/tools/linux-oscp-kit/grype sbom:output/host-sbom.json -o json > output/host-grype.json
/home/kali/OSCP/tools/linux-oscp-kit/grype sbom:output/host-sbom.json -o table > output/host-grype.txt
cat output/host-grype.txt
```

This keeps the vulnerability database on Kali. `oscp-grype -- sbom:/tmp/oscp-sbom.json` is also available **on the target**, but needs network access to obtain its DB or a DB previously imported with `oscp-grype -- db import /PATH/DB.tar.zst`. With no arguments it prints guidance and does not download a DB or scan the target. `GRYPE_DB_AUTO_UPDATE=false` supports offline use only when a usable DB already exists. SBOM/report paths belong to whichever host runs the command. Target stdout/stderr are retained in the tool log; explicit output files are separate and must be downloaded normally.

LES uses Bash and reports candidates by default; no fetch flags are added and no suggested exploit is run. LSE comes from the official bundled release. Its seven reviewed CVE checks query versions/package metadata and, for PwnKit, the SUID mode. New or changed check bodies are omitted pending review, listed in provenance and at runtime. The upstream development check for CVE-2026-31431 actively exploits a bug and is not included in this enumeration package. General LSE tests can invoke system utilities and create temporary files; this is not a claim that the whole script is passive. Defaults use noninteractive mode and disable its process-monitor delay.

Scanner findings are candidates, not proof of exploitability: verify distro backports, package identity, required configuration and privileges. These integrations do not establish exam permission.

## Upload without running tools

**Sliver console, selected session:**

```text
oscp-upload --timeout 300
```

The command stages Windows or Linux tools, dependencies, wrappers, Ligolo agent and `tool-versions.json`, then prints `READY`, the directory, count and byte total. It never starts the tools. Local controller/GUI programs and Hashcat are excluded.

Staging paths contain the package version and a fingerprint of input filenames and SHA-256 hashes:

- Windows tools: `%TEMP%\oscp-win-tools-<version>-<fingerprint>`
- Linux tools: `/tmp/oscp-linux-tools-<version>-<fingerprint>`
- Uploader: `%TEMP%\oscp-upload-windows-<version>-<fingerprint>` or `/tmp/oscp-upload-linux-<EUID>-<version>-<fingerprint>`
- Sift has a separate content-addressed stage.

Changed bytes, including same-size updates, produce a new directory. Prior files/logs remain available. Within an unchanged stage, repair checks file existence and size; it does not detect arbitrary same-size target-side tampering.

## Official upstream updates

Builds automatically resolve compatible official releases or source revisions with a six-hour metadata cache. Asset hashes are verified where supplied; exact versions, URLs, upstream/local hashes and transformations are recorded. `oscp-tool versions` displays the packaged inventory after staging.

Eighteen entries update automatically. Rubeus, SharpDPAPI, SharpGPOAbuse, Windows Ncat and Sift currently retain their local binaries with explicit limitations; the formatting helper is local source. They are not advertised as latest. See [UPDATES.md](UPDATES.md).

The daily release workflow checks for changed upstream input bytes and publishes a signed release after tests. It needs the repository signing secret and a previous signed input bundle. Until the secret is configured, unattended publishing stops explicitly. It never modifies live sessions or hot-updates loaded extensions.

## Build

**Local Kali, source directory:**

```sh
python3 update_tools.py --tools /home/kali/OSCP/tools --refresh --strict
python3 build.py --tools /home/kali/OSCP/tools --out dist --strict-updates
python3 build.py --tools /home/kali/OSCP/tools --out dist --no-update-tools
```

Provide the retained tools/dependencies listed in `build.py`; the source repository contains no tool binaries. `--no-update-tools` is an explicit offline build. `--version MAJOR.MINOR.PATCH` sets every package version. `--key PATH` signs releases; signing keys stay outside source. Signed online builds fail if an automatic resolver is unavailable.

Build dependencies: Python 3, GCC, MinGW-w64/binutils and Minisign. CI compiles harmless fixtures and verifies output, upload staging, cache integrity and same-size update invalidation on Linux and Windows. Scanner entrypoints are never run by those tests.
