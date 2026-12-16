---
name: handoff
description: Write a session handoff note in the workspace log/ folder and bring status.md and workspace.lock up to date, so a collaborator or the next Claude session can continue from git alone. Use at the end of a work session or when the user says "인계", "정리해 둬", "handoff", "오늘 한 거 남겨".
---

# handoff

Workspace root = the nearest folder upward with `workspace.toml`.

## Steps

1. Run `ws status` to get each module's branch, commit, local changes and remote state with `ws` (on PATH when the collab plugin is enabled; otherwise `./ws` at the workspace root or `"${CLAUDE_SKILL_DIR}/../../bin/ws"`).
2. Collect from this session only what happened: module commits (pushed or not), decisions created or accepted (numbers), docs changed, checks run and their results, things not verified.
3. Write `log/YYYY-MM-DD-<topic>.md` (today's date; add `-2` if the name exists) with these sections, in Korean, short:
   - `## 한 일` — per module, with commit ids; mark unpushed or uncommitted work explicitly.
   - `## 정한 것` — links to `decisions/NNNN-*.md`. No decision content copied here.
   - `## 모듈 커밋` — one line from `ws status`.
   - `## 남은 것` — next steps, blockers, who must decide what.
   - `## 확인하지 못한 것` — tests not run, real data not tried, assumptions.
4. Update `status.md`: move finished tasks out, add new open questions, refresh the module table and the "마지막 갱신" date.
5. If every module is committed and pushed, offer to run `ws lock` so the log points at a reproducible combination. Do not lock over uncommitted module changes without saying so.
6. Do not copy chat transcripts, secrets, tokens, personal data or customer document text into the log.
7. Do not commit or push unless the user asks.
