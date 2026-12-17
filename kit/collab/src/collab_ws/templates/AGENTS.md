# AGENTS.md

Guidance for coding agents (Claude Code, Codex and others) working in this workspace. This file is the source; `CLAUDE.md` holds only `@AGENTS.md` so Claude Code reads the same text. Claude Code also loads it when started inside any module folder below. Codex stops at the git root, so inside a module it does not see this file; the collab session-start hook then prints where it is and its Hard rules. Each module's own guide adds module rules on top.

Skills are written `/collab:<name>` (Claude Code plugin); in Codex call them `$collab-<name>` (installed by `ws codex install`).

## What this is

The workspace repository for {{project}}. It holds what spans modules: shared rules, cross-module decisions, current status and session handoffs. Code lives in the module repositories, cloned inside this folder and ignored by this repo (`workspace.toml` lists them):

{{one line per module: `name/`: role. Who calls whom. Contract doc.}}

Sources of truth, in order: module code and its guide (`AGENTS.md`, or `CLAUDE.md` until migrated) for how a module works; `decisions/` for what was decided across modules and why; `status.md` for what is open.

## Commands

Requires git and Python ≥ 3.11 (stdlib only).

```bash
./ws sync              # clone missing modules, fast-forward existing ones (skips modules with local changes)
./ws sync --locked     # check every module out at the commit in workspace.lock
./ws status [--fetch]  # branch, commit, local changes, ahead/behind, lock match per module
./ws lock              # write current module HEADs to workspace.lock
./ws link              # let Claude Code in each module see the modules in its `uses`
./ws decisions --open  # list Proposed decisions
./ws branch <type>/<issue>-<slug> <modules…>   # same work branch from fresh origin main
./ws check             # protected-branch work, branch names, stale branches
./ws guard             # local pre-commit/pre-push hooks in every repo
./ws drift [--merged]  # plan/decision/contract drift signals, approver candidates
./ws forge             # GitHub or GitLab per repo: PR/MR commands, template path, protection settings; --links: changed files pinned to the commit, for the MR overview; --setup [--install]: install/check glab or gh, login, templates, repo settings
./ws links             # git-outside modules (Figma, Notion …): links, the MCP server to read them with, owners; issue tracker
./ws review <module>   # checks for that module's kind of work (code: lint/test, design: design + a11y checklists, doc: doc review), template, approver candidates
./ws mcp               # the read commands above as an MCP server (stdio) for clients without a terminal; --print-config
```

Module commands are in each module's guide.

## How to work here

At the start of a session, read the iteration goal and the rest of `status.md`, and the decisions that touch the modules you will change.

Every change goes branch → review request (GitLab MR / GitHub PR; `ws forge` says which) → review + CI → main, in every repo including this one: `/collab:start` (issue, goal, decisions, `ws branch`) → commit on the branch → `/collab:mr` (checks from `ws review <module>`: lint/tests for code, checklists with evidence for design and docs; self-review, drift, approvers, matching template, draft on request) → a human reviewer approves and merges (squash). Self-review is never an approval. The review request's description is a standalone overview: a 요약 a reviewer can judge from, the gist per group of changes, and every changed file linked at the pushed commit (`ws forge <module> --links`); no template placeholders left. Branch names: `<type>/<issue>-<slug>`, same name in every module of one piece of work; merge provider before consumer for contract changes.

| Kind | Place |
|---|---|
| Rule or design only one module needs | that module's guide / `docs/` |
| Decision affecting more than one module, or a contract between them | `decisions/NNNN-*.md` (`/collab:decide`) |
| Open question, next task, unverified item | `status.md` |
| A module that must join mid-way | `/collab:add`: `ws add` (incoming) → joining decision → `ws ready --promote` (active) |
| What a session did and left open | `log/YYYY-MM-DD-topic.md` (`/collab:handoff`) |
| Work that lives outside git (design files, planning docs, research) | a link module in `workspace.toml` (`kind = "link"`, `work`, `links`, `mcp`, `owners`); its review request goes in this repo with the design/doc template |

