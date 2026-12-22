# 8i for Mac

The app runs `eighti node run` from `cli/8i` and shows its events. It lives in
the menu bar, so the Mac stays connected after the window closes. The node
program holds the key, the queue and the rules. See "Local nodes" in
`runtime/8i/README.md`.

`./build.sh` makes `dist/8i.app` and a disk image for Apple silicon, macOS 13 or
later. `swift test` checks how events change what is shown.

## Release

The `8i-mac` workflow builds and tests each pull request with an ad hoc
signature. macOS blocks such a build when it was downloaded.

A signed release is a manual run on `main`. It needs an environment named
`mac-release` with these secrets:

| Secret | Content |
| --- | --- |
| `DEVELOPER_ID_P12` | Developer ID Application certificate with its key, as base64 |
| `DEVELOPER_ID_PASSWORD` | Password of that file |
| `NOTARY_KEY` | App Store Connect API key, the text of the `.p8` file |
| `NOTARY_KEY_ID` | Key ID |
| `NOTARY_ISSUER` | Issuer ID |

The app does not update itself yet. A new version is a new download.
