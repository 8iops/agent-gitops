# 8i for Mac

## Local Companion

Build with `bash apps/mac/Companion/build.sh` on the destination Mac. This creates a separate, locally signed menu bar app in `apps/mac/dist`. Keep the store app installed and quit it before starting Companion. The worker opens the existing pairing in place under the same exclusive lock. It never copies the key or signs in to a desktop account. The menu shows CLI status and opens each CLI’s own sign-in. Review incoming tasks there before execution in `~/8i`. Quit Companion before returning to the store app.

The worker prefers the Codex and Agy binaries bundled with ChatGPT and Gemini. It reports version and optional login and process flags only after a server acknowledges inventory support. A running desktop process alone does not establish CLI sign-in.

## Desktop app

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

The list on the left holds every conversation: hosted agents, conversations that the
Codex, Claude, Antigravity and Grok Build apps keep on this Mac, and coordinated work.
`cli/8i/src/node_sessions.rs` reads the local ones: Codex through `codex app-server`, the
others with the `franken-agent-detection` library. The text goes to this window only. It
is never uploaded, and 8i writes nothing to the folders of those apps itself.

You can write to an agent in the window. A local one runs the message at once. Typing it
is the approval, and nothing about it goes to Hive. In an open Codex or Claude
conversation it goes on with that conversation, in its folder. For a hosted agent you sign
in with your own account in the browser (`cli/8i/src/node_cloud.rs`, OAuth with PKCE
through the official Rust MCP SDK). It uses the same service as the 8i plugin for Claude.
Agents on your other computers open in Hive.

The sign-in is kept in the Keychain, but only in an app that is signed by a team: the
Keychain then gives it to 8i alone. With an ad hoc signature it stays in memory, so you
sign in again after 8i restarts.

To coordinate several agents, write a goal and choose a lead and members
(`cli/8i/src/node_swarm.rs`). The lead, a local agent, splits the goal without changing
anything. You edit the plan and approve it. Steps that do not depend on each other then
run at the same time, a later step gets the results it needs, and the lead writes the
summary. A restart never runs a step again by itself.

The window shows `Page/` in a web view. The comb, the stylesheet and the reply view come
from `runtime/8i/cmd/8i/hive`, so a change there reaches both the hosted page and the
next build of the app. The page loads nothing from the network. It can only ask for the
actions in `Page.swift`, and the app itself confirms before it stops asking for approval.

The menu item "用量（CodexBar）" opens [CodexBar](https://github.com/steipete/CodexBar) (MIT), which
shows the limits of Codex, Claude and other providers in the menu bar. A CodexBar that you
installed yourself is used first. Otherwise 8i opens the one it carries. It needs macOS 14.
That one is built from the submodule `apps/mac/CodexBar`, without its own updater and
widgets. To update it, check out a newer release tag in the submodule and commit that.

`brand/render_icons.py` draws the app icon and the web icons.

`./build.sh` makes `dist/8i.app` and a disk image for Apple silicon, macOS 13 or
later. It needs Xcode 26 or later and Rust 1.91 or later.

`EIGHTI_VARIANT=STORE ./build.sh` makes the App Store build instead: sandboxed, without
CodexBar and without the agents on this Mac. It runs `eighti node account`, which needs
no pairing: it makes no key, looks for no CLI and never calls the node service. It may listen on a port only for the answer
of the browser sign-in, and that socket is bound to 127.0.0.1.

`./check.sh` runs the Swift tests, builds the app, pairs it with a fake service on
127.0.0.1 and checks that a task waits for approval. It uses a temporary home
folder, so it does not touch a real pairing. Quit 8i first. Run it before you open
a pull request that changes `apps/mac` or `cli/8i/src/node*`, and put the result in
the pull request. GitHub Actions does not build the app.

## Release

Build on a Mac that has a Developer ID Application certificate in its keychain
(Xcode > Settings > Accounts > Manage Certificates; only the Account Holder can make one).
This is the website build. The sandbox of the App Store build stops 8i from starting your CLIs.

One App Store Connect team key (Users and Access > Integrations, role App Manager) serves
both the notary service and the [`asc`](https://asccli.sh) command line tool. Keep the
`.p8` file in `~/.appstoreconnect/private_keys`, readable only by you, and store it once:

```sh
xcrun notarytool store-credentials 8i-notary --key KEY.p8 --key-id KEY_ID --issuer ISSUER_ID
```

The updates need a key as well. It is in the login keychain of the build Mac under the
account `fyi.8i.mac`, made once with Sparkle's `generate_keys`. `bundle.sh` holds the public
half. Keep a backup of the private half: without it no installed app can be updated safely.

Then, on a clean checkout of the newest `main`:

```sh
SIGN_IDENTITY=CERTIFICATE_SHA1 ./release.sh 0.8.0 24 ~/notes.md
```

It checks, builds, signs, notarizes, signs the update and uploads a draft release. The build
number must be higher than every earlier one, also those of the App Store build. Publish the
draft on GitHub. That starts the Pages workflow, where `operations/mac/download.py` puts the
newest published version on [8i.fyi/mac](https://8i.fyi/mac/) with its update feed.

[Sparkle](https://sparkle-project.org) (MIT) then offers it in every installed app: once a day,
or with "检查更新…" in the menus. `helpers.sh` gets its pinned release. The App Store build does not
contain it.

`security find-identity -v -p codesigning` shows the SHA-1 of each certificate. The name
works too, unless the keychain holds two certificates with the same name.

Without `SIGN_IDENTITY` the app gets an ad hoc signature. It runs on the Mac that
built it, and macOS blocks it on others.

### Xcode Cloud

App Store Connect can do the same build in Xcode Cloud: `8i.xcodeproj` has the shared scheme
`8i`, and `ci_scripts/ci_post_clone.sh` installs Rust and builds the helpers. The workflow
needs an Archive action for macOS and the Notarize post-action. The result is a notarized
app with a Developer ID signature, to download from the build's artifacts. It is not a
Mac App Store build.
