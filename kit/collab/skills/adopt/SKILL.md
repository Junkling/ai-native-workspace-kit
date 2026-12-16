---
name: adopt
description: Turn a project into a collaboration workspace — for a new project, or for one already far along (several existing repositories, docs, implicit decisions) by analyzing it and drafting workspace.toml, root AGENTS.md (CLAUDE.md imports it), status.md, decision records and a handoff log for people to review. Use when the user wants this workspace/decision/handoff structure in a project, or says "이 구조 적용", "워크스페이스 만들어", "기존 프로젝트 분석해서 틀 잡아", "adopt".
---

# adopt

Tools: `ws` (on PATH when the collab plugin is enabled; otherwise `"${CLAUDE_SKILL_DIR}/../../bin/ws"`). Templates: `${CLAUDE_SKILL_DIR}/../../src/collab_ws/templates/`. Analyst agent: `collab:repo-analyst`.

Everything this skill writes is a **draft in the workspace folder only**. It never modifies module repositories, never commits, pushes or creates remotes unless the user asks.

## 0. Pick the root

The workspace root is the folder that contains (or will contain) the module repositories as direct children — usually the common parent of existing clones. Ask if unclear. If clones are scattered, propose a new folder and moving or re-cloning them there; do not move anything without consent.

Look before writing: list the folder. Never overwrite existing `AGENTS.md`, `CLAUDE.md`, `README.md`, `.gitignore`, `workspace.toml`; `ws init` already skips existing files — merge by hand and show the diff.

## 1. Facts (no judgment)

```bash
ws scan <root>            # markdown summary; --json for details
ws init <root> --name <project> --kit '<kit spec>' [--marketplace <kit repo URL>]
# <kit spec>: git+https://<host>/<group>/<repo>.git@<tag>#subdirectory=kit/collab — the ./ws launcher runs this version via uvx
# no uv on the team's machines / offline: --vendor copies the kit into tools/collab_ws instead
```

`init` writes the skeleton (workspace.toml from the scan with guessed `uses`, template AGENTS.md + `CLAUDE.md` = `@AGENTS.md`, status.md/decisions/log, `./ws`, .gitignore lines) and saves `.collab/scan.md|json` (ignored by git). Pass `--marketplace` only once the workspace repo has a remote; it makes teammates' Claude Code recommend this plugin.

New project with no repositories yet: skip to step 4 and fill templates from the user's description.

## 2. Analyze each repository

Read `.collab/scan.md`. Then launch one `collab:repo-analyst` agent per repository **in parallel in a single message**. Give each: the repository path, the sibling names, and that repository's section of the scan. More than 6 repositories → ask the user which to analyze first.

Also read yourself: loose docs at the root (git-outside notes), and any decision material the user points to (Claude Docs, Notion, wiki exports). Ask where work that is not in git lives (design files, planning docs, research, issue tracker) and which MCP servers this client has for them; read them through those servers when connected. Do not fetch private URLs you cannot access; ask the user to export.

## 3. Synthesize across repositories

From the analyst reports, work out:
- each module's `role` and its real `uses` (calls, shared DB, copied code; not mere doc mentions);
- contracts between modules and where they are documented;
- decisions: explicit ones from ADRs/docs, implicit ones from code, and **conflicts** between repositories (same responsibility, different data model or tooling);
- open questions, blockers, unverified items;
- rules every repository already shares (candidate `CONVENTIONS.md`), and module rules that must stay in module guides.

## 4. Write the drafts

- `workspace.toml`: fill `role`, correct `uses`, set `status` (`merging`, `archived`, `planned` for designed-but-no-repo modules). Set `work` (`code`/`design`/`doc`) per repository. Add a **link module** (`kind = "link"`, `work`, `links`, `mcp`, `owners`) for each git-outside resource the team works in, `[workspace.issues]` for the tracker, `[[drift.signals]]` for paths that matter to non-code roles (design tokens, copy files), and `[checks.*]` only where the team's checks differ from the kit defaults (`ws review <module>` shows them).
- `AGENTS.md`: replace every `{{…}}`. Keep it about cross-module work; point to module guides instead of repeating them. If the root already had a `CLAUDE.md` with content, merge it into `AGENTS.md` and leave `CLAUDE.md` as the one line `@AGENTS.md` (show the diff). Keep it under 32 KiB (Codex's default limit).
- `decisions/`: one record per decision, numbered from 0001, using `_template.md`:
  - written down in a repository and still true → `Accepted`, original date, `출처:` the file. Module-internal ADRs stay in the module; record only cross-module ones, and link the rest.
  - implicit in code → `Proposed`, title starting with `현행:`, evidence, "확인 필요". Humans accept or change them.
  - conflicts between repositories → `Proposed` with both sides and the options; recommendation as `안:` only if evidence supports one.
  - Fill the index table in `decisions/README.md`.
- `status.md`: module table (state, last commit), 정해야 할 것 (the Proposed records), 해야 할 일, 확인하지 못한 것.
- `CONVENTIONS.md` only if shared rules were found; otherwise skip.
- `log/<today>-adopt.md`: what was scanned and analyzed, which parts are inference, what the user must review first.
- Branch/MR rules: if the project has none written, add the workflow section to the root `AGENTS.md` (from the template) and a `Proposed` record for it; `ws init` already put the review template at both `.gitlab/merge_request_templates/Default.md` and `.github/pull_request_template.md` (module repos get it through their own review requests later; use the path `ws forge` reports). List the host settings needed per repository in `status.md` from `ws forge`'s `settings` (GitLab: protected branch, pipelines must succeed, approvals; GitHub: branch protection/rulesets, required checks, required approvals, CODEOWNERS). If a self-hosted host is not recognized, set `host = "github"|"gitlab"` in `workspace.toml`.
- External decision docs the user supplied → frozen copy under `docs/` with a header naming the source and date; records link to it.

Mark uncertainty in the text (`(추정)`, `확인 필요`). Do not present inference as fact.

## 5. Review with the user

Summarize: modules and roles, the `uses` graph, counts of Accepted / Proposed / conflict records, the top questions only they can answer. Ask them to correct roles and confirm or reject `현행:` records. Apply their answers with `/collab:decide`.

Then: `git init` the root if it is not a repo (with consent), `./ws status`, `./ws lock` if all modules are clean. Offer the first commit; do it only when asked.

## 6. How teammates join (tell the user)

```bash
git clone <workspace repo> <folder> && cd <folder> && ./ws sync && ./ws link && ./ws guard
claude plugin marketplace add <workspace-kit repo: GitLab/GitHub URL, owner/repo, or path>   # self-hosted URL ends in .git
gh auth login   # or: glab auth login — lets Claude open PRs/MRs
claude plugin install collab@workspace-kit --scope user
```

User scope makes the skills, the `repo-analyst` agent, the `ws` command and the start-of-session brief work inside module folders too. Project settings alone do not install the plugin for teammates; each person runs the install once.
