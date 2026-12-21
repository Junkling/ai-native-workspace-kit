# collab — 여러 저장소 협업 키트 (Claude Code 플러그인)

여러 git 저장소로 나뉜 프로젝트를 하나의 "워크스페이스 저장소"로 묶어, 사람과 각자의 Claude Code 가 같은 결정 이력·현황·인계 위에서 같은 브랜치·리뷰 규칙으로 일하게 한다. **GitHub 와 GitLab(사내 설치 포함) 모두에서 같은 절차로 동작한다.** 이미 진행 중인 프로젝트는 분석해서 초안을 만든다. 프로젝트에 특화된 내용은 키트에 넣지 않는다.

용어: 이 문서의 "리뷰 요청" = GitLab MR(Merge Request) = GitHub PR(Pull Request).

## 키트를 끌어 쓰는 방법 (라이브러리)

키트는 두 가지 모습으로 같은 코드를 쓴다: **Python 패키지 `collab-ws`**(명령 `collab-ws`, 별칭 `ws`)와 **Claude Code 플러그인 `collab`**(스킬·에이전트·훅). 패키지는 표준 라이브러리만 쓰고 Python 3.11+ 이면 된다. 아래 `<kit>` 는 설치 지정자다:

```
git+https://<호스트>/<그룹>/<저장소>.git@<태그>#subdirectory=kit/collab     # GitLab·GitHub 공통 (사내 GitLab 포함)
git+https://github.com/<org>/<repo>@v0.3.0#subdirectory=kit/collab
/path/to/kit/collab                                                         # 로컬
```

| 방법 | 명령 | 언제 |
|---|---|---|
| 도구로 설치 (권장) | `uv tool install '<kit>'` 또는 `pipx install '<kit>'` → 터미널 어디서나 `collab-ws` | 매일 쓰는 사람 |
| 설치 없이 실행 | `uvx --from '<kit>' collab-ws <명령>` | 한 번 써 볼 때, CI |
| 프로젝트 실행기 | `ws init --kit '<kit>'` 이 `./ws` 를 만들고 `workspace.toml` `[workspace] kit` 에 적는다. `./ws` 는 설치된 `collab-ws` → 없으면 `uvx` 로 그 버전을 받아 실행 | 팀 프로젝트: 저장소를 받으면 `./ws` 가 바로 동작, 버전은 `kit` 태그로 고정 |
| 복사(vendor) | `ws init --vendor` 가 `tools/collab_ws/` 에 코드를 복사 | 오프라인, uv 를 못 쓰는 환경. 키트를 올릴 때 다시 복사해야 한다 |
| Claude Code 플러그인 | 아래 "설치" | 스킬(`/collab:*`), 분석 에이전트, 시작 요약, 브랜치 규칙 훅. Claude 안에서는 `ws` 가 PATH 에 잡힌다 |

- 새 프로젝트를 처음 만들 때: `uvx --from '<kit>' collab-ws init . --name <프로젝트> --kit '<kit>'` (또는 Claude 에서 `/collab:adopt`).
- 버전 올리기: `src/collab_ws/__init__.py` 의 `__version__` 과 `.claude-plugin/plugin.json` 의 `version` 을 **같은 값으로 함께** 올리고(테스트 `tests/test_version.py` 가 확인), 키트 저장소에 태그(`v<버전>`)를 붙인다. 프로젝트는 `workspace.toml` 의 `kit` 태그를 바꾸는 리뷰 요청을 올린다. `uv tool upgrade collab-ws` / 플러그인 `claude plugin update collab@workspace-kit`. 플러그인 버전을 올리지 않으면 `claude plugin update` 가 "이미 최신" 으로 보고 새 스킬을 받지 않는다.
- 실행기와 플러그인 `bin/ws` 는 Python 3.11+ 를 스스로 찾고(macOS 기본 3.9 회피), 없으면 uv 로 받아 실행한다.

## 들어 있는 것

