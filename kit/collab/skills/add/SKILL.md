---
name: add
description: Bring a new module into a workspace that is already under way, as its own unit of work. Add it as incoming, clone and analyze it against the existing modules, decisions and conventions, record a joining decision and the status changes, run the joining tasks in the module through its own review requests, and promote it to active once ready. Works for git repositories and for git-outside resources such as Figma files or Notion docs. Use when the user says a module or repository must join ("모듈 추가", "이 저장소도 같이 작업", "중간에 들어와야 해", "합류"), or when planned work needs a repository that is not in workspace.toml yet.
---

# add

Tool: `ws` (on PATH when the collab plugin is enabled; otherwise `./ws` at the workspace root or `"${CLAUDE_SKILL_DIR}/../../bin/ws"`). Stages, in `workspace.toml` `status`:
- `incoming`: joining. Read and analyze it. Changes in the module itself are joining tasks only. Other modules add no new dependency on it (calls, contracts, shared data) beyond what the joining decision lists.
- `active`: joined. Same rules, lock, approvals as every other module.

Joining is one piece of work with its own issue, not a side effect of a feature.

## 1. Why now, and which iteration

- Get the issue (or draft it): which module, why it must join, what work needs it, who owns it.
- Read the iteration goal in `status.md`. Joining **mid-iteration** must be explicit: either it serves the current goal (say how, and change `status.md` in this work's review request, with a `planning` approver), or the join happens now and the feature work that uses it goes to the next iteration. Never widen the goal silently.
- If the module only needs to be *read* for now (reference, comparison), it can stay `incoming` without a feature depending on it. Say so in the decision.

## 2. Branch and add

```bash
ws branch chore/<issue>-add-<name> --workspace
ws add <name> --url <git URL> --role "<one line>" [--uses a,b] [--work code|design|doc]
ws add <name> --link <URL> [--link …] --work design --mcp figma --owner <user>    # git-outside
```

`ws add` appends the module with `status = "incoming"`, clones it, adds it to `.gitignore`, and writes facts to `.collab/join-<name>.md|json` (languages, CI, guides, decision docs, which modules it mentions and which mention it, `uses` drafts, decisions that already name it). Look before writing: if the module is already in `workspace.toml`, stop and run `ws ready <name>` instead.

## 3. Analyze against the workspace

- Code module: launch one `collab:repo-analyst` agent for it (sibling names = the existing modules, plus its section of the join analysis). In clients without subagents, follow `agents/repo-analyst.md` yourself. Link module: read it through its MCP server (`ws links --json`); if not connected, give the link and ask.
- Compare with what the workspace already holds, with evidence (file:line, decision number):
  - responsibility overlap with an existing module (same job done twice → which one owns it);
  - interfaces: what it would call or expose; whether a contract doc exists on either side;
  - conflicts with Accepted decisions or `CONVENTIONS.md` (tooling, data model, branching, secrets);
  - what it needs from the workspace rules (guide file, review template, CI, protected branch).
- Draft `uses` both ways (it uses, it is used by). Mentions are hints, not proof.

## 4. Write the joining change (same workspace branch)

- `decisions/NNNN-join-<name>.md` from `_template.md`, `Proposed`: why now; role and boundary; contracts (new or changed, which side provides, merge order provider-first); conflicts and how each is resolved (or a separate `Proposed` record); **scope allowed while incoming** (which feature work may start before active, if any); joining tasks; owners and approvers. Use `/collab:decide`.
- `workspace.toml`: `role`, `uses`, `contract`, `decision = "NNNN"`, `owners`; an `[[approvals.rules]]` entry `when = ["module:<name>"]` with the owning role if the team wants one.
- `status.md`: the module in the table as incoming; a task list from `ws ready <name>` (each ✗ and · item); the iteration impact from step 1.
- The workspace guide's module list: one line for the module.
- `log/<today>-add-<name>.md`: what was analyzed, what is inference, what the user must decide.
- Show the drafts to the user before writing; the user decides the open choices. Then `/collab:mr` for the workspace review request (approvers: the module's owner and, for mid-iteration joins, `planning`).

## 5. Joining tasks in the module

In the module's own repository, through its own review requests (`ws branch chore/<issue>-join-<name> <name>`, each mentioning `WS-NNNN`): guide file (`AGENTS.md` as the source, `CLAUDE.md` = `@AGENTS.md`), review template (path from `ws forge <name>`), CI that runs lint and tests on review requests, the host's branch protection (an admin task; list it in `status.md`). Contract changes merge provider first.

## 6. Promote to active

When the joining decision is Accepted and `ws ready <name>` passes every required item: on a workspace branch, `ws ready <name> --promote`, `ws lock`, update `status.md`, and open the workspace review request. Feature work that depends on the module starts after this merges (unless the decision allowed it earlier).

## Removing or merging a module later

The reverse also goes through a decision: `merging` while its code moves (name the target module), `archived` when done. Keep the entry in `workspace.toml` for history; drop it from `workspace.lock` with `ws lock` after archiving.
