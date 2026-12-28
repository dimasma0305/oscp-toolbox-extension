# Sliver client UI fix

Applies to BishopFox/sliver commit `6cf3ad78` (full base recorded in BASE_COMMIT).
Changes only client-side extension installation, command registration and completion.
No server, implant, listener or session changes are needed. The server's embedded
console needs a rebuilt server if used instead of sliver-client.

After applying this patch, `armory install` registers the installed commands in
that console immediately. Installed extensions also load on the next client launch.
Native manifest `flags` supply help and TAB completion; raw arguments still pass
through to the extension. Shared commands keep the newest package metadata.

Build offline from an unmodified checkout of the recorded base:

```sh
git apply /path/to/install-and-complete.patch
go test -mod=vendor ./client/command/extensions
CGO_ENABLED=0 go build -mod=vendor -trimpath -tags go_sqlite,client -ldflags '-s -w' -o sliver-client-easy ./client
```

This patch is GPL-3.0, like the upstream Sliver files it modifies. Keep upstream's
license and source notices. It does not install a binary or restart a console.