| 구성 | 하는 일 |
|---|---|
| `pyproject.toml`, `src/collab_ws/` | 패키지 `collab-ws`. `cli.py` 가 `ws` 명령 전체 |
| `bin/ws` | 플러그인이 켜지면 Claude Code 의 Bash 에서 `ws` 로 부른다. 플러그인 안의 `src/` 를 그대로 실행 |
| `src/collab_ws/bootstrap.py` | `ws scan`(판단 없는 사실 수집), `ws init`(workspace.toml 초안 + 템플릿 + `./ws` 실행기, 있는 파일은 안 덮어씀) |
| `src/collab_ws/drift.py` | `ws drift`: 기획·결정·계약과 어긋날 수 있는 변경 신호, 다른 브랜치와 겹침, 승인 후보. `--merged` 는 lock 이후 합쳐진 변경 |
| `src/collab_ws/forge.py` | `ws forge`: 저장소별 호스트(GitHub/GitLab), 웹 주소, 리뷰 요청 생성·조회 명령, 템플릿 위치, 보호 설정 위치, CLI 로그인 여부. `--links`: 바뀐 파일마다 커밋 고정 링크(리뷰 요청 개요용 마크다운) |
| `src/collab_ws/guard.py` | PreToolUse 훅(`ws hook pre-tool-use`): 보호 브랜치 커밋·push·merge, `--force`, PR/MR 합치기(CLI·API)를 막는다. 워크스페이스 밖 저장소는 건드리지 않음 |
| `agents/repo-analyst.md` | 저장소 하나 읽기 전용 분석(역할, 경계, 명시·암묵 결정, 충돌, 열린 질문). 모든 주장에 근거 |
| `skills/adopt` | 새 프로젝트 / 진행 중인 프로젝트를 워크스페이스로: scan → 저장소별 분석(병렬) → 종합 → 초안 → 사람 검토 |
| `skills/sync` | 하루 시작: 최신화, 이터레이션 목표·대기 중 결정·브랜치 상태, 합쳐진 변경의 워크스페이스 반영 확인 |
| `skills/start` | 일 시작: 이슈·목표·필요한 결정 확인, 건드릴 모듈마다 같은 작업 브랜치 |
| `skills/decide` | 결정 기록 만들기·채택·대체 (리뷰 요청으로) |
| `skills/mr` | 리뷰 요청 올리기: lint·테스트, 자체 검토, 기획 대비 변경 감지 → 워크스페이스 수정, 승인자 선택(복수), 템플릿, 요청 시 push·Draft. 합치지 않음 |
| `skills/handoff` | 세션 인계 메모, 현황 갱신, lock 제안 |
| `skills/add` | 진행 중에 모듈 합류: 이슈·이터레이션 영향 → `ws add`(incoming) → 기존 모듈·결정과 비교 분석 → 합류 결정·현황 → 모듈 쪽 합류 작업 → `ws ready --promote`(active) |
| `src/collab_ws/join.py` | `ws add`(매니페스트에 incoming 으로 추가, 받기, `.collab/join-<이름>.md` 분석), `ws ready`(합류 준비 점검, `--promote`) |
| `hooks/hooks.json` | SessionStart 에 `ws hook session-start`(요약), Bash 전에 `ws hook pre-tool-use`(브랜치 규칙) |
| `src/collab_ws/work.py` | 업무 종류(code·design·doc), 링크 모듈(git 밖: Figma·Notion …), 검증 단계(`ws review`), 사용자 정의 변경 신호 |
| `src/collab_ws/forge_setup.py` | `ws forge --setup [--install]`: 저장소 호스트에 맞춰 glab/gh 설치(공식 릴리스, 체크섬 확인, `~/.local/bin`)·로그인 확인·리뷰 요청 템플릿·저장소 보호와 합치기 설정 점검(읽기만). 로그인은 사람이 한다 |
| `src/collab_ws/mcp_server.py` | `ws mcp`: 읽기 도구(brief, status, check, decisions, read, links, review_plan, drift, forge)를 MCP 서버로. 플러그인 `.mcp.json` 이 Claude Code 에 연결 |
| `src/collab_ws/codex.py` | `ws codex install\|uninstall\|status`: 같은 스킬·훅·규칙을 Codex 사용자 범위에 설치 |
| `src/collab_ws/templates/` | `workspace.toml`, `AGENTS.md`(원본, `CLAUDE.md` 는 `@AGENTS.md`), `status.md`, `decisions/`, `log/`, `gitignore`, `review_request.md`·`review_design.md`·`review_doc.md`(MR·PR 공용, 업무 종류별) |
| `install.sh` | 각자 로컬에 사용자 범위로 설치 |

