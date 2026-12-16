---
name: start
description: Start a unit of work the agreed way — tie it to an issue and the iteration goal, check the decisions it depends on, and create the same short-lived branch from fresh origin main in every module it touches. Use when the user begins a task, feature, fix or spike ("이거 작업 시작", "새 기능 하자", "이 이슈 하자"), before the first code change.
---

# start

Tool: `ws` (on PATH when the collab plugin is enabled; otherwise `./ws` at the workspace root or `"${CLAUDE_SKILL_DIR}/../../bin/ws"`). Rules: the workspace `CONVENTIONS.md` branching section (or the project's equivalent) and its decision record.

## Steps

1. **What and why.** Get the issue number (story / bug / spike) from the tracker in `ws links --json` → `issues` (default: the Git host's issues; with an `mcp` tracker such as Linear or Jira, read or search the issue through that MCP server). If there is none, draft the issue text (goal, acceptance criteria, out of scope) for the user to create — do not invent a number. Name the iteration goal from `status.md` it serves; if it serves none, say so and ask whether to do it now.
2. **Size.** If it will not fit one MR merged within a day or two, propose a split into issues and start with the first slice.
3. **Decisions.** Find records it depends on (`ws decisions`). If a needed cross-module decision is `Proposed` or missing, stop: settle it first with `/collab:decide` (its own MR in the workspace repo), or reshape the work so it does not depend on it.
4. **Modules.** If the work needs a repository or resource that is not in `workspace.toml`, stop and bring it in with `/collab:add` first (its own issue). List the modules the change touches (`ws status` shows each module's kind and work: code, design, doc). For **link modules** (git-outside: Figma, Notion …) the work happens in that tool; read the current state through its MCP server and name the owner. Its branch and review request go in the workspace repo (`ws branch` does this automatically) and, for contract changes, the merge order (provider first, backward compatible; consumer second).
5. **State.** `ws status --fetch` and `ws check`. A module with uncommitted changes on a protected branch: ask whether those changes belong to this work (then `git switch -c <branch>` there, which carries them) or must be stashed by the user. Never discard changes.
6. **Branch.** `ws branch <type>/<issue>-<slug> <modules…>` (add `--workspace` if decision records or docs in the workspace repo change too). Types: feat, fix, docs, refactor, chore, spike, hotfix. Lowercase, hyphens.
7. **Plan out loud** in a few lines: what changes in each module, how it will be verified (`ws review <module>` lists the checks for its kind of work: lint/test for code, design and accessibility checklists for design, document review for docs), what cannot be verified.

MCP: a module or tracker that names an `mcp` server (`ws links --json`) is read through that server's tools when it is connected in this client (Figma, Notion, Google Drive, Linear, Jira …). Find the matching tools by the server name, follow `mcp_hint`, and cite what you read (file/page, version or modified time). If the server is not connected, say so, give the links, and ask the user to check or paste; never guess the content. Read-only unless the user asks for a write (e.g. a comment).

Then work on the branch. If, while working, the approach departs from a decision or the planned scope, stop and tell the user right away rather than at MR time; record it with `/collab:decide` or in `status.md` on the workspace branch of the same name. Commit only when the user asks (small commits that each build). Never commit on a protected branch; the guard hook will refuse anyway.
