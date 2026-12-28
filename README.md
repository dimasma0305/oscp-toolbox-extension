# OSCP target tool Sliver extensions

This repository contains native Sliver extension adapters for the target tools
in the OSCP workspace. It is separate from the signed Armory catalog. The
builder produces six packages: two Windows tool groups, one Linux tool group,
Sift, the cross-platform uploader, and the tools UI. The compiled extensions embed the
corresponding tool files. Tool commands stage and launch their tool;
`oscp-upload` only stages files. No `aka` setup or HTTP server is required.

## Read output and select a run

**Sliver console — install from OSCP Armory:**

```text
armory refresh --ignore-cache
armory install oscp-tool --armory oscp-armory
```

For a source build, install and load the local package instead:

```text
extensions install /home/kali/OSCP/resources/armory/toolbox-extension/dist/oscp-tool.tar.gz
extensions load /home/kali/.sliver-client/extensions/oscp-tool
```

Accept replacement of the existing output/status commands when prompted. This
package adds `oscp-tool` for Windows/Linux amd64 and updates the generic reader
commands. Install copies files; load makes commands available in the current
console. The signed release is also available through the separate OSCP Armory catalog.

**Selected Sliver session:**

```text
oscp-tool
oscp-tool use winpeas
oscp-tool output
oscp-tool output --tail 40
oscp-tool output --all
oscp-tool path
```

The list hides tools without runs. Select by its displayed number or short name
(`winpeas`/`linpeas`); TAB completes action and tool names. `use` shows the run's
output, up to 4 MiB, and advances its read position. Subsequent `output` calls
read new data in 64 KiB pages. Selection and cursors stay inside the loaded
extension in the selected session, not a global client preference.

`output --head 40`, `--tail 40`, and `--all` are previews; they do not advance the
normal reader. `--reset` replays its first page. `--wait 10` waits up to ten
seconds for new data; output is returned at command completion, not streamed.
Use `list --all` for unused tools and `path` for the raw log and a Loot command.
`oscp-tool --help` and `oscp-tool help` describe these options. A native arrow-key
picker needs Sliver client UI support; this extension uses names/IDs and TAB.

The reader sends a single complete, NUL-terminated callback, decodes UTF-16 logs,
and preserves Unicode across pages. A caught-up reader explicitly says there is
no new output. Logs are retained on the target. `FINISHED` means the process
exited, not that the tool succeeded. The new reader works with existing logs;
there is no need to rerun winPEAS just to read its output.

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
