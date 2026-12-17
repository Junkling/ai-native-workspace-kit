---
name: mr
description: Verify the current branch's change against the team rules and open (or update) a review request — GitLab merge request or GitHub pull request — for human review — run each touched module's checks for its kind of work (lint and tests for code; checklists with evidence for design and docs, including git-outside work in Figma or Notion read through MCP), detect where the change departs from plans, decisions or contracts and fix the workspace to match, let the user choose the approvers (several allowed), fill the MR template, and on request push and create a Draft MR. Never merges. Use when the user wants to open an MR/PR, "리퀘스트 올려", "MR 만들어", "PR 만들어", "리뷰 요청", or says the work is ready.
---

# mr

Tool: `ws` (on PATH when the collab plugin is enabled; otherwise `./ws` at the workspace root or `"${CLAUDE_SKILL_DIR}/../../bin/ws"`). Host: `ws forge <modules> --json` tells, per repository, whether it is on GitLab (MR, `glab`) or GitHub (PR, `gh`), the web URL, the template path, the create/view commands and whether the CLI is logged in. "MR" below means the host's review request (GitHub: PR). Template: the repository's file at the `template` path, else `${CLAUDE_SKILL_DIR}/../../src/collab_ws/templates/review_request.md`.

## 1. Preconditions

- `ws check`: every touched repository is on a work branch (not protected), named by the rule. If a branch is behind origin's default branch, propose `git fetch && git rebase origin/<default>`; after a rebase of a pushed branch, push only with `--force-with-lease`.
- Uncommitted changes: show them and ask whether to commit (the user decides; commit only when asked).

## 2. Verify (per touched module)

- `ws review <module> --json` gives the module's kind (`repo`/`link`), work (`code`/`design`/`doc`), its **checks**, the template to use and where the review request goes (`review_repo`: link modules → the workspace repo).
- For each check: run `run` if given; else follow `how` (code: the lint/test commands exactly as the module guide and CI define them); go through every `items` entry and mark it pass / fail / not checked **with evidence** (command output; frame name or screenshot from the design MCP; quoted paragraph from the doc MCP). Use `mcp_hint`.
- Link modules: read the changed file/page through its MCP server (`link.mcp`), compare with the previous version if the tool offers history, and attach the evidence (links, frame names, screenshots) to the description. MCP: a module or tracker that names an `mcp` server (`ws links --json`) is read through that server's tools when it is connected in this client (Figma, Notion, Google Drive, Linear, Jira …). Find the matching tools by the server name, follow `mcp_hint`, and cite what you read (file/page, version or modified time). If the server is not connected, say so, give the links, and ask the user to check or paste; never guess the content. Read-only unless the user asks for a write (e.g. a comment).
- Do not open a ready-for-review MR on red; a Draft is fine if the user wants early visibility, with the failure stated.
- Note what was not verified (integration tests needing services, real data, deploy).

## 3. Self-review the diff (`git diff origin/<default>...HEAD`)

Check and report, with file:line:
- correctness risks and missing tests for changed behavior;
- conflicts with Accepted decisions or `CONVENTIONS.md` / module hard rules; reliance on a `Proposed` decision (blocks merging);
- contract changes between modules without the matching change and MR on the other side;
- docs / the guide (`AGENTS.md`) not updated with the code; non-backward-compatible migrations;
- secrets, personal data or customer text in the diff.

Fix what the user agrees to on the same branch. This self-review is not an approval.

## 4. Plan drift → fix the workspace

- `ws drift <touched modules> --json` (custom `[[drift.signals]]` kinds included; `links` lists touched link modules, which have no diff: compare what you read through their MCP server with the decisions and `status.md`). For each signal, read the diff against what it points to: linked decision records, `status.md` (iteration goal, tasks, scope), the contract doc, the overlapping branch.
- Decide, with evidence, whether the change departs from the plan. Typical cases and the fix (on the workspace-repo branch with the **same name**; create it with `ws branch <name> --workspace`):
  - implements something differently from an **Accepted** decision → new `Proposed` record that would supersede it (via `/collab:decide`); tell the user the module MR must wait until that record is Accepted;
  - differs from a **Proposed** record's 안 → edit that record;
  - scope or iteration goal changed (dropped, added, postponed) → `status.md`;
  - contract between modules changed → contract doc, the consumer side's MR, and a decision if it changes a rule;
  - an `incoming` signal (a new dependency on a module still joining) → check it is inside the joining decision's allowed scope; otherwise it waits for `active` or the decision changes;
  - another branch edits the same files → name it and the merge order in the MR; suggest the user talk to its author.
- Show the user the proposed workspace edits before writing them. Never edit an Accepted record to match the code.
- If nothing departs, say so and list the signals you checked; that goes in the MR.

## 5. Choose approvers (user decides, several allowed)

