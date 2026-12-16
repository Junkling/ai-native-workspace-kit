---
name: sync
description: Bring the local workspace in line with the shared git state (modules from workspace.toml, optionally pinned by workspace.lock) and brief the user on open decisions and status before work starts. Use when starting work, after pulling the workspace repo, when the user says "최신화", "동기화", "버전 확인", or when modules look out of date.
---

# sync

Workspace root = the nearest folder upward with `workspace.toml`. Tool: `ws` (on PATH when the collab plugin is enabled; otherwise `./ws` at the workspace root or `"${CLAUDE_SKILL_DIR}/../../bin/ws"`).

## Steps

1. `git -C <root> pull --ff-only` for the workspace repo itself if it has a remote and no local changes. Report if it cannot fast-forward; do not merge or rebase on your own.
2. `ws status --fetch` and show the table, then `ws check` (work on a protected branch, branch names, branches behind main or open for days).
3. Ask nothing and change nothing in modules with local changes; `ws sync` skips them and says so. Otherwise:
   - default: `ws sync` (fast-forward each module's branch);
   - if the user wants the exact recorded state (reproducing a log entry, a release, a bug report): `ws sync --locked`, and tell them modules are now on detached commits.
4. **Merged drift:** `ws drift --merged` (changes merged since `workspace.lock`). For merged work that touched contracts, decision-linked files or scope without a matching workspace change (no `WS-NNNN`, no workspace MR), tell the user and propose the workspace fix on a `docs/<issue>-reconcile-…` branch (`/collab:decide`, `status.md`). Then offer `ws lock` in that MR.
5. `ws link` if any module has `uses` and its settings are missing, so Claude Code in that module can read the related modules.
6. **Link modules** (git-outside work such as Figma files or Notion docs; `ws links --json`): for each one with `mcp`, read its current state (last modified, version history, changed pages/frames) and note what changed since the newest file in `log/`, especially anything that departs from Accepted decisions or `status.md`. MCP: a module or tracker that names an `mcp` server (`ws links --json`) is read through that server's tools when it is connected in this client (Figma, Notion, Google Drive, Linear, Jira …). Find the matching tools by the server name, follow `mcp_hint`, and cite what you read (file/page, version or modified time). If the server is not connected, say so, give the links, and ask the user to check or paste; never guess the content. Read-only unless the user asks for a write (e.g. a comment).
7. Brief: the iteration goal at the top of `status.md` first, then read `status.md` and `ws decisions --open`; list what is pending, which decisions touch the modules the user is about to work on, and anything that changed since the newest file in `log/`.
8. Never push, never reset or discard local changes, never switch a dirty module's branch.
