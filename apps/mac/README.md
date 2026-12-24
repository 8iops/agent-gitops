# 8i for Mac

The app runs `eighti node run` from `cli/8i` and shows its events. It lives in
the menu bar, so the Mac stays connected after the window closes. The node
program holds the key, the queue and the rules. See "Local nodes" in
`runtime/8i/README.md`.

8i prefers a standalone CLI. Without one it uses the program inside the ChatGPT or
Claude desktop app. Claude's desktop sign-in does not cover that program, so it
needs its own sign-in, which the app offers. Antigravity needs `agy`.
A finished Codex or Claude task can be opened in the vendor's desktop app.

The window also shows the hosted agents and other computers that the owner has in Hive.
It gets names, times and task counts for them with the node token.

You can write to an agent in the window. A local one runs the message at once in the task
folder. Typing it is the approval, and nothing about it goes to Hive. For a hosted agent
you sign in with your own account in the browser (`cli/8i/src/node_cloud.rs`, OAuth with
PKCE through the official Rust MCP SDK). It uses the same service as the 8i plugin for
Claude. The tokens stay in memory, so a CLI on this Mac cannot read them from a file, and
you sign in again after 8i restarts. Agents on your other computers open in Hive.

It also lists the conversations that the Codex, Claude, Antigravity and Grok Build apps
keep on this Mac. `cli/8i/src/node_sessions.rs` reads them: Codex through `codex
app-server`, the others with the `franken-agent-detection` library. The text goes to this
window only. It is never uploaded, and nothing is written to the folders of those apps.

The window shows `Page/` in a web view. The comb, the stylesheet and the reply view come
from `runtime/8i/cmd/8i/hive`, so a change there reaches both the hosted page and the
next build of the app. The page loads nothing from the network. It can only ask for the
actions in `Page.swift`, and the app itself confirms before it stops asking for approval.

`./build.sh` makes `dist/8i.app` and a disk image for Apple silicon, macOS 13 or
later. It needs Xcode 15 or later and Rust 1.91 or later.

`./check.sh` runs the Swift tests, builds the app, pairs it with a fake service on
127.0.0.1 and checks that a task waits for approval. It uses a temporary home
folder, so it does not touch a real pairing. Quit 8i first. Run it before you open
a pull request that changes `apps/mac` or `cli/8i/src/node*`, and put the result in
the pull request. GitHub Actions does not build the app.

## Release

Build on a Mac that has a Developer ID Application certificate in its keychain
(Xcode > Settings > Accounts > Manage Certificates). Store the notary credentials
once. The command asks for them and keeps them in the keychain:

```sh
xcrun notarytool store-credentials 8i-notary
```

Then, on a clean checkout of `main`:

```sh
./check.sh
VERSION=0.1.0 BUILD_NUMBER=1 NOTARY_PROFILE=8i-notary \
  SIGN_IDENTITY="Developer ID Application: NAME (TEAMID)" ./build.sh
gh release create 8i-mac-v0.1.0 dist/*.dmg dist/SHA256SUMS --prerelease \
  --target "$(git rev-parse HEAD)" --title "8i for Mac 0.1.0" \
  --notes "Preview. Apple silicon, macOS 13 or later."
```

Without `SIGN_IDENTITY` the app gets an ad hoc signature. It runs on the Mac that
built it, and macOS blocks it on others.

Xcode Cloud is a later option. It needs an Xcode project with a shared scheme and
an App Store Connect app record, and this app is a Swift package without either.

The app does not update itself yet. A new version is a new download.
