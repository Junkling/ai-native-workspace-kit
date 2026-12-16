---
name: decide
description: Record a cross-module decision in the workspace's decisions/ folder (new Proposed record, accept a proposal, or supersede an accepted one) and keep status.md and the decisions index in step. Use when the user settles or wants to write down a question that affects more than one module or a contract between modules, or says "결정 기록", "ADR", "이걸로 정하자".
---

# decide

Workspace root = the nearest folder upward with `workspace.toml`. Decisions live in its `decisions/` (or the folder named by `[workspace] decisions`).

## Steps

1. Read `decisions/README.md` (rules and index) and `status.md`. Run `ws decisions` to see numbers and states with `ws` (on PATH when the collab plugin is enabled; otherwise `./ws` at the workspace root or `"${CLAUDE_SKILL_DIR}/../../bin/ws"`).
2. Decide which case this is:
   - **New question or proposal** → new file from `decisions/_template.md`, next free 4-digit number, short kebab name, `- 상태: Proposed`, date = today. Write the options, the recommendation as `안:`, and what must be answered before deciding.
   - **User decided a Proposed record** → edit that file: `- 상태: Accepted`, `- 날짜:` today, replace `안:` with the decision as settled, keep the rejected options under 대가와 결과 in one line each.
   - **User changed an Accepted decision** → do not edit its content. New record that states what it replaces; set the old record's state line to `Superseded by NNNN`. Nothing else in the old file changes.
3. Only write what the user actually decided. If anything is still open, it stays `Proposed` and you ask. Never mark a record Accepted on your own judgment.
4. Evidence must be checkable: file paths with line numbers, doc sections, measurements, commit ids. No "as discussed".
5. Update the index table in `decisions/README.md` (ID, title, state, scope) and `status.md` (remove the item from "정해야 할 것" when accepted, add follow-up tasks to "해야 할 일").
6. Fill `## 반영` with the module changes the decision needs, as unchecked items. When code lands, check them off with the commit id.
7. Show the user the diff summary. Decisions change through MRs: work on a workspace-repo branch (`ws branch docs/<issue>-ws-NNNN-<slug> --workspace`), and when the user asks, commit as `WS-NNNN <title>` and open the MR with `/collab:mr`. A Proposed record's MR is where people discuss it; flip it to Accepted in that MR once the user decides. Never commit on the default branch.

## Format

Match the existing records: Korean, plain declarative sentences, no marketing words, headings 배경 / 결정 / 대가와 결과 / 반영.
