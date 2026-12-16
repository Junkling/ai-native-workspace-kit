"""기존 프로젝트를 워크스페이스로 만들 때 쓰는 두 단계 — scan(사실 수집)과 init(뼈대 생성).

scan 은 판단 없이 기계적으로 모을 수 있는 사실만 모은다: 저장소 목록, 원격, 브랜치, 언어, 매니페스트,
AI 지침·문서·결정 문서 위치, 저장소끼리 서로 언급하는 곳, 환경 변수 접두사, 최근 커밋 제목.
"이 모듈의 역할", "암묵적 결정" 같은 해석은 Claude(`/collab:adopt`, repo-analyst 에이전트)가 이 결과와 코드를 읽고 한다.

init 은 scan 결과로 workspace.toml 을 쓰고 템플릿을 복사한다. 이미 있는 파일은 절대 덮어쓰지 않는다.
모듈 저장소 안은 건드리지 않는다.

개인정보: 커밋 작성자 이름·메일은 모으지 않는다(인원수만). 원격 URL 의 자격증명은 지운다.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections import Counter
from datetime import date
from pathlib import Path

SKIP_DIRS = {"node_modules", ".venv", "venv", ".git", "dist", "build", "__pycache__", ".tox", "target", ".next"}
MANIFESTS = {
    "pyproject.toml": "python",
    "requirements.txt": "python",
    "setup.py": "python",
    "package.json": "node",
    "go.mod": "go",
    "Cargo.toml": "rust",
    "pom.xml": "java",
    "build.gradle": "java/kotlin",
    "build.gradle.kts": "kotlin",
    "Gemfile": "ruby",
    "composer.json": "php",
    "pubspec.yaml": "dart",
    "Package.swift": "swift",
    "*.csproj": "dotnet",
}
LOCKS = ["uv.lock", "poetry.lock", "Pipfile.lock", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "go.sum",
         "Cargo.lock", "Gemfile.lock", "composer.lock"]
AI_GUIDES = ["CLAUDE.md", "AGENTS.md", ".cursorrules", ".cursor/rules", ".github/copilot-instructions.md",
             ".windsurfrules", "GEMINI.md", ".claude/settings.json", ".claude/skills", ".claude/commands", ".mcp.json"]
CI_FILES = [".gitlab-ci.yml", ".github/workflows", "Jenkinsfile", ".circleci", "bitbucket-pipelines.yml",
            "azure-pipelines.yml"]
DECISION_PATH = re.compile(r"(^|/)(adr|adrs|decisions?|rfcs?)(/|[-_.]|$)|(^|/)ADR[-_]?\d*|architecture-decision", re.I)
NOISE_FILES = re.compile(r"(\.lock|lock\.json|lock\.yaml|\.sum|\.min\.js|\.svg|\.map)$")
EXT_LANG = {
    ".py": "Python", ".ts": "TypeScript", ".tsx": "TypeScript", ".js": "JavaScript", ".jsx": "JavaScript",
    ".go": "Go", ".rs": "Rust", ".java": "Java", ".kt": "Kotlin", ".rb": "Ruby", ".php": "PHP", ".swift": "Swift",
    ".dart": "Dart", ".cs": "C#", ".vue": "Vue", ".svelte": "Svelte", ".sql": "SQL", ".sh": "Shell",
    ".tf": "Terraform", ".md": "Markdown", ".yml": "YAML", ".yaml": "YAML",
}
ENV_LINE = re.compile(r"^\s*#?\s*([A-Z][A-Z0-9]*)_[A-Z0-9_]+\s*=", re.M)


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def _clean_url(url: str) -> str:
    return re.sub(r"//[^/@]+@", "//", url)


def find_repos(root: Path, depth: int = 2) -> list[Path]:
    found: list[Path] = []

    def walk(d: Path, level: int) -> None:
        if (d / ".git").exists() and d != root:
            found.append(d)
            return  # 저장소 안의 저장소는 보지 않는다
        if level >= depth:
            return
        for c in sorted(d.iterdir()):
            if c.is_dir() and c.name not in SKIP_DIRS and not c.name.startswith("."):
                walk(c, level + 1)

    walk(root, 0)
    if not found and (root / ".git").exists():
        found.append(root)  # 단일 저장소 프로젝트
    return found


def scan_repo(repo: Path, root: Path, others: list[str]) -> dict:
    files = _git(repo, "ls-files").splitlines()
    fileset = set(files)
    top = {f.split("/", 1)[0] for f in files}

    def has(p: str) -> bool:
        return p in fileset or any(f.startswith(p.rstrip("/") + "/") for f in files)

    manifests = []
    for name, lang in MANIFESTS.items():
        if name.startswith("*"):
            hits = [f for f in files if f.endswith(name[1:])]
        else:
            hits = [f for f in files if f == name or f.endswith("/" + name)]
        hits = [h for h in hits if not any(s in h.split("/") for s in SKIP_DIRS)]
        manifests += [{"file": h, "kind": lang} for h in hits[:5]]

    langs = Counter(EXT_LANG[Path(f).suffix] for f in files if Path(f).suffix in EXT_LANG)
    docs = [f for f in files if f.lower().endswith((".md", ".mdx", ".rst", ".adoc")) and not NOISE_FILES.search(f)]
    decision_docs = [f for f in docs if DECISION_PATH.search(f)]
    # 본문에 ADR 형식이 있는 문서 (상태 줄 + 결정 절)
    for f in docs:
        if f in decision_docs or len(decision_docs) > 50:
            continue
        try:
            head = (repo / f).read_text(encoding="utf-8", errors="ignore")[:4000]
        except OSError:
            continue
        if re.search(r"^#+\s*(ADR|Decision|결정)\b", head, re.M | re.I) and re.search(r"(Status|상태)\s*[:|]", head):
            decision_docs.append(f)

    compose_services: list[str] = []
    for f in files:
        if re.search(r"(^|/)(docker-)?compose[^/]*\.ya?ml$", f):
            text = (repo / f).read_text(encoding="utf-8", errors="ignore")
            m = re.search(r"^services:\s*\n((?:[ \t]+.*\n|\s*\n)*)", text, re.M)
            if m:
                compose_services += re.findall(r"^  ([A-Za-z0-9_.-]+):", m.group(1), re.M)
    env_prefixes = Counter()
    for f in files:
        if re.search(r"(\.env\.example|\.env\.sample|env\.example|\.env\.template)$", f):
            env_prefixes.update(ENV_LINE.findall((repo / f).read_text(encoding="utf-8", errors="ignore")))

    mentions = {}
    for other in others:
        if other == repo.name:
            continue
        out = _git(repo, "grep", "-l", "-I", "-F", other, "--", ".", ":!*.lock", ":!*lock.json", ":!*.sum")
        hits = [h for h in out.splitlines() if h]
        if hits:
            mentions[other] = {"files": len(hits), "sample": hits[:5]}

    todo = _git(repo, "grep", "-c", "-I", "-E", r"\b(TODO|FIXME|XXX|HACK)\b", "--", ".", ":!*.lock")
    todo_count = sum(int(line.rsplit(":", 1)[1]) for line in todo.splitlines() if ":" in line)

    return {
        "name": repo.name,
        "path": repo.relative_to(root).as_posix() if repo != root else ".",
        "remote": _clean_url(_git(repo, "remote", "get-url", "origin")),
        "branch": _git(repo, "rev-parse", "--abbrev-ref", "HEAD"),
        "default_branch": _git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD").removeprefix("origin/"),
        "head": _git(repo, "rev-parse", "--short", "HEAD"),
        "dirty": len(_git(repo, "status", "--porcelain").splitlines()),
        "commits": int(_git(repo, "rev-list", "--count", "HEAD") or 0),
        "first_commit": _git(repo, "log", "--reverse", "--format=%ad", "--date=short").split("\n", 1)[0],
        "last_commit": _git(repo, "log", "-1", "--format=%ad", "--date=short"),
        "contributors": len(_git(repo, "shortlog", "-sn", "HEAD").splitlines()),
        "recent": _git(repo, "log", "-15", "--format=%ad %s", "--date=short").splitlines(),
        "files": len(files),
        "languages": langs.most_common(6),
        "manifests": manifests,
        "locks": [f for f in files if Path(f).name in LOCKS and not any(s in f.split("/") for s in SKIP_DIRS)][:8],
        "ci": [c for c in CI_FILES if has(c)],
        "docker": [f for f in files if Path(f).name.startswith("Dockerfile")][:5],
        "compose_services": sorted(set(compose_services)),
        "ai_guides": [g for g in AI_GUIDES if has(g)],
        "readme": next((f for f in files if f.lower() in ("readme.md", "readme.rst", "readme")), ""),
        "docs": docs[:60],
        "docs_total": len(docs),
        "decision_docs": decision_docs[:40],
        "env_prefixes": [p for p, _ in env_prefixes.most_common(5)],
        "mentions": mentions,
        "todo_count": todo_count,
        "top_level": sorted(top)[:40],
    }


def scan(root: Path, depth: int = 2) -> dict:
    root = root.resolve()
    repos = find_repos(root, depth)
    names = [r.name for r in repos]
    loose_docs = [p.name for p in sorted(root.glob("*.md"))] if repos and repos[0] != root else []
    return {
        "root": str(root),
        "scanned": date.today().isoformat(),
        "workspace_repo": (root / ".git").exists() and (not repos or repos[0] != root),
        "loose_docs": loose_docs,
        "repos": [scan_repo(r, root, names) for r in repos],
    }


def infer_uses(result: dict) -> dict[str, list[str]]:
    """다른 저장소 이름을 2개 파일 이상에서 언급하면 읽는 관계로 본다(초안. 사람이 확인)."""
    return {r["name"]: sorted(o for o, m in r["mentions"].items() if m["files"] >= 2) for r in result["repos"]}


def to_markdown(result: dict) -> str:
    out = [f"# 워크스페이스 스캔 ({result['scanned']})", "", f"루트: `{result['root']}`", ""]
    if result["loose_docs"]:
        out += ["루트의 git 밖 문서: " + ", ".join(f"`{d}`" for d in result["loose_docs"]), ""]
    uses = infer_uses(result)
    out += ["| 저장소 | 원격 | 브랜치 | 커밋 | 기간 | 인원 | 언어 | AI 지침 | 결정 문서 | TODO |", "|" + "---|" * 10]
    for r in result["repos"]:
        langs = ", ".join(f"{lang}" for lang, _ in r["languages"][:3])
        out.append(
            f"| {r['name']} | {r['remote'] or '-'} | {r['branch']} | {r['head']} ({r['commits']}) "
            f"| {r['first_commit']}~{r['last_commit']} | {r['contributors']} | {langs} "
            f"| {', '.join(r['ai_guides']) or '-'} | {len(r['decision_docs'])} | {r['todo_count']} |"
        )
    for r in result["repos"]:
        out += ["", f"## {r['name']}", ""]
        if r["dirty"]:
            out.append(f"- 커밋 안 한 변경: {r['dirty']}개")
        manifests = ", ".join(m["file"] for m in r["manifests"]) or "-"
        out.append(f"- 매니페스트: {manifests}; lock: {', '.join(r['locks']) or '-'}")
        out.append(f"- CI: {', '.join(r['ci']) or '-'}; Docker: {', '.join(r['docker']) or '-'}")
        if r["compose_services"]:
            out.append(f"- compose 서비스: {', '.join(r['compose_services'])}")
        if r["env_prefixes"]:
            out.append(f"- 환경 변수 접두사: {', '.join(r['env_prefixes'])}")
        out.append(f"- 문서 {r['docs_total']}개. README: `{r['readme'] or '-'}`")
        if r["decision_docs"]:
            out.append("- 결정 문서: " + ", ".join(f"`{d}`" for d in r["decision_docs"]))
        if r["mentions"]:
            out.append("- 다른 저장소 언급: " + "; ".join(
                f"{o} {m['files']}곳 (`{'`, `'.join(m['sample'][:3])}`)" for o, m in r["mentions"].items()))
        if uses[r["name"]]:
            out.append(f"- uses 초안: {', '.join(uses[r['name']])}")
        out += ["- 최근 커밋:", *[f"  - {c}" for c in r["recent"][:10]]]
    return "\n".join(out) + "\n"


# ── init ─────────────────────────────────────────────────────────────
KIT_PLACEHOLDER = (
    '# kit = "git+https://github.com/Junkling/ai-native-workspace-kit.git@v0.3.0#subdirectory=kit/collab"'
    "  # ./ws 가 uvx 로 받아 쓰는 키트 위치"
)
# 프로젝트에 두는 실행기. 키트 코드는 복사하지 않고, 설치된 도구나 uvx 로 같은 버전을 쓴다.
LAUNCHER = r"""#!/bin/sh
# 워크스페이스 도구 실행기 (collab-ws). 사용법: ./ws --help
# 찾는 순서: tools/collab_ws(복사본) → 설치된 collab-ws → uvx 로 workspace.toml 의 kit 받아 실행
# Python 3.11+ 고르기 (macOS 기본 python3 는 3.9 일 수 있다). 없으면 uv 가 받아 쓴다
pick_python() {
  for p in python3.13 python3.12 python3.11 python3 python; do
    command -v "$p" >/dev/null 2>&1 || continue
    if "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
      echo "$p"; return 0
    fi
  done
  return 1
}
run_module() {  # $1 = PYTHONPATH 에 넣을 폴더, 나머지 = 인자
  src="$1"; shift
  if py="$(pick_python)"; then
    PYTHONPATH="$src${PYTHONPATH:+:$PYTHONPATH}" exec "$py" -m collab_ws "$@"
  elif command -v uv >/dev/null 2>&1; then
    PYTHONPATH="$src${PYTHONPATH:+:$PYTHONPATH}" exec uv run -q --no-project --python 3.12 python -m collab_ws "$@"
  fi
  echo "ws: Python 3.11 이상이 필요합니다 (또는 uv 를 설치하면 자동으로 받습니다: https://docs.astral.sh/uv/)" >&2
  exit 1
}
d="$(cd "$(dirname "$0")" && pwd)"
if [ -d "$d/tools/collab_ws" ]; then run_module "$d/tools" "$@"; fi
if command -v collab-ws >/dev/null 2>&1; then exec collab-ws "$@"; fi
kit="${COLLAB_KIT:-$(sed -n 's/^kit *= *"\([^"]*\)".*/\1/p' "$d/workspace.toml" | head -n 1)}"
if [ -n "$kit" ] && command -v uvx >/dev/null 2>&1; then exec uvx -q --from "$kit" collab-ws "$@"; fi
echo "ws: 키트를 찾지 못했습니다. 둘 중 하나:" >&2
echo "  uv tool install '<kit 위치>'   (또는 pipx install '<kit 위치>')" >&2
echo "  workspace.toml [workspace] kit 를 적고 uv 설치 (uvx 로 자동 실행)" >&2
exit 1
"""

def manifest_from_scan(result: dict, name: str, kit: str | None = None) -> str:
    uses = infer_uses(result)
    lines = [
        "# 워크스페이스 매니페스트 — `./ws sync` 가 아래 모듈을 이 폴더 안에 받는다.",
        f"# `ws init` 이 {result['scanned']} 스캔으로 만든 초안이다. role 과 uses 를 확인하고 고친다.",
        "# status: active · incoming(합류 중, `ws add`) · merging · planned(저장소 없음) · archived",
        "",
        "[workspace]",
        f'name = "{name}"',
        f'kit = "{kit}"  # ./ws 가 uvx 로 받아 쓰는 키트 위치' if kit else KIT_PLACEHOLDER,
        'decisions = "decisions"',
        'status = "status.md"',
    ]
    for r in result["repos"]:
        if r["path"] == ".":
            continue
        branch = r["default_branch"] or r["branch"] or "main"
        lines += [
            "",
            f"[modules.{_toml_key(r['name'])}]",
            f'url = "{r["remote"]}"' if r["remote"] else '# url = ""  # 원격 없음: 정해서 채운다',
            f'branch = "{branch}"',
            'status = "active"',
            'role = ""  # TODO 한 줄 역할',
            f"uses = {json.dumps(uses[r['name']], ensure_ascii=False)}",
        ]
        if r["path"] != r["name"]:
            lines.append(f'path = "{r["path"]}"')
    return "\n".join(lines) + "\n"


def _toml_key(name: str) -> str:
    return name if re.fullmatch(r"[A-Za-z0-9_-]+", name) else json.dumps(name)


def init(root: Path, templates: Path, name: str | None, marketplace: str | None,
         kit: str | None = None, vendor: bool = False) -> list[str]:
    """뼈대를 만든다. 만든 파일과 건너뛴 파일을 돌려준다. 있는 파일은 덮어쓰지 않는다."""
    root = root.resolve()
    result = scan(root)
    name = name or root.name
    report: list[str] = []

    def put(rel: str, content: str | None = None, src: Path | None = None) -> None:
        dst = root / rel
        if dst.exists():
            report.append(f"건너뜀(있음) {rel}")
            return
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src is not None:
            shutil.copyfile(src, dst)
        else:
            dst.write_text(content or "", encoding="utf-8")
        report.append(f"만듦 {rel}")

    put("workspace.toml", manifest_from_scan(result, name, kit))
    # AGENTS.md 가 원본(Codex 등은 이것만 읽는다), CLAUDE.md 는 그것을 불러온다(Claude Code)
    put("AGENTS.md", (templates / "AGENTS.md").read_text(encoding="utf-8").replace("{{project}}", name))
    put("CLAUDE.md", "@AGENTS.md\n")
    put("status.md", src=templates / "status.md")
    put("decisions/README.md", src=templates / "decisions/README.md")
    put("decisions/_template.md", src=templates / "decisions/_template.md")
    put("log/README.md", src=templates / "log/README.md")
    # 리뷰 요청 템플릿: GitLab 과 GitHub 위치 둘 다 (원격을 옮기거나 미러해도 그대로 쓰도록)
    from .work import TEMPLATE_PATHS, WORK_TEMPLATE

    for host_paths in TEMPLATE_PATHS.values():  # 업무 종류(code·design·doc)마다
        for w, rel in host_paths.items():
            put(rel, src=templates / WORK_TEMPLATE[w])
    if vendor:
        dst = root / "tools" / "collab_ws"
        if dst.exists():
            report.append("건너뜀(있음) tools/collab_ws")
        else:
            shutil.copytree(templates.parent, dst, ignore=shutil.ignore_patterns("__pycache__"))
            report.append("만듦 tools/collab_ws (키트 복사본: 키트를 올릴 때 다시 복사해야 한다)")
    put("ws", LAUNCHER)
    (root / "ws").chmod(0o755)

    # .gitignore: 모듈 폴더를 뺀다 (있으면 빠진 줄만 덧붙임)
    gi = root / ".gitignore"
    base = (templates / "gitignore").read_text(encoding="utf-8")
    module_lines = [f"/{r['path']}/" for r in result["repos"] if r["path"] != "."]
    if gi.exists():
        have = gi.read_text(encoding="utf-8").splitlines()
        add = [line for line in module_lines + [".claude/settings.local.json", "/.collab/"] if line not in have]
        if add:
            gi.write_text("\n".join(have + ["", "# collab: 모듈 폴더와 로컬 파일", *add]) + "\n", encoding="utf-8")
            report.append(f"덧붙임 .gitignore ({len(add)}줄)")
    else:
        gi.write_text(base + "\n".join(module_lines) + "\n/.collab/\n", encoding="utf-8")
        report.append("만듦 .gitignore")

    if marketplace:
        report.append(_write_team_settings(root, marketplace))

    out = root / ".collab"
    out.mkdir(exist_ok=True)
    (out / "scan.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "scan.md").write_text(to_markdown(result), encoding="utf-8")
    report.append("만듦 .collab/scan.md, .collab/scan.json (커밋 안 함, 분석 재료)")
    return report


def _write_team_settings(root: Path, marketplace: str) -> str:
    """팀원이 이 폴더를 신뢰하면 collab 플러그인 설치를 제안받게 한다."""
    f = root / ".claude" / "settings.json"
    data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    if re.match(r"^(https?://|git@|ssh://)", marketplace):
        source = {"source": "git", "url": marketplace}
    elif re.fullmatch(r"[\w.-]+/[\w.-]+", marketplace):
        source = {"source": "github", "repo": marketplace}
    else:
        source = {"source": "directory", "path": marketplace}
    data.setdefault("extraKnownMarketplaces", {})["workspace-kit"] = {"source": source}
    data.setdefault("enabledPlugins", {})["collab@workspace-kit"] = True
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return "갱신 .claude/settings.json (collab 플러그인 권장)"
