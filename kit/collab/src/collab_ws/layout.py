"""워크스페이스 저장소의 배치 — 올릴 수 있는 경로만 허용하고(.gitignore 허용 목록), 경로·저장소 중복을 찾는다.

워크스페이스 저장소에는 워크스페이스 파일(지침, 결정, 현황, 로그, 문서, 매니페스트, 리뷰 템플릿 …)만 올린다.
그 밖의 최상위 항목(모듈 폴더, 실수로 받은 다른 저장소, 개인 폴더)은 `.gitignore` 의 관리 블록이 모두 뺀다:

  # >>> collab-ws …
  /*                    최상위를 전부 빼고
  !/AGENTS.md           허용 목록만 다시 넣는다
  …
  # <<< collab-ws

허용 목록 = 키트 기본값 + workspace.toml `[workspace] paths = ["designs/", …]` (프로젝트가 더하는 경로).
모듈 경로가 허용 목록과 겹치면 안 된다(모듈 코드가 워크스페이스에 올라간다).
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

BEGIN = "# >>> collab-ws: 워크스페이스 저장소에는 아래 경로만 올린다 (`ws ignore` 가 관리, 추가: [workspace] paths)"
END = "# <<< collab-ws"
DEFAULT_PATHS = [
    ".gitignore", "AGENTS.md", "CLAUDE.md", "CONVENTIONS.md", "README.md", "status.md",
    "workspace.toml", "workspace.lock", "ws",
    "decisions/", "docs/", "log/", ".gitlab/", ".github/",
]
# 폴더 안의 일부만 허용하는 경로 (상위 폴더, 허용할 하위 경로)
PARTIAL = [(".claude/", ".claude/settings.json"), ("tools/", "tools/collab_ws/")]


def allowed(data: dict) -> list[str]:
    extra = data.get("workspace", {}).get("paths", [])
    out = list(DEFAULT_PATHS)
    for p in ([extra] if isinstance(extra, str) else extra):
        p = p.strip().lstrip("/")
        if p and p not in out:
            out.append(p)
    return out


def top(p: str) -> str:
    """경로의 최상위 이름 (끝의 / 없이)."""
    return p.strip("/").split("/", 1)[0]


def render(data: dict) -> str:
    lines = [BEGIN, "/*"]
    for p in allowed(data):
        lines.append(f"!/{p}")
    for parent, child in PARTIAL:
        lines += [f"!/{parent}", f"/{parent}*", f"!/{child}"]
    lines.append(END)
    return "\n".join(lines) + "\n"


def module_lines(data: dict) -> set[str]:
    out = set()
    for name, spec in data.get("modules", {}).items():
        p = spec.get("path", name).strip("/")
        out |= {f"/{p}/", f"/{p}", f"{p}/"}
    return out


def apply(root: Path, data: dict) -> str:
    """관리 블록을 맨 위에 넣거나 갱신한다. 블록 덕에 필요 없어진 모듈 줄과 옛 collab 머리줄은 지운다."""
    gi = root / ".gitignore"
    text = gi.read_text(encoding="utf-8") if gi.exists() else ""
    rest = re.sub(re.escape(BEGIN) + r".*?" + re.escape(END) + r"\n?", "", text, flags=re.S)
    drop = module_lines(data) | {"# collab: 모듈 폴더 (각자의 저장소, ws sync 가 넣는다)",
                                 "# collab: 모듈 폴더와 로컬 파일"}
    kept = [ln for ln in rest.splitlines() if ln.strip() not in drop]
    while kept and not kept[0].strip():
        kept.pop(0)
    new = render(data) + ("\n" + "\n".join(kept).rstrip("\n") + "\n" if kept else "")
    if new == text:
        return "· .gitignore 허용 목록 그대로"
    gi.write_text(new, encoding="utf-8")
    return "✓ .gitignore 허용 목록 갱신 (이 변경은 워크스페이스 MR 로)"


def write_target_problem(root: Path, data: dict, target: Path) -> str | None:
    """워크스페이스 루트 안의 파일을 만들거나 고칠 때, 허용 경로 밖이면 이유를 돌려준다.

    모듈 폴더 안(모듈 자신의 파일), 허용 목록, 로컬 설정(.claude/), 도구 작업 폴더(.collab/)는 된다.
    """
    try:
        rel = target.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None
    first = top(rel)
    modules = {top(s.get("path", n)) for n, s in data.get("modules", {}).items() if s.get("kind") != "link"}
    if first in modules or first in (".claude", ".collab", ".git"):
        return None
    for p in allowed(data):
        if rel == p.rstrip("/") or (p.endswith("/") and rel.startswith(p)):
            return None
    for _parent, child in PARTIAL:
        if rel == child.rstrip("/") or (child.endswith("/") and rel.startswith(child)):
            return None
    return (f"{rel} 는 워크스페이스 저장소의 허용 경로 밖이라 git 에 올라가지 않는다. 워크스페이스 관리 문서는 "
            "decisions/(결정), status.md(현황), log/(인계), docs/<주제>/(설계·분석·회의), 루트 지침 파일에만 만든다. "
            "새 최상위 경로가 꼭 필요하면 workspace.toml [workspace] paths 에 더하고 `ws ignore` 를 MR 로.")


def stray_docs(root: Path, data: dict) -> list[str]:
    """루트에 있는 허용 목록 밖 문서 파일 (만들었지만 공유되지 않는 것)."""
    out = []
    for f in sorted(root.glob("*")) if root.is_dir() else []:
        if f.is_file() and f.suffix.lower() in (".md", ".txt", ".rst", ".adoc") and \
                write_target_problem(root, data, f):
            out.append(f.name)
    return out


def _norm_url(url: str) -> str:
    from .forge import web_url

    host, web = web_url(url)
    return (web or url).lower().rstrip("/").removesuffix(".git")


def problems(root: Path, data: dict) -> list[str]:
    """배치 문제: 허용 목록 없음, 모듈 경로와 워크스페이스 경로 겹침, 경로·저장소 중복, 선언 안 된 저장소."""
    out = []
    gi = root / ".gitignore"
    if (root / ".git").exists() and (not gi.exists() or BEGIN not in gi.read_text(encoding="utf-8")):
        out.append("(workspace): .gitignore 에 허용 목록이 없음 → `ws ignore` (워크스페이스 경로 밖은 모두 제외)")
    reserved = {top(p) for p in allowed(data)} | {top(p) for p, _ in PARTIAL} | {".git", ".collab"}
    paths: dict[str, str] = {}
    urls: dict[str, str] = {}
    for name, spec in data.get("modules", {}).items():
        if spec.get("kind") == "link":
            continue
        p = spec.get("path", name).strip("/")
        if top(p) in reserved:
            out.append(f"{name}: 경로 {p}/ 가 워크스페이스 경로({top(p)})와 겹침 "
                       "→ workspace.toml 의 path 를 바꾼다")
        if p in paths:
            out.append(f"{name}: 경로 {p}/ 를 {paths[p]} 도 씀 → 한쪽 path 를 바꾼다")
        paths.setdefault(p, name)
        if spec.get("url"):
            u = _norm_url(spec["url"])
            if u in urls:
                out.append(f"{name}: 저장소 {spec['url']} 가 {urls[u]} 와 같음 → 같은 저장소를 두 번 받지 않는다")
            urls.setdefault(u, name)
    for name in stray_docs(root, data):
        out.append(f"(workspace): {name} 는 허용 경로 밖이라 공유되지 않는 문서 → docs/<주제>/ 로 옮기거나 지운다")
    declared = {top(p) for p in paths}
    for d in sorted(root.iterdir()) if root.is_dir() else []:
        if d.is_dir() and (d / ".git").exists() and d.name not in declared:
            remote = subprocess.run(["git", "-C", str(d), "remote", "get-url", "origin"], capture_output=True,
                                    text=True).stdout.strip()
            same = urls.get(_norm_url(remote)) if remote else None
            hint = f" — {same} 와 같은 저장소의 사본" if same else ""
            out.append(f"{d.name}/: workspace.toml 에 없는 저장소{hint} → `ws add {d.name} --url …` 로 합류하거나 "
                       "워크스페이스 밖으로 옮긴다 (워크스페이스 저장소에는 올라가지 않는다)")
    return out


def collisions_for_new(data: dict, name: str, path: str | None, url: str | None) -> list[str]:
    """ws add 전에: 새 모듈이 기존 모듈·워크스페이스 경로와 겹치는지."""
    trial = {**data, "modules": {**data.get("modules", {}), name: {"path": path or name, "url": url or ""}}}
    return [p for p in problems(Path("/nonexistent"), trial) if p.startswith(f"{name}:")]
