# Agent environments

One directory is one environment an agent can open. The definition does not say where it runs: the provider is a command-line choice.

| Directory | For |
| --- | --- |
| `dev` | git, Python 3.13, Go, pytest, ruff, and symbol lookup for both languages |
| `browser` | Chromium on a desktop, driven through MCP or `xdotool`, with a page to watch it |

## Open one

[Harbor](https://github.com/harbor-framework/harbor) starts the environment. Change `-e` to change the provider:

```sh
pip install -r environments/requirements.txt
harbor task start-env -p environments/dev -e docker
harbor task start-env -p environments/dev -e opensandbox   # OPENSANDBOX_DOMAIN, OPENSANDBOX_API_KEY
```

`harbor environment list` shows the other providers. Only Docker and OpenSandbox are tested here. Harbor sends usage data unless `HARBOR_TELEMETRY=off` is set.

## What is in a directory

- `task.toml`: the image, resources, unprivileged user and MCP tools. Secrets appear by name only, as `${NAME}`.
- `environment/`: how the image is built.
- `tests/`: what must work on every provider.

Keep cluster names, private addresses and organization logins out of all three.

## Rules learned from running on two providers

- Leave `USER` out of the image and name the user in `task.toml`, by number. OpenSandbox can step down from root but not back up, and it does not look names up.
- Publish the image before using a remote provider. Some, such as OpenSandbox, cannot build one.
- Do not rely on the image's start command. Providers replace it, so services start on first use.

## Check

```sh
docker build -t ghcr.io/8iops/env-dev:latest environments/dev/environment
environments/check.sh dev
```

The `agent-environments` workflow starts by hand only. It runs the same check for one environment, and on `main` it then publishes the image. This starts the same image and manifest on plain Docker and on a local OpenSandbox server, then runs `tests/` on both.

## Symbol lookup

`code-lookup [DIRECTORY]` is an MCP server over stdio with three read-only tools: find a symbol, find its references, list a file's symbols. It reads the working copy, so uncommitted edits count. The first question about a whole repository is slow: about 40 seconds for this one on two CPUs.

## Browser and desktop

`browser` is an MCP server over stdio that drives Chromium. `desktop` starts the screen without it. Both use the same screen, so `xdotool` and `scrot` see what the browser shows.

To watch or take over, forward port 6080 through your provider and open `/vnc.html`. The page has no password and listens on loopback only, so do not publish the port.

Chromium runs without its own sandbox because most providers forbid what it needs. The environment is the boundary: do not put secrets in one that opens untrusted pages.