## 설치 (각자 로컬 Claude Code, 한 번)

```bash
sh kit/collab/install.sh <마켓플레이스 위치>
#  GitLab:  https://gitlab.example.com/group/workspace.git   (사내 설치는 .git 으로 끝나야 한다. 스크립트가 붙여 줌)
#  GitHub:  https://github.com/org/workspace   또는  org/workspace
#  로컬:    /path/to/workspace
# 같은 일:
claude plugin marketplace add <위치> --scope user
claude plugin install collab@workspace-kit --scope user
```

- **사용자 범위**로 설치한다. 모듈은 각자 git 저장소라, 워크스페이스 루트의 프로젝트 설정·스킬은 모듈 폴더에서 시작하면 읽히지 않는다. 루트 `CLAUDE.md` 만 상위 폴더 탐색으로 어디서든 읽힌다.
- Claude 가 리뷰 요청을 만들고 설명을 고치게 하려면 `ws forge --setup` 으로 준비한다. 저장소 호스트에 맞는 CLI(GitLab `glab`, GitHub `gh`)가 없으면 설치 방법을 보여 주고 `--install` 이면 공식 릴리스를 받아 `~/.local/bin` 에 둔다. 그다음 로그인은 직접: GitLab `glab auth login [--hostname <사내 주소>]`, GitHub `gh auth login`. 템플릿과 저장소 보호·합치기 설정도 같이 점검한다(읽기만). 없으면 Claude 가 링크와 채운 설명을 주고 사람이 브라우저에서 연다. Claude 는 저장된 git 자격증명이나 토큰으로 API 를 부르지 않는다.
- 팀에 권하려면 `ws init --marketplace <위치>` 가 워크스페이스 `.claude/settings.json` 에 마켓플레이스와 플러그인을 적는다. 팀원이 폴더를 신뢰하면 마켓플레이스가 등록되지만 **설치는 자동이 아니다.** 각자 위 명령을 한 번 돌린다.
- 키트 업데이트: 마켓플레이스 저장소에 새 버전을 올리면 `claude plugin update collab@workspace-kit` 로 받는다.

## 새 프로젝트 / 진행 중인 프로젝트에 적용

저장소들이 모인 상위 폴더(없으면 새 폴더)에서 Claude Code 를 열고 `/collab:adopt`.

1. `ws scan` → `ws init`: 사실 수집과 뼈대. 결과는 `.collab/scan.md` (커밋 안 됨). 리뷰 템플릿은 `.gitlab/merge_request_templates/Default.md` 와 `.github/pull_request_template.md` 둘 다에 깔린다.
2. 저장소마다 `repo-analyst` 를 병렬로: 역할·경계·결정·충돌·열린 질문을 근거와 함께.
3. 초안: 문서로 남은 결정 → Accepted, 코드에만 있는 결정 → Proposed `현행: …`, 저장소 사이 충돌 → Proposed, `status.md`, 루트 `CLAUDE.md`, `log/<날짜>-adopt.md`, 호스트별 보호 설정 할 일.
4. 사람이 검토해 역할을 고치고 `현행:` 기록을 채택하거나 바꾼다. 커밋은 요청할 때만.

Claude 없이: `uvx --from '<kit>' collab-ws init . --kit '<kit>'` 으로 뼈대를 만들고 `CLAUDE.md` 의 `{{…}}` 를 채운다.

## 일하는 흐름

**작업 브랜치 → 리뷰 요청 → 리뷰·CI → 기본 브랜치.** 기본 브랜치는 늘 배포 가능하다. 일 하나 = 이슈 하나 = 브랜치 하나 = 리뷰 요청 하나, 하루~이틀 크기. 이터레이션 목표(`status.md`)와 결정(`WS-NNNN`)에 연결한다.

`/collab:sync`(하루 시작) → `/collab:start`(일 시작, `ws branch`) → 브랜치에서 작업 → `/collab:mr`(검증·기획 대비 변경·승인자·리뷰 요청) → 사람이 승인하고 합침 → `/collab:handoff`.

