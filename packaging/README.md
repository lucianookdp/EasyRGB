# Releasing, winget and code signing

Notes for the maintainer.

## Release

1. Set the version in `app/rgb_controller.py` (`VERSION`) and `app/mcp_server.py`, and rewrite `release-notes.md`
   and its translations (`release-notes.<language>.md`, shown in the app)
   (tests check both).
2. `git push origin main` and wait for **Test and build** to pass. If it fails, fix it before going on.
3. `git tag vX.Y.Z` and `git push origin vX.Y.Z`. The workflow builds, then publishes the release with
   `release-notes.md`. Don't push the same tag again: it would replace the published files.
4. Check the release page: `EasyRGB-Setup.exe`, `EasyRGB-windows.zip` and the notes. Install it once.
5. Send the new version to winget (below).

## winget (`winget install lucianookdp.EasyRGB`)

1. Publish the release first (the CI attaches `EasyRGB-Setup.exe`).
2. Download that exact `EasyRGB-Setup.exe` and run
   `python tools/winget_manifest.py <version> path/to/EasyRGB-Setup.exe`.
   It writes `packaging/winget/<version>/` (version, installer and locale manifests, with the SHA-256).
3. Check it locally: `winget validate packaging/winget/<version>` and
   `winget install --manifest packaging/winget/<version>` (needs `winget settings --enable LocalManifestFiles`).
4. Submit: `wingetcreate submit packaging/winget/<version>` (opens the PR to microsoft/winget-pkgs), or fork
   winget-pkgs and add the folder under `manifests/l/lucianookdp/EasyRGB/<version>/`.
5. Later versions: `wingetcreate update lucianookdp.EasyRGB --version <v> --urls <Setup url> --submit`.

Unsigned installers are accepted, but Microsoft's validation may flag them for manual review.

## Code signing (removes the SmartScreen "Unknown publisher" warning)

- **SignPath Foundation** (free for open-source): apply at signpath.org with the public repo. They sign builds
  made by GitHub Actions, so the release workflow gets a signing step that uploads the exe and Setup and waits for
  the signed files. Requirements: OSI license (GPL-3.0-or-later ok), reproducible CI build, a code-signing policy in the README.
- **Azure Artifact Signing** (formerly Trusted Signing, paid): individuals only in the USA and Canada, companies also in
  the EU and the UK, so it doesn't fit a maintainer in Brazil.
- **Classic OV/EV certificate** (US$200-400/year, hardware token): works, but is the most expensive and hardest
  to use in CI.

Sign both `EasyRGB.exe` (before Inno Setup packs it) and `EasyRGB-Setup.exe` (Inno's `SignTool=` directive).
No certificate removes the SmartScreen warning at once: reputation grows with downloads, and signing every release with
the same identity lets it carry over to the next one.
