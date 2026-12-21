# OSCP target tool Sliver extensions

This repository contains native Sliver extension adapters for the target tools
in the OSCP workspace. It is separate from the signed Armory catalog. The
release has four signed packages: two Windows tool groups, one Linux tool group,
and Sift. The compiled extensions embed the corresponding tool files; invoking
a command extracts them to the selected target's temporary directory and starts
the tool. No `aka` setup or manual toolkit upload is required.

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
tracking show `UNTRACKED`. The output reader returns the latest 256 KiB. This
avoids waiting inside Sliver for long-running enumeration tools. Windows files are staged at
`%TEMP%\oscp-win-tools-1.0.1`; Linux files at `/tmp/oscp-linux-tools-1.0.1`.
Sift is staged separately at `%TEMP%\oscp-sift-1.0.1`.

## Build from local copies

The source repository does not include third-party tool binaries. Provide a
local `tools/` directory containing the files listed in `build.py`, including
`linux-oscp-kit/` and `ligolo-ng-0.9.2-linux/agent`. On Kali, install GCC,
MinGW-w64, binutils, and Minisign, then:

```sh
python3 build.py --tools /home/kali/OSCP/tools
python3 build.py --tools /home/kali/OSCP/tools --key ~/.config/oscp-toolbox-armory/minisign.key
```

The builder emits four `.tar.gz` packages and matching `.minisig` files in
`dist/`. The signing key remains outside the repository. The GitHub workflow
compiles the adapters with dummy tool files; it checks packaging without
publishing third-party binaries. Release assets are built and signed from the
local tool copies.