- **기획·결정과 달라진 변경:** `ws drift` 신호를 보고 Claude 가 판단해, 워크스페이스의 같은 이름 브랜치에서 결정 기록·`status.md`·계약 문서를 고치고 모듈 리뷰 요청과 링크한다. Accepted 결정과 다르면 대체 결정이 먼저 합쳐져야 한다.
- **개요(리뷰 요청 설명):** 개요만 읽고 판단할 수 있게 쓴다. 맨 위 `요약`(3~6줄: 무엇을 왜, 무엇이 달라지나, 리뷰어가 판단할 것), `바뀐 것` 에는 묶음별 요지와 `ws forge <모듈> --links` 출력(바뀐 파일마다 push 한 커밋에 고정된 링크와 제목, 전체 비교 링크)을 붙인다. 상세는 링크로 들어가 본다. 템플릿 자리표시는 남기지 않는다.
- **승인자:** `workspace.toml` 의 `[team.members]`(호스트 사용자명·역할)와 `[[approvals.rules]]`(신호 → 역할)로 추천하고, 올리는 사람이 여러 명을 고른다. 리뷰어와 체크리스트로 남고, 모두 승인해야 합친다.

## GitHub 와 GitLab 차이 (키트가 알아서 고르는 것)

| | GitLab | GitHub |
|---|---|---|
| 리뷰 요청 | MR | PR |
| 템플릿 위치 | `.gitlab/merge_request_templates/Default.md` | `.github/pull_request_template.md` |
| CLI | `glab` | `gh` |
| 만들기 | `glab mr create --draft --reviewer … --remove-source-branch --squash-before-merge` | `gh pr create --draft --reviewer … --body-file …` |
| 기본 브랜치 보호 | Protected branches: push 금지, merge Developer+ | Rules/Branch protection: PR 필수, force push 금지 |
| 검증 통과 필수 | Pipelines must succeed (+ MR 파이프라인이 실제로 돌아야 함) | Require status checks |
| 대화 해결 필수 | All threads must be resolved | Require conversation resolution |
| 승인 인원 | Approval rules (Premium+). Free 는 강제 불가 | Require approvals N |
| 특정인 필수 승인 | MR 별 Approval rule (Premium+) | CODEOWNERS + Require review from Code Owners (PR 별 지정 강제는 불가) |
| squash·브랜치 삭제 | MR 설정 기본값 | Allow squash merging only, Automatically delete head branches |
| CI 이벤트 | `merge_request_event` | `pull_request` |

호스트는 원격 주소로 판단하고(`github`/`gitlab` 포함 여부), 사내 설치처럼 주소로 모르면 `workspace.toml` 에 `host = "github"|"gitlab"`(워크스페이스 전체 또는 모듈별)을 적는다. 모듈마다 호스트가 달라도 된다.

## 진행 중에 모듈이 합류할 때

```bash
ws branch chore/<이슈>-add-<이름> --workspace
ws add <이름> --url <git 주소> --role "한 줄 역할"      # 또는 --link <Figma·Notion 주소> --mcp figma
ws ready <이름>                                         # 합류 준비 점검 (필수 ✗ / 권장 ·)
ws ready <이름> --promote && ws lock                    # 합류 결정 Accepted + 필수 통과 후 active
```

| 단계 | 할 수 있는 일 | 넘어가는 조건 |
|---|---|---|
| `incoming` | 읽고 분석. 모듈 안은 합류 작업(지침, 템플릿, CI)만. 다른 모듈은 합류 결정에 적은 범위만 이 모듈에 기댄다(`ws drift` 의 `incoming` 신호) | 합류 결정 Accepted, `ws ready` 필수 항목 통과 |
| `active` | 다른 모듈과 같은 규칙·잠금·승인 | — |
| `merging` → `archived` | 빼거나 다른 모듈로 합칠 때, 결정으로 | — |

이터레이션 중간 합류는 `status.md` 에 지금 목표에 들어가는지 적는다. 아니면 그 모듈을 쓰는 기능은 다음 이터레이션으로 간다(`planning` 승인). `/collab:add` 가 이 순서를 이끈다.

## 코드 밖의 일: 디자인·기획 문서 (링크 모듈, 검증 단계, MCP)

