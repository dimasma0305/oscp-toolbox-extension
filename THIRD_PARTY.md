# Third-party tools

Release assets embed tools from their respective upstream authors, who retain their copyrights and licenses. The source repository contains adapter code, metadata and local formatting helpers, not third-party tool binaries. Review each upstream license before redistribution.

Compatible official release/source files are resolved by `upstream-tools.json`. Retained binaries are explicitly identified in `tool-versions.json`; retention does not establish upstream freshness or provenance. See UPDATES.md for integrity modes and limitations.

winPEAS can carry a documented resource-only compatibility transformation from Python named regex groups to .NET syntax. It must not be described as an unmodified official executable. Its original and transformed hashes are recorded; no executable logic is patched.

Tools include PEASS-ng, linux-smart-enumeration, pspy, Ligolo-ng, Mimikatz, Rubeus, SharpDPAPI, SharpGPOAbuse, SharpHound, Snaffler, GodPotato, PrintSpoofer, PowerUp, PrivescCheck, ConPtyShell, powercat, Ncat and Sift.