Plan drift (the project's branching rules): code moves in module repos, plans and decisions move here, and they must not drift apart.

- Before every push or MR, run `./ws drift` (signals: contract docs, files a decision points to, migrations, deploy, env, other branches touching the same files). Read the diff against the linked decisions, `status.md` and contract docs, and state what differs from the plan.
- If anything differs, fix the workspace on a workspace-repo branch with the same name, in the same piece of work: a new `Proposed` record to replace an Accepted decision you deviated from (the module MR waits until it is Accepted), an edit to a Proposed record, `status.md` for scope or goal changes, the contract doc for interface changes. Link the workspace MR and module MRs both ways.
- If nothing differs, write "없음" and the signals you checked in the MR's "기획·결정과 달라진 점".
- After merges (`/collab:sync`), run `./ws drift --merged` and reconcile anything merged without its workspace change.
- Never edit an Accepted record to make it match the code.

Approvers (the project's branching rules): before opening an MR, ask the user which people must approve (multiple allowed), recommending candidates from `ws drift`'s approver list (`[team]`, `[[approvals.rules]]` in `workspace.toml`). Record them as MR reviewers and in the MR's "승인" checklist. Never pick the author, never pick for the user, and never treat an agent's review as an approval.

Modules joining mid-way (`/collab:add`, `ws add`, `ws ready`):

- Joining is its own piece of work with its own issue and a joining decision (`decision = "NNNN"` on the module). `ws add` puts the module in as `status = "incoming"`, clones it, keeps it out of this repo, and writes an analysis to `.collab/join-<name>.md`.
- While `incoming`: read and analyze it; changes in it are joining tasks (guide, review template, CI). Other modules add no new dependency on it beyond what the joining decision lists; `ws drift` flags new mentions of it (`incoming` signal).
- A join in the middle of an iteration states in `status.md` whether it serves the current goal; otherwise the work that uses it goes to the next iteration. A `planning` approver signs that off.
- `active` only when the joining decision is Accepted and `ws ready <name>` passes (`--promote`), in a workspace review request together with `ws lock`. Removal goes the same way: `merging` → `archived`, by decision.

Decision workflow:

1. A decision that exists only in chat or an external doc is not a decision yet; record it before or with the code.
2. `Proposed` while it is a proposal; `Accepted` with the date once the user decides. Update `decisions/README.md` and `status.md`.
3. Never rewrite an Accepted record; write a new one and mark the old `Superseded by NNNN`.
4. Module commits implementing a decision mention `WS-NNNN`. After pushing module changes that belong together, `./ws lock` and commit `workspace.lock`.
5. Do not decide for the user. Write options and a recommendation as `Proposed` and ask.

## Conventions that aren't obvious

- `workspace.toml` is the only place module URLs, branches and `uses` are declared.
- This repository holds only workspace paths: the `.gitignore` block from `ws ignore` excludes everything at the top level except the allowlist (guides, `decisions/`, `docs/`, `log/`, manifest, lock, review templates, plus `[workspace] paths`). Module folders and any other repository stay out. Never `git add -f` here; add a path to `[workspace] paths` and run `ws ignore` in a review request instead. Module paths must not collide with workspace paths or each other (`ws check`).
- `./ws link` writes `permissions.additionalDirectories` into each module's `.claude/settings.local.json` and hides it via `.git/info/exclude`; nothing is committed in modules.
{{project-specific conventions: doc language, style}}

## Hard rules

- Workspace management documents (decisions, status, handoff logs, design notes, analyses, meeting notes) are created only inside the workspace's allowed paths: `decisions/`, `status.md`, `log/`, `docs/<topic>/`, and the root guide files (plus `[workspace] paths`). Nothing at the root outside them, and no workspace documents inside module folders (a module's own docs belong to that module's repository and its review requests). The hook blocks writes outside the allowed paths.
- Commit or push only when the user asks, in any repo.
- Never commit to, merge into or push to a protected branch, never `git push --force`, never merge or approve a PR/MR. Except the first commit of a brand-new repository.
- Never commit secrets (`.env`, `secrets/`, tokens) anywhere.
- Never commit module folders into this repo, and never use git submodules for them.
- Never edit an Accepted decision's content.
{{project-specific hard rules}}