결정 → 작업 → 검증 → 리뷰 요청 → 사람 승인의 흐름은 코드가 아닌 일에도 같다. 다른 것은 결과물이 git 밖에 있다는 점과 검증 방법이다.

```toml
[modules.app-design]
kind = "link"                 # 받지 않는다. 주소와 읽을 MCP 서버만
work = "design"               # code · design · doc
links = ["https://www.figma.com/design/<키>/App"]
mcp = "figma"                 # 클라이언트에 연결된 MCP 서버 이름
owners = ["park"]

[workspace.issues]            # 이슈를 Linear·Jira 등에서 관리하면
tracker = "linear"
mcp = "linear"

[checks.a11y]                 # 키트 기본 체크 항목을 팀 기준으로 덮어쓰기
items = ["명도 대비 7:1", "…"]

[[drift.signals]]             # 디자인 토큰 같은 경로를 변경 신호로
kind = "design-token"
paths = ["*/tokens/**"]

[[approvals.rules]]           # 신호·업무 종류로 승인 후보 추천
when = ["design-token", "work:design"]
roles = ["design"]
```

| 기능 | 하는 일 |
|---|---|
| 링크 모듈 | `ws sync` 는 건너뛰고, `ws status`·요약에 MCP 이름과 함께 보인다. `ws branch` 에 넣으면 워크스페이스 저장소에 브랜치를 만든다(리뷰 요청이 거기 올라간다) |
| 업무 종류와 검증 단계 | `ws review <모듈>`: code → lint·test, design → 디자인 검토·접근성 체크리스트, doc → 문서 검토. 항목마다 근거(명령 출력, 프레임·스크린샷, 인용)를 남긴다 |
| 업무별 템플릿 | GitLab `Default`·`Design`·`Doc`, GitHub `pull_request_template.md`·`PULL_REQUEST_TEMPLATE/design.md`·`doc.md`. `ws init` 이 만든다 |
| 변경 신호 설정 | `[[drift.signals]]` 로 신호 종류를 더하고, 승인 규칙 `when` 에 그 종류와 `work:<종류>` 를 쓴다 |
| MCP 호출 (밖으로) | 스킬(`sync`·`start`·`mr`·`adopt`)이 모듈의 `mcp` 서버로 Figma 파일·Notion 문서·이슈를 읽고, 읽은 판·시각을 근거로 남긴다. 서버가 연결돼 있지 않으면 링크를 주고 사람에게 확인을 부탁한다(내용을 추측하지 않는다) |
| MCP 서버 (안으로) | `ws mcp`: 터미널이 없는 클라이언트(Claude Desktop, Codex …)에서도 현황·결정·검증 계획을 읽는다. 모두 읽기 전용. Claude Code 는 플러그인이 자동 연결, Codex 는 `codex install` 이 `config.toml` 에, 그 밖은 `collab-ws mcp --print-config --root <워크스페이스>` 의 JSON 을 클라이언트 설정에 넣는다 |

## Codex 에서 쓰기

같은 원본을 Codex 에도 깐다. 지침은 `AGENTS.md` 가 원본이고 `CLAUDE.md` 는 `@AGENTS.md` 한 줄이라 두 도구가 같은 글을 읽는다(Codex 는 `@` 불러오기를 하지 않는다).

```bash
uv tool install '<kit>'          # 경로가 고정되는 설치를 권한다 (uvx 임시 환경은 경로가 바뀐다)
collab-ws codex install          # 스킬 ~/.agents/skills/collab-*, 훅 ~/.codex/hooks.json, 규칙 ~/.codex/rules/collab.rules, MCP ~/.codex/config.toml
# Codex 를 새로 시작하고 /hooks 에서 collab-ws 훅 두 개를 검토·신뢰한다
collab-ws codex status           # 무엇이 깔렸나 / uninstall 로 우리 것만 지운다
```

