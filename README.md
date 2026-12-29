# OSCP target tool Sliver extensions

This repository contains native Sliver extension adapters for the target tools
in the OSCP workspace. It is separate from the signed Armory catalog. The
builder produces six packages: two Windows tool groups, one Linux tool group,
Sift, the cross-platform uploader, and the tools UI. The compiled extensions embed the
corresponding tool files. Tool commands stage and launch their tool;
`oscp-upload` only stages files. No `aka` setup or HTTP server is required.

## Quick start

Install `oscp-tool` once from the OSCP Armory. Select your Sliver session normally.
All Windows and Linux tool commands return their captured output directly:

```text
oscp-winpeas --timeout 900
oscp-sharpdpapi --timeout 120 -- credentials /password:EXAMPLE_PASSWORD
oscp-linpeas --timeout 900
```

Completed commands return decoded stdout/stderr plus the process exit code in
one output callback. Empty output is explicitly reported. This is completion
output, not continuous live streaming; stock Sliver requires no patch.

| Tool kind | Maximum wait before returning output |
| --- | --- |
| WinPEAS EXE/BAT, linPEAS, LSE | Ten minutes; use `--timeout 900` |
| Other tools, including SharpDPAPI, Rubeus, Snaffler and Sift | Thirty seconds; use `--timeout 120` |
| Ncat, ConPty, Powercat, pspy and the Linux agent adapter | 1.5 seconds for startup output; ongoing process logs remain available |

Sliver's timeout includes transfer/staging as well as this wait. Normal completed
runs require no separate output command. Arguments after `--` belong to the tool.

The complete log stays on the target. A tool still running after its wait limit
returns partial output with an explicit notice; it is not terminated. Console
output is capped at 4 MiB, with the full log path shown. A client timeout does not
cancel the child process. Recovery commands remain available for old/running logs:

```text
oscp-tool-output winpeas all
oscp-tool-status
```

For a long-running tool, read subsequent output with `oscp-tool use NAME`.
The reader, status helpers and upload-only command keep their existing behavior;
the uploader does not start tools. The separate Ligolo extension is unchanged.

**Install — Sliver console:**

```text
armory refresh --ignore-cache
armory install oscp-all --armory oscp-armory --force
```

This is a standard Armory extension; use your unmodified Sliver client.
If your Sliver version installs without registering the commands immediately,
reopen the client once. Installed extensions load at startup. No custom client,
server build, or repeated manual load is needed.

TAB suggestions use ordinary manifest argument choices. Reader actions are plain
arguments (`all`, `tail 40`), so they do not require custom client flags or parsing.
Completion display is controlled by the installed Sliver version.

## Upload the toolkit without running tools

**Sliver console:** install the uploader, select one session, and run:

```text
armory install oscp-upload --armory oscp-armory
use <SESSION_ID>
oscp-upload --timeout 300
```

The command selects the Windows or Linux amd64 bundle automatically and transfers
it through the existing Sliver session. It does not upload to other sessions or
start any bundled tools or agents. `oscp-upload --help` shows its help.

| Session OS | Included files | Destination |
| --- | --- | --- |
| Windows amd64 | All Windows target tools, DLL/config dependencies and wrappers, Sift, Ligolo agent | `%TEMP%\oscp-upload-windows-1.1.0` |
| Linux amd64 | linPEAS, LSE, pspy, Ligolo agent, toolkit README | `/tmp/oscp-upload-linux-<EUID>-1.1.0` |

Output includes `READY`, the expected file count and byte total, and the absolute
destination. A rerun checks regular files and expected sizes, reuses a complete
bundle, or repairs missing/truncated files. This is a size check, not a content
hash check. Existing tool commands keep their original staging directories.
Local controller programs, GUI tools, source trees, archives, and Hashcat are
not target-tool payloads and are excluded.

The Windows bundle includes Sift and is substantially larger than the Linux
bundle; allow a longer timeout for the initial transfer. Native local tests
cover both platforms using harmless fixtures; no live-session test is implied.
Source builds can also be installed with `extensions install <oscp-upload.tar.gz>`
and loaded with `extensions load <installed-package-directory>`.

## Install from Sliver

Add the [OSCP Armory](https://github.com/dimasma0305/oscp-armory) once. Then,
from the Sliver global prompt:

```text
armory install oscp-godpotato --armory oscp-armory
armory install oscp-snaffler --armory oscp-armory
armory install oscp-linpeas --armory oscp-armory
armory install oscp-sift --armory oscp-armory
```

The first two packages expose all 16 Windows target tool commands,
`oscp-tool-output`, and `oscp-tool-status`. The Linux package exposes four
tool commands, `oscp-linux-output`, and `oscp-linux-status`. Sift has its own
package and `oscp-sift-status` because its source executable is large.

Select a compatible session, then invoke a command. Tool arguments are one
quoted string after `--` when they begin with a dash:

```text
oscp-printspoofer -- '-c "cmd /c whoami"'
oscp-tool-status
oscp-tool-status oscp-printspoofer
oscp-tool-output oscp-printspoofer
oscp-linpeas
oscp-linux-status
oscp-linux-output oscp-linpeas
```

The command returns a process ID and writes output to the target's temporary
directory. The status command reports `RUNNING`, `FINISHED`, `UNTRACKED`, or
`NOT_STARTED`, plus the log path and size. `FINISHED` means the process exited;
it does not establish that the tool succeeded. Runs launched before status
tracking show `UNTRACKED`. The updated output reader follows unread pages and
offers `--all`, `--head`, `--tail`, and `--reset`. This
avoids waiting inside Sliver for long-running enumeration tools. Windows files are staged at
`%TEMP%\oscp-win-tools-1.0.1`; Linux files at `/tmp/oscp-linux-tools-1.0.1`.
Sift is staged separately at `%TEMP%\oscp-sift-1.0.1`.

## Build from local copies

The source repository does not include third-party tool binaries. Provide a
local `tools/` directory containing the files listed in `build.py`, including
`linux-oscp-kit/`, `ligolo-ng-0.9.2-linux/agent`, and
`ligolo-ng-0.9.2/agent.exe`. On Kali, install GCC,
MinGW-w64, binutils, and Minisign, then:

```sh
python3 build.py --tools /home/kali/OSCP/tools
python3 build.py --tools /home/kali/OSCP/tools --only upload
python3 build.py --tools /home/kali/OSCP/tools --only ui
python3 build.py --tools /home/kali/OSCP/tools --key ~/.config/oscp-toolbox-armory/minisign.key
```

The builder emits six `.tar.gz` packages and matching `.minisig` files in
`dist/`. The signing key remains outside the repository. The GitHub workflow
compiles the adapters with dummy tool files; it checks packaging without
publishing third-party binaries. Release assets are built and signed from the
local tool copies.
