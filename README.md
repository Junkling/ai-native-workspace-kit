# ai-native-workspace-kit

여러 저장소로 나뉜 프로젝트를 하나의 **워크스페이스**로 묶어, 결정·현황·인계·리뷰 흐름을 git 으로 공유하게 하는 키트입니다. Claude Code 와 Codex 에서 같은 규칙으로 동작하고, GitHub·GitLab 모두 지원합니다.

- 이 저장소에는 **도구만** 있습니다: Python 패키지 `collab-ws`(명령 `ws`), Claude Code 플러그인 `collab`(스킬·훅·에이전트·MCP 서버), 템플릿.
- 프로젝트의 결정·현황은 **각 프로젝트의 워크스페이스 저장소**에 남습니다. 프로젝트는 이 키트를 태그 버전으로 끌어 씁니다.

## 프로젝트에 붙이기

```bash
KIT='git+https://github.com/Junkling/ai-native-workspace-kit.git@v0.3.0#subdirectory=kit/collab'

# 워크스페이스 뼈대 만들기 (저장소들이 모인 상위 폴더에서). 있는 파일은 덮어쓰지 않는다
uvx --from "$KIT" collab-ws init . --name <프로젝트> --kit "$KIT"
./ws sync                       # workspace.toml 의 모듈을 받는다
```

`./ws` 는 `workspace.toml` 의 `kit` 버전을 받아 실행합니다(코드는 복사되지 않음). 키트를 올릴 때는 그 버전만 바꾸는 리뷰 요청을 올립니다.

## 각자 한 번 설치

```bash
# Claude Code 플러그인 (스킬 /collab:*, 세션 요약, 브랜치 규칙 훅, MCP 서버)
claude plugin marketplace add Junkling/ai-native-workspace-kit --scope user
claude plugin install collab@workspace-kit --scope user

# 터미널 도구 (그리고 Codex 를 쓰면)
uv tool install "$KIT"
collab-ws codex install         # Codex 를 새로 시작해 /hooks 에서 훅을 신뢰
```

## 더 보기

- 구성, 명령, 링크 모듈(Figma·Notion 등)과 MCP, Codex, GitHub/GitLab 차이: [`kit/collab/README.md`](kit/collab/README.md)
- 진행 중인 프로젝트에 적용: 설치 후 저장소들이 모인 폴더에서 `/collab:adopt`

## 버전

`kit/collab/src/collab_ws/__init__.py` 의 `__version__` 을 올리고 같은 이름의 태그(`v0.3.0`)를 붙입니다.