- From the drift JSON `approvers` (for link-module work, from `ws review <module> --json` → `approvers`, which adds owners and `work:` rules): `members` (GitLab username, name, roles), `suggested` (who and why), `minimum`.
- Ask the user with AskUserQuestion, `multiSelect: true`. Put recommended people first with "(추천)" and the reason in the description. At most 4 options per question: with more candidates, first ask which roles must approve (multiSelect), then which people within those roles. The user can type others via "Other".
- Exclude the author (ask who they are if unclear). If fewer than `minimum` are chosen, say so and ask again or record the user's explicit override.
- No `[team.members]` yet: ask for GitLab usernames directly, and offer to add them with roles to `workspace.toml` (in the workspace MR).
- Chosen approvers go into the MR's "승인" checklist with the reason, and become MR reviewers. Remember the choice for cross-module MRs of the same work (ask once, apply to all unless the user differs per MR).

## 6. Describe

Fill the template from step 2 (`template.path` in the review repo, else `template.kit_fallback`; the filled body is always passed as the description, so the host's default template does not matter): issue, iteration goal, decision `WS-NNNN`, 기획·결정과 달라진 점 (step 4, with the workspace MR link), 승인 (step 5), linked MRs and merge order, what changed, verification commands and results, what was not verified, notes for the reviewer. Mark AI-written parts. Title: `<type>: <what> (#issue)` (+ `WS-NNNN`).

The description is the overview: a reviewer must be able to judge the change from it alone and open details through links.

- **요약** first: 3–6 lines that stand alone (what and why, what changes as a result, what the reviewer has to decide), linking the decisions and docs it relies on.
- **바뀐 것**: a one- or two-line gist per group of changes, then the output of `ws forge <module> --links` (every changed file with a link pinned to the pushed commit, plus its title for Markdown files and the compare link). Push first so the links open; if `pushed` is false, push before writing them or regenerate after pushing. Cross-module work: one block per repository, and link the other MRs.
- Link decisions, `status.md` sections and contract docs to their file at the same commit, not to the branch (branch links change after merge).
- No placeholders left (`#`, `WS-NNNN`, `@사용자명`, empty checkboxes): write "없음" or why it was not done. Check boxes only with evidence.
- After new commits, regenerate the links and update the description.

## 7. Open — only when the user asks

- `git push -u origin <branch>` in each touched repository.
- Create with the host CLI when `ws forge` says `cli_ready` — use its `create` command (GitLab: `glab mr create --draft … --reviewer u1,u2 --remove-source-branch --squash-before-merge`; GitHub: `gh pr create --draft --base <default> --body-file <file> --reviewer u1,u2`). Drop `--draft` if the user says it is ready. Write the description to a temp file in the scratchpad, not the repo.
- CLI missing or not logged in: run `ws forge --setup` and show what it reports. Offer `ws forge --setup --install` when the CLI is missing (official release, checksum-verified, into `~/.local/bin`). The login itself is the user's (`glab auth login --hostname <host>` / `gh auth login`, shown by setup; in Claude Code they can type it with a leading `!`); never ask for or handle tokens. Until then, print `new_url` and the filled description to paste.
- Updating an existing MR's description (new commits, regenerated links): use the forge `update` command (`glab mr update <n> --description "$(cat <file>)"` / `gh pr edit <n> --body-file <file>`).
- Required approvers, only if the user asks:
  - GitLab Premium+: an MR approval rule for the chosen users (`glab api --method POST projects/:id/merge_requests/<iid>/approval_rules -f name=chosen -f approvals_required=<n> -f 'user_ids[]=<id>'`, IDs from `glab api users?username=<u>`).
  - GitHub: per-PR named approvers cannot be enforced; branch protection enforces a count, and CODEOWNERS + "Require review from Code Owners" enforces owners by path. Propose a CODEOWNERS change (its own PR) if the same people should always approve some paths.
  - GitLab Free: not enforceable. Say so — the checklist and the merger's check are the control. Otherwise print the GitLab new-MR URL (`<repo web URL>/-/merge_requests/new?merge_request[source_branch]=<branch>`) and the filled description to paste.
- Cross-module work: open one MR per module (modules may be on different hosts; `ws forge` per module) and put the links in each description.
- Do not use stored git credentials or tokens for API calls; use the user's own `glab`/`gh` login or let them open it in the browser.

## 8. After review

Address comments with new commits on the branch, push, and reply to threads; re-run step 4 if the change moved. Asked "can this merge?": with the forge `view`/`approvals` command, check that CI passed, threads/conversations are resolved, every chosen approver approved, and the linked workspace review request is merged or mergeable first; report, do not merge. Never merge, never approve, never push to the default branch; a reviewer merges on the host (squash, delete branch). After merges that belong together, offer `ws lock` as a workspace-repo MR and `/collab:handoff`.
