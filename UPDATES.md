# Tool provenance and update behavior

`upstream-tools.json` maps every target-tool command to an automatic resolver, retained binary or locally maintained helper. `tool-versions.json` in each payload records what was actually packaged. A compatible official release means the latest stable GitHub release, not unreleased source features. Scripts without releases use the latest commit touching that official source path.

| Automatic | Official source |
| --- | --- |
| winPEAS, winPEAS BAT, linPEAS | peass-ng/PEASS-ng |
| LSE | diego-treitos/linux-smart-enumeration |
| LES | The-Z-Labs/linux-exploit-suggester |
| Syft, Grype (Linux amd64) | anchore/syft, anchore/grype |
| pspy | DominicBreuker/pspy |
| Mimikatz | gentilkiwi/mimikatz |
| GodPotato | BeichenDream/GodPotato |
| PrintSpoofer | itm4n/PrintSpoofer |
| SharpHound | SpecterOps/SharpHound |
| Snaffler | SnaffCon/Snaffler |
| PrivescCheck | itm4n/PrivescCheck |
| PowerUp | PowerShellMafia/PowerSploit |
| Powercat | besimorhino/powercat |
| ConPtyShell | antonioCoco/ConPtyShell |
| Ligolo agent, Linux and upload-only Windows copy | nicocha30/ligolo-ng |

Rubeus and SharpDPAPI have no implemented compatible official binary resolver. SharpGPOAbuse requires a matching source/dependency build. Windows Ncat lacks an implemented current standalone binary/dependency resolver. Sift's existing binary provenance is unestablished. These five stay `retained`, with local hashes, never `latest`. Show-SnafflerColor is a local helper. Adding a verified source build/resolver is required to upgrade these automatically.

## Integrity and caching

- Only configured official HTTPS GitHub repositories are queried. API authentication is confined to GitHub API requests.
- Metadata expires after six hours; `--refresh` rechecks immediately. Cached artifacts are checked against their recorded SHA-256 on every use. Changed asset identity/digest/size invalidates the cache.
- GitHub release digests are checked when available. `official-https-local-sha256` means HTTPS plus a locally recorded hash, not an independent publisher signature. Source commit IDs and local file hashes are recorded.
- Archive members are selected without extracting an arbitrary tree. Destination paths are bounded to `tools/`. Previous files are preserved by hash under `tools/.upstream-backups/`.
- Signed releases reject failed automatic resolvers. No compatible match is an explicit failure, not a guessed or silently stale update.
- Package stage identities include tool bytes and provenance. Updating a package cannot reuse the prior `.complete` marker merely because a new executable has the same size. Logs from older stages are preserved.

## winPEAS embedded regex compatibility

The official `20261229-3640a0af` executable still embeds a JWT rule using Python `(?P<name>...)` groups, which .NET rejects. Its source YAML is newer than the embedded YAML; downloading this official executable alone does not fix the reported error.

The updater preserves the official download in its cache and changes only embedded YAML named-group syntax to .NET `(?<name>...)`, padding trailing YAML whitespace to preserve resource length. No IL, entrypoint or privilege logic changes. Original/local hashes and transformation counts are recorded. Future signed/strong-named inputs requiring this change are rejected rather than invalidating signatures. If upstream removes the incompatible syntax, the transform becomes a no-op.

Verified locally using the actual assembly's YAML loader, regex compiler and search method: original 290 rules / 1 JWT failure; compatibility copy 290 / 0 failures, plus synthetic positive/negative JWT checks. The scanner entrypoint was not executed. This verifies this regression, not arbitrary scanner behavior on every target.

## Scheduled signed releases

LSE uses the released `lse.sh` with bundled CVE checks, not the raw unbundled source script. `lse_review.py` records SHA-256 hashes of the seven individually reviewed version/configuration checks from 4.14nw. Changed/new check bodies are omitted pending review; the output and provenance explicitly list omitted IDs. A missing bundle or no remaining reviewed checks stops the update. Current 4.14nw needs no byte transformation. This review gate does not freeze LSE's other upstream functionality or claim that every general enumeration test is passive.

Syft and Grype use official Linux amd64 release archives with GitHub-provided SHA-256 digests; the extracted binary has its own recorded hash. LES is source-pinned to the latest commit affecting its script. Releases package these artifacts into both the Linux command payload and `oscp-upload`, and `release_inputs.py refresh-zips` refreshes the transferable toolkit ZIP. The Grype DB is not embedded; use Kali to match target SBOMs or explicitly provide a DB on the target.

`.github/workflows/upstream-release.yml` runs daily or on demand. It verifies a previous signed, whitelisted build-input bundle, resolves upstreams, compares content fingerprints, runs harmless fixture and Windows regex tests, builds/signs new packages, then publishes only after tests. No release is created when input bytes are unchanged unless forced. The input bundle excludes cache, backups, keys and challenge data.

Required repository secret: `MINISIGN_PRIVATE_KEY`, an unencrypted Minisign key in an encrypted GitHub Actions secret, matching `release.pub`. No key has been uploaded by this change. The workflow fails clearly until configured. The existing key owner's approval is required before transferring it to GitHub. The seed release includes the signed input bundle; no live Sliver configuration is changed.

Normal Armory refresh/reinstall and a client reopen are still required to use a new release. Stock Armory cannot hot-replace tools inside an already-loaded extension on every invocation. The updater runs locally or in the publishing workflow, never as an extra target download stage.