| | Claude Code | Codex |
|---|---|---|
| 지침 | `CLAUDE.md` → `@AGENTS.md`, 상위 폴더도 읽음 | `AGENTS.md`, git 루트부터 아래로만. 모듈에서 시작하면 세션 요약이 워크스페이스 지침 위치와 Hard rules 를 준다 |
| 스킬 | `/collab:mr` (플러그인) | `$collab-mr` (`~/.agents/skills`) |
| 요약·브랜치 규칙 | 플러그인 훅 | `~/.codex/hooks.json` 의 같은 명령 (신뢰 필요) |
| 합치기·강제 push 금지 | 훅 + 프로젝트 `.claude/settings.json` deny | 훅 + `~/.codex/rules/collab.rules` (forbidden) |
| 모듈 간 열람 | `ws link` (`additionalDirectories`) | 워크스페이스 루트에서 시작하면 모듈이 모두 보인다 |
| 선택지 묻기·병렬 분석 | AskUserQuestion, `repo-analyst` 에이전트 | 번호 목록, 하위 에이전트가 있으면 `references/repo-analyst.md`, 없으면 차례로 |

모듈을 가로지르는 일은 Codex 를 워크스페이스 루트에서 시작한다. 다시 설치하면 같은 내용으로 갱신되고, 직접 만든 훅·스킬은 건드리지 않는다.

## 규칙을 지키게 하는 층

| 층 | 장치 | 누가 |
|---|---|---|
| Git 호스트 (최종) | 위 표의 보호·필수 조건 | 저장소 관리자 한 번 (`ws forge` 의 `settings`) |
| CI | 리뷰 요청 이벤트에서 lint·test 가 실제로 도는지 | 저장소 |
| 로컬 git | `ws guard`: pre-commit·pre-push 훅(`.git/hooks`, 커밋 안 됨) | 각자 한 번 |
| Claude Code | `guard.py` PreToolUse 훅 | 플러그인 설치로 자동 |
| Codex | 같은 훅 + `collab.rules` | `collab-ws codex install` 후 `/hooks` 에서 신뢰 |

워크스페이스 저장소에는 **워크스페이스 경로만** 올라간다. `.gitignore` 의 관리 블록(`ws init`, `ws ignore`)이 최상위를 전부 빼고 허용 목록만 다시 넣는다: `AGENTS.md` `CLAUDE.md` `CONVENTIONS.md` `README.md` `status.md` `workspace.toml` `workspace.lock` `ws` `decisions/` `docs/` `log/` `.gitlab/` `.github/` `.claude/settings.json` `tools/collab_ws/` + `[workspace] paths`. 그래서 모듈 폴더, 실수로 받은 다른 저장소, 개인 폴더는 무엇이든 올라가지 않는다. `ws check`·`ws ignore --check` 는 모듈 경로가 워크스페이스 경로와 겹치거나, 같은 경로·같은 저장소를 두 번 쓰거나, 선언 안 된 저장소(모듈의 사본 포함)가 있으면 알리고, `ws add` 는 그런 모듈을 추가하지 않는다. 허용 목록이 없는 예전 워크스페이스를 위해 `ws sync` 는 모듈 폴더를 `.gitignore` 에 넣고, `ws check` 는 빠진 폴더와 하위 저장소 참조(gitlink)를 알려 주며, 훅(에이전트 PreToolUse, `ws guard` 의 pre-commit)은 그런 상태의 `git add`·`git commit` 과 워크스페이스 저장소의 `git add -f` 를 막는다. 에이전트가 워크스페이스 루트의 허용 경로 밖에 파일을 만들거나 고치려 하면(Claude Code Write/Edit, Codex apply_patch) 훅이 막고 `decisions/`·`status.md`·`log/`·`docs/<주제>/` 로 안내한다. 모듈 폴더 안의 파일은 그 모듈의 일이라 막지 않는다. `ws check` 는 루트에 놓인 허용 밖 문서 파일도 알린다.

## 원칙

- 결정은 git 의 `decisions/` 에 있어야 결정이다. 채택된 기록은 고치지 않고 대체한다. 추정은 추정으로 표시한다.
- 모듈은 서브모듈로 묶지 않는다. 평소에는 각 모듈의 브랜치를 따라가고, 재현이 필요할 때만 lock 을 쓴다.
- 도구는 로컬 변경이 있는 모듈을 건드리지 않는다. Claude 는 요청받을 때만 커밋·push 하고, 합치거나 승인하지 않는다.
- 커밋 작성자 이름·메일은 수집하지 않는다. 팀 목록에는 호스트 사용자명과 역할만 둔다.
