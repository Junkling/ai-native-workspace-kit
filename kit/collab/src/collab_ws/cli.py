#!/usr/bin/env python3
"""ws (collab-ws) — 워크스페이스 매니페스트(workspace.toml)대로 모듈을 맞추고 상태를 보여 준다.

표준 라이브러리만 쓴다(Python 3.11+). 워크스페이스 루트는 현재 폴더에서 위로 올라가며
workspace.toml 이 있는 첫 폴더다. 그래서 모듈 폴더 안에서 실행해도 된다.

  ws sync [--locked] [모듈…]   없으면 clone, 있으면 fetch + fast-forward. --locked 는 workspace.lock 의 커밋으로 맞춘다
  ws status [--fetch]          모듈별 브랜치·커밋·변경 파일·원격 대비·lock 일치
  ws lock                      지금 각 모듈의 HEAD 커밋을 workspace.lock 에 적는다
  ws link                      모듈마다 `uses` 에 적은 모듈을 Claude Code 가 볼 수 있게 한다
                               (.claude/settings.local.json 의 additionalDirectories, .git/info/exclude 로 커밋 안 됨)
  ws brief                     SessionStart 훅용 짧은 요약 (lock 어긋남, 대기 중 결정)
  ws decisions [--open]        결정 기록 목록
  ws add <이름> --url <주소> | --link <주소> [--role R] [--uses a,b] [--work W] [--mcp M] [--owner U]
                               진행 중에 모듈 합류: status = incoming 으로 적고, 받고, .collab/join-<이름>.md 에 분석
  ws ready <이름> [--promote] [--json]
                               합류 준비 점검(역할, 합류 결정, 지침, 템플릿, 제외, CI, 잠금). --promote 로 active
  ws ignore [--check]          워크스페이스 .gitignore 를 허용 목록으로 (모듈·다른 저장소는 모두 제외),
                               경로·저장소 중복 점검
  ws links [모듈…] [--json]     링크 모듈(git 밖: Figma, Notion …)의 주소·읽을 MCP·담당자, 이슈 관리 위치
  ws review <모듈> [--json]     업무 종류(code·design·doc)에 맞는 검증 단계, 리뷰 템플릿, 승인 후보
  ws mcp [--root R] [--print-config]
                               위 읽기 명령들을 MCP 서버(stdio)로 연다 (Claude Desktop·Codex 등 터미널 없는 곳에서)

브랜치·MR 규칙 (보호 브랜치 = main, master, 모듈의 기본 브랜치, [workspace] protected):
  ws branch <type>/<이슈>-<요약> <모듈…> [--workspace]   origin 기본 브랜치에서 같은 이름의 작업 브랜치를 만든다
  ws check                     보호 브랜치에서 작업 중인지, 브랜치 이름, 뒤처짐, 오래된 브랜치를 본다
  ws guard                     모든 저장소에 로컬 git 훅(pre-commit, pre-push)을 깐다 (커밋되지 않음)
  ws forge [모듈…] [--json]      Git 호스트(GitHub/GitLab), 웹 주소, 리뷰 요청(PR/MR) 만드는 명령·템플릿 위치·보호 설정
  ws forge --setup [--install]  호스트(GitHub/GitLab)에 맞게 준비: gh/glab 설치(--install: 공식 릴리스),
                               로그인 확인, 리뷰 요청 템플릿, 저장소 보호·합치기 설정 점검 (읽기만)
  ws forge [모듈…] --links [--base <ref>]
                               바뀐 파일마다 커밋에 고정된 웹 링크 (리뷰 요청 개요에 붙이는 마크다운)
  ws drift [모듈…] [--merged] [--json]
                               기획·결정·계약과 어긋날 수 있는 변경 신호, 다른 브랜치와 겹침,
                               승인 후보 ([team], [approvals])

기존 프로젝트를 워크스페이스로 만들 때 (workspace.toml 이 없어도 된다):
  ws scan [폴더] [--json]      하위 git 저장소를 찾아 사실만 모은다 (원격, 언어, 문서·결정 문서, 서로 언급, 최근 커밋)
  ws init [폴더] [--name N] [--marketplace URL]
                               scan 결과로 workspace.toml 초안과 템플릿 파일을 만든다. 있는 파일은 덮어쓰지 않는다

변경하는 명령(sync, lock, link)은 작업 중인 변경이 있는 모듈은 건드리지 않고 알려만 준다.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__, work

MANIFEST = "workspace.toml"
LOCKFILE = "workspace.lock"


# ── 매니페스트 ────────────────────────────────────────────────────────
@dataclass
class Module:
    name: str
    path: Path
    url: str = ""
    branch: str = "main"
    status: str = "active"  # active | planned | merging | archived
    role: str = ""
    uses: list[str] = field(default_factory=list)
    kind: str = "repo"  # repo | link (git 밖의 결과물: Figma, Notion … 주소만 둔다)
    work: str = "code"  # code | design | doc
    mcp: str = ""

    @property
    def cloneable(self) -> bool:
        return self.kind == "repo" and bool(self.url) and self.status != "planned"


@dataclass
class Workspace:
    root: Path
    name: str
    decisions_dir: Path
    status_file: Path
    modules: list[Module]

    def module(self, name: str) -> Module:
        for m in self.modules:
            if m.name == name:
                return m
        raise SystemExit(f"ws: 매니페스트에 없는 모듈: {name}")


def find_root(start: Path) -> Path | None:
    for p in [start, *start.parents]:
        if (p / MANIFEST).is_file():
            return p
    return None


def load(start: Path | None = None) -> Workspace:
    root = find_root((start or Path.cwd()).resolve())
    if root is None:
        raise SystemExit(f"ws: {MANIFEST} 를 찾지 못했습니다 (현재 폴더와 상위 폴더)")
    data = tomllib.loads((root / MANIFEST).read_text(encoding="utf-8"))
    ws = data.get("workspace", {})
    modules = [
        Module(
            name=name,
            path=root / spec.get("path", name),
            url=spec.get("url", ""),
            branch=spec.get("branch", "main"),
            status=spec.get("status", "active"),
            role=spec.get("role", ""),
            uses=list(spec.get("uses", [])),
            kind=work.kind_of(spec),
            work=work.work_of(spec),
            mcp=spec.get("mcp", ""),
        )
        for name, spec in data.get("modules", {}).items()
    ]
    return Workspace(
        root=root,
        name=ws.get("name", root.name),
        decisions_dir=root / ws.get("decisions", "decisions"),
        status_file=root / ws.get("status", "status.md"),
        modules=modules,
    )


def read_lock(ws: Workspace) -> dict[str, str]:
    f = ws.root / LOCKFILE
    if not f.is_file():
        return {}
    data = tomllib.loads(f.read_text(encoding="utf-8"))
    return {k: v.get("commit", "") for k, v in data.get("modules", {}).items()}


# ── git ──────────────────────────────────────────────────────────────
def git(repo: Path, *args: str, check: bool = True) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or f"git {' '.join(args)} 실패")
    return r.stdout.strip()


def is_repo(p: Path) -> bool:
    return (p / ".git").exists()


def head(p: Path) -> str:
    return git(p, "rev-parse", "HEAD")


def dirty(p: Path) -> int:
    out = git(p, "status", "--porcelain")
    return len(out.splitlines()) if out else 0


def current_branch(p: Path) -> str:
    return git(p, "rev-parse", "--abbrev-ref", "HEAD")


def ahead_behind(p: Path, branch: str) -> tuple[int, int] | None:
    out = git(p, "rev-list", "--left-right", "--count", f"origin/{branch}...HEAD", check=False)
    if not out:
        return None
    behind, ahead = (int(x) for x in out.split())
    return ahead, behind


# ── 명령 ─────────────────────────────────────────────────────────────
def cmd_sync(ws: Workspace, names: list[str], locked: bool) -> int:
    lock = read_lock(ws) if locked else {}
    if locked and not lock:
        print(f"ws: {LOCKFILE} 가 없습니다. 먼저 `ws lock`")
        return 1
    rc = 0
    for m in _select(ws, names):
        if m.cloneable:
            _ensure_ignored(ws, m)
        if m.kind == "link":
            print(f"· {m.name}: 링크 모듈({m.work}) — 받지 않음" + (f", MCP {m.mcp} 로 읽는다" if m.mcp else ""))
            continue
        if not m.cloneable:
            print(f"· {m.name}: {m.status} — 받을 저장소 없음")
            continue
        try:
            if not is_repo(m.path):
                if m.path.exists() and any(m.path.iterdir()):
                    print(f"! {m.name}: {m.path} 가 비어 있지 않은데 git 저장소가 아닙니다. 건너뜀")
                    rc = 1
                    continue
                subprocess.run(["git", "clone", "-b", m.branch, m.url, str(m.path)], check=True)
            else:
                git(m.path, "fetch", "--prune", "origin")
            n = dirty(m.path)
            if n:
                print(f"! {m.name}: 커밋 안 한 변경 {n}개 — 맞추지 않음")
                rc = 1
                continue
            if locked:
                sha = lock.get(m.name)
                if not sha:
                    print(f"! {m.name}: lock 에 없음")
                    rc = 1
                    continue
                git(m.path, "checkout", "--quiet", sha)
                print(f"✓ {m.name}: lock {sha[:7]}")
            else:
                if current_branch(m.path) != m.branch:
                    git(m.path, "checkout", "--quiet", m.branch)
                git(m.path, "merge", "--ff-only", "--quiet", f"origin/{m.branch}")
                print(f"✓ {m.name}: {m.branch} {head(m.path)[:7]}")
        except (RuntimeError, subprocess.CalledProcessError) as e:
            print(f"! {m.name}: {e}")
            rc = 1
    return rc


def cmd_status(ws: Workspace, fetch: bool) -> int:
    lock = read_lock(ws)
    print(f"{ws.name}  ({ws.root})")
    rows = [("모듈", "상태", "브랜치", "커밋", "변경", "원격", "lock")]
    for m in ws.modules:
        if m.kind == "link":
            rows.append((m.name, m.status, f"링크·{m.work}", "-", "-", f"MCP {m.mcp}" if m.mcp else "-", "-"))
            continue
        if not is_repo(m.path):
            rows.append((m.name, m.status, "-", "-", "-", "-", "없음" if m.cloneable else "-"))
            continue
        if fetch:
            git(m.path, "fetch", "--prune", "origin", check=False)
        sha = head(m.path)
        ab = ahead_behind(m.path, m.branch)
        remote = "?" if ab is None else ("같음" if ab == (0, 0) else f"+{ab[0]} -{ab[1]}")
        want = lock.get(m.name)
        lk = "-" if not want else ("일치" if sha == want else f"다름({want[:7]})")
        rows.append((m.name, m.status, current_branch(m.path), sha[:7], str(dirty(m.path)), remote, lk))
    widths = [max(_w(r[i]) for r in rows) for i in range(len(rows[0]))]
    for r in rows:
        print("  ".join(c + " " * (w - _w(c)) for c, w in zip(r, widths, strict=True)))
    return 0


def cmd_lock(ws: Workspace) -> int:
    lines = [
        "# workspace.lock — `ws lock` 이 쓴다. 손으로 고치지 않는다.",
        "# `ws sync --locked` 가 모든 모듈을 이 커밋으로 맞춘다.",
        "",
    ]
    rc = 0
    for m in ws.modules:
        if not is_repo(m.path):
            continue
        n = dirty(m.path)
        if n:
            print(f"! {m.name}: 커밋 안 한 변경 {n}개 — HEAD 를 그대로 적지만, 그 변경은 lock 에 없음")
            rc = 1
        sha = head(m.path)
        lines += [f"[modules.{m.name}]", f'commit = "{sha}"', f'branch = "{m.branch}"', ""]
        print(f"✓ {m.name}: {sha[:7]}")
    (ws.root / LOCKFILE).write_text("\n".join(lines), encoding="utf-8")
    return rc


def cmd_link(ws: Workspace) -> int:
    for m in ws.modules:
        if not is_repo(m.path) or not m.uses:
            continue
        dirs = []
        for u in m.uses:
            other = ws.module(u)
            dirs.append(str(Path("..") / other.path.relative_to(ws.root)) if other.path.exists() else None)
        dirs = [d for d in dirs if d]
        # 루트(공통 문서·결정 기록)도 본다
        dirs.insert(0, "..")
        exclude = m.path / ".git" / "info" / "exclude"
        entry = ".claude/settings.local.json"
        text = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
        if entry not in text.splitlines():
            exclude.parent.mkdir(parents=True, exist_ok=True)
            exclude.write_text(text.rstrip("\n") + ("\n" if text else "") + entry + "\n", encoding="utf-8")
        f = m.path / entry
        data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        perms = data.setdefault("permissions", {})
        have = perms.setdefault("additionalDirectories", [])
        for d in dirs:
            if d not in have:
                have.append(d)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"✓ {m.name}: {', '.join(have)}")
    return 0


DECISION_STATE = re.compile(r"^- 상태:\s*(\S+)", re.M)
DECISION_TITLE = re.compile(r"^#\s+(.+)$", re.M)


def decisions(ws: Workspace) -> list[tuple[str, str, str]]:
    out = []
    if not ws.decisions_dir.is_dir():
        return out
    for f in sorted(ws.decisions_dir.glob("[0-9][0-9][0-9][0-9]-*.md")):
        text = f.read_text(encoding="utf-8")
        title = DECISION_TITLE.search(text)
        state = DECISION_STATE.search(text)
        out.append((f.name, title.group(1) if title else f.stem, state.group(1) if state else "?"))
    return out


def cmd_decisions(ws: Workspace, only_open: bool) -> int:
    for name, title, state in decisions(ws):
        if only_open and state not in ("Proposed", "Open"):
            continue
        print(f"{state:<11} {title}  ({ws.decisions_dir.name}/{name})")
    return 0


def _missing_forge_cli(ws: Workspace) -> list[str]:
    """세션 안내용: 저장소들의 호스트에 맞는 CLI(glab/gh)가 설치돼 있는지만 본다 (네트워크 없음)."""
    from . import forge

    try:
        override = tomllib.loads((ws.root / MANIFEST).read_text(encoding="utf-8")).get("workspace", {}).get("host", "")
    except (OSError, tomllib.TOMLDecodeError):
        override = ""
    kinds = set()
    for repo in [ws.root] + [m.path for m in ws.modules if m.cloneable]:
        if not (repo / ".git").exists():
            continue
        remote = subprocess.run(["git", "-C", str(repo), "remote", "get-url", "origin"],
                                capture_output=True, text=True, check=False).stdout
        host, _ = forge.web_url(remote)
        kinds.add(forge.kind_of(host, override))
    need = {"gitlab": "glab", "github": "gh"}
    local = Path.home() / ".local" / "bin"
    return sorted(c for k, c in need.items() if k in kinds and not shutil.which(c) and not (local / c).exists())


def cmd_brief(ws: Workspace) -> int:
    lock = read_lock(ws)
    notes = []
    for m in ws.modules:
        if not is_repo(m.path):
            if m.cloneable:
                notes.append(f"- {m.name}: 아직 받지 않음 (`ws sync`)")
            continue
        sha = head(m.path)
        want = lock.get(m.name)
        if want and sha != want:
            notes.append(f"- {m.name}: HEAD {sha[:7]} ≠ lock {want[:7]}")
    pending = [t for _, t, s in decisions(ws) if s in ("Proposed", "Open")]
    rel = lambda p: p.relative_to(ws.root).as_posix()  # noqa: E731
    guide = _guide(ws.root)
    print(f"[workspace {ws.name}] 공통 지침: {guide} · 현황: {rel(ws.status_file)} · 결정: {rel(ws.decisions_dir)}/"
          f"  (루트 {ws.root})")
    top = git(Path.cwd(), "rev-parse", "--show-toplevel", check=False)
    if top and Path(top).resolve() != ws.root.resolve():
        # 모듈 저장소 안에서 시작한 세션. Codex 는 git 루트 위의 지침 파일을 읽지 않으므로 핵심 규칙을 여기서 준다
        print(f"이 세션은 모듈 저장소 안에서 시작했다. 작업 전에 {ws.root / guide} 를 읽는다.")
        rules = _section(ws.root / guide, "Hard rules")
        if rules:
            print("워크스페이스 Hard rules:\n" + rules)
    incoming = [m.name for m in ws.modules if m.status == "incoming"]
    if incoming:
        print("합류 중(incoming): " + ", ".join(incoming) + " — 다른 모듈이 새로 기대는 변경은 합류 결정의 범위만, "
              "준비 점검 `ws ready <이름>`")
    linked = [f"{m.name}({m.work}{', MCP ' + m.mcp if m.mcp else ''})" for m in ws.modules if m.kind == "link"]
    if linked:
        print("링크 모듈(git 밖, `ws links`): " + ", ".join(linked))
    if pending:
        print(f"대기 중 결정 {len(pending)}건: " + "; ".join(pending[:6]) + (" …" if len(pending) > 6 else ""))
    notes += [f"- {w}" for w in branch_warnings(ws, severe_only=True)]
    missing = _missing_forge_cli(ws)
    if missing:
        print("리뷰 요청 CLI 없음: " + ", ".join(missing) + " — `ws forge --setup` (설치·로그인·저장소 설정 점검)")
    if notes:
        print("모듈 상태:")
        print("\n".join(notes))
    return 0


# ── 브랜치·MR 규칙 ────────────────────────────────────────────────────
DEFAULT_BRANCH_PATTERN = r"^(feat|fix|docs|refactor|chore|spike|hotfix)/[a-z0-9][a-z0-9._#-]*$"
GUARD_MARK = "# collab-guard"


def protected(ws: Workspace) -> set[str]:
    data = tomllib.loads((ws.root / MANIFEST).read_text(encoding="utf-8"))
    extra = data.get("workspace", {}).get("protected", [])
    return {"main", "master", *extra, *(m.branch for m in ws.modules)}


def branch_pattern(ws: Workspace) -> re.Pattern[str]:
    data = tomllib.loads((ws.root / MANIFEST).read_text(encoding="utf-8"))
    return re.compile(data.get("workspace", {}).get("branch_pattern", DEFAULT_BRANCH_PATTERN))


def repos(ws: Workspace) -> list[tuple[str, Path, str]]:
    """(이름, 경로, 기본 브랜치). 워크스페이스 저장소 자체도 포함한다."""
    out = [("(workspace)", ws.root, "main")] if is_repo(ws.root) else []
    return out + [(m.name, m.path, m.branch) for m in ws.modules if is_repo(m.path)]


def branch_warnings(ws: Workspace, severe_only: bool = False) -> list[str]:
    from .guard import staged_gitlinks, unignored_modules

    prot, pat = protected(ws), branch_pattern(ws)
    from . import layout

    out = layout.problems(ws.root, tomllib.loads((ws.root / MANIFEST).read_text(encoding="utf-8")))
    out += [f"(workspace): 모듈 폴더 /{m}/ 가 .gitignore 에 없음 → `ws sync` 가 넣는다 "
           "(모듈 코드가 워크스페이스에 올라가지 않게)" for m in unignored_modules(ws.root)]
    tracked = [ln.split("\t", 1)[1] for ln in git(ws.root, "ls-files", "-s", check=False).splitlines()
               if ln.startswith("160000 ")] if is_repo(ws.root) else []
    out += [f"(workspace): 워크스페이스 저장소가 {p} 를 하위 저장소 참조(gitlink)로 추적 중 → `git rm --cached -f {p}`"
            for p in tracked + [s for s in staged_gitlinks(ws.root) if s not in tracked]]
    for name, path, default in repos(ws):
        if not git(path, "rev-parse", "--verify", "-q", "HEAD", check=False):
            continue  # 커밋이 없는 새 저장소
        b = current_branch(path)
        n = dirty(path)
        if b in prot:
            ab = ahead_behind(path, b)
            if n:
                out.append(f"{name}: 보호 브랜치 {b} 에서 변경 {n}개 → `ws branch <type>/<이슈>-<요약> {name}`")
            if ab and ab[0]:
                out.append(f"{name}: {b} 에 push 안 된 직접 커밋 {ab[0]}개 → 브랜치로 옮기고 MR")
            continue
        if severe_only:
            continue
        if b == "HEAD":
            out.append(f"{name}: 브랜치 없음(detached) — lock 재현 중이면 정상")
            continue
        if not pat.match(b):
            out.append(f"{name}: 브랜치 이름 {b} 이 규칙({pat.pattern})과 다름")
        behind = git(path, "rev-list", "--count", f"HEAD..origin/{default}", check=False)
        if behind and int(behind) > 0:
            out.append(f"{name}: {b} 가 origin/{default} 보다 {behind} 커밋 뒤처짐 → `git rebase origin/{default}`")
        age = git(path, "log", "-1", "--format=%cr", f"origin/{default}..HEAD", check=False)
        first = git(path, "log", "--reverse", "--format=%ct", f"origin/{default}..HEAD", check=False).split("\n")[0]
        if first and first.isdigit():
            import time

            days = (time.time() - int(first)) / 86400
            if days > 3:
                out.append(f"{name}: {b} 의 첫 커밋이 {days:.0f}일 전 (마지막 {age}) → 작게 나눠 MR")
    return out


def cmd_check(ws: Workspace) -> int:
    rows = []
    prot = protected(ws)
    for name, path, _default in repos(ws):
        b = current_branch(path) if git(path, "rev-parse", "--verify", "-q", "HEAD", check=False) else "(빈 저장소)"
        rows.append(f"  {name:<14} {b}{'  [보호]' if b in prot else ''}  변경 {dirty(path)}")
    print("보호 브랜치: " + ", ".join(sorted(prot)))
    print("\n".join(rows))
    warns = branch_warnings(ws)
    if warns:
        print("확인할 것:")
        print("\n".join(f"  - {w}" for w in warns))
        return 1
    print("규칙 위반 없음")
    return 0


def cmd_branch(ws: Workspace, name: str, names: list[str], with_workspace: bool) -> int:
    if not branch_pattern(ws).match(name):
        print(f"ws: 브랜치 이름이 규칙과 다릅니다: {branch_pattern(ws).pattern}  (예: feat/12-hub-search)")
        return 1
    if not names and not with_workspace:
        print("ws: 작업할 모듈을 적으세요 (예: ws branch feat/12-x api web)."
              " 워크스페이스 저장소는 --workspace")
        return 1
    mods = [ws.module(n) for n in names]
    for m in mods:
        if m.kind == "link":
            # git 밖 결과물: 브랜치는 워크스페이스 저장소에 만들고, 리뷰 요청도 거기에 올린다
            print(f"· {m.name}: 링크 모듈 — 결과물은 원래 도구에서 작업하고, 리뷰 요청은 워크스페이스 저장소 브랜치로")
            with_workspace = True
    for m in mods:
        if m.status == "incoming":
            print(f"· {m.name}: 합류 중(incoming) — 합류 준비(지침·템플릿·CI)나 합류 결정에 적은 범위만 작업한다")
    targets = [(m.name, m.path, m.branch) for m in mods if m.kind == "repo"]
    if with_workspace:
        targets.insert(0, ("(workspace)", ws.root, "main"))
    rc = 0
    for label, path, default in targets:
        if not is_repo(path):
            print(f"! {label}: 받지 않음 (`ws sync`)")
            rc = 1
            continue
        if dirty(path):
            print(f"! {label}: 커밋 안 한 변경이 있어 건너뜀 (변경을 가지고 옮기려면 직접 `git switch -c {name}`)")
            rc = 1
            continue
        try:
            git(path, "fetch", "--prune", "origin", check=False)
            if git(path, "rev-parse", "--verify", "-q", f"refs/heads/{name}", check=False):
                git(path, "switch", "--quiet", name)
                print(f"✓ {label}: 기존 브랜치 {name} 로 전환")
                continue
            base = f"origin/{default}" if git(path, "rev-parse", "--verify", "-q", f"origin/{default}", check=False) \
                else default
            git(path, "switch", "--quiet", "-c", name, base)
            print(f"✓ {label}: {name} ← {base} {head(path)[:7]}")
        except RuntimeError as e:
            print(f"! {label}: {e}")
            rc = 1
    return rc


def cmd_guard(ws: Workspace) -> int:
    """모든 저장소에 로컬 git 훅(pre-commit, pre-push)을 깐다. Claude 밖에서 사람이 하는 실수도 막는다."""
    prot = " ".join(sorted(protected(ws)))
    pre_commit = f"""#!/bin/sh
{GUARD_MARK}: `ws guard` 가 깐 훅. 보호 브랜치에 직접 커밋하지 않는다. 급할 때만 --no-verify
git rev-parse -q --verify HEAD >/dev/null || exit 0
b=$(git rev-parse --abbrev-ref HEAD)
for p in {prot}; do
  if [ "$b" = "$p" ]; then
    echo "[collab] 보호 브랜치($b)에 직접 커밋하지 않습니다: git switch -c <type>/<이슈>-<요약>" >&2
    exit 1
  fi
done
"""
    pre_push = f"""#!/bin/sh
{GUARD_MARK}: `ws guard` 가 깐 훅. 보호 브랜치로 push 하지 않는다 (MR 로 합친다)
while read -r _lref _lsha rref _rsha; do
  for p in {prot}; do
    if [ "$rref" = "refs/heads/$p" ]; then
      echo "[collab] 보호 브랜치($p)로 push 하지 않습니다. 작업 브랜치를 push 하고 리뷰 요청(PR/MR)을 여세요" >&2
      exit 1
    fi
  done
done
"""
    # 워크스페이스 저장소에는 모듈 폴더(하위 git 저장소)를 커밋하지 않는다. 첫 커밋에도 적용
    ws_check = """if git diff --cached --raw --no-renames | awk '$2=="160000"{f=1} END{exit !f}'; then
  echo "[collab] 워크스페이스 저장소에 모듈 폴더(하위 저장소)를 커밋하지 않습니다:" \
       "git rm --cached -f <폴더> 로 빼고 .gitignore 에 넣는다" >&2
  exit 1
fi
"""
    rc = 0
    for name, path, _ in repos(ws):
        if git(path, "config", "core.hooksPath", check=False):
            print(f"! {name}: core.hooksPath 를 쓰는 저장소라 건너뜀 (그 훅 도구에 같은 검사를 넣으세요)")
            rc = 1
            continue
        hooks = (path / git(path, "rev-parse", "--git-path", "hooks")).resolve()
        hooks.mkdir(parents=True, exist_ok=True)
        done = []
        first = "git rev-parse -q --verify HEAD"
        commit_body = pre_commit.replace(first, ws_check + first, 1) if name == "(workspace)" else pre_commit
        for fname, body in (("pre-commit", commit_body), ("pre-push", pre_push)):
            f = hooks / fname
            if f.exists() and GUARD_MARK not in f.read_text(encoding="utf-8", errors="ignore"):
                print(f"! {name}: 기존 {fname} 훅이 있어 건너뜀")
                rc = 1
                continue
            f.write_text(body, encoding="utf-8")
            f.chmod(0o755)
            done.append(fname)
        if done:
            print(f"✓ {name}: {', '.join(done)}")
    return rc


# ── 보조 ─────────────────────────────────────────────────────────────
def _ensure_ignored(ws: Workspace, m: Module) -> None:
    """워크스페이스 저장소의 .gitignore 에 모듈 폴더를 넣는다 (모듈 코드가 워크스페이스에 커밋되지 않게)."""
    if not is_repo(ws.root):
        return
    try:
        rel = m.path.resolve().relative_to(ws.root.resolve()).as_posix()
    except ValueError:
        return  # 루트 밖에 받는 모듈
    if rel == ".":
        return
    r = subprocess.run(["git", "-C", str(ws.root), "check-ignore", "-q", "--no-index", rel + "/"], capture_output=True)
    if r.returncode == 0:
        return
    gi = ws.root / ".gitignore"
    have = gi.read_text(encoding="utf-8").splitlines() if gi.exists() else []
    header = "# collab: 모듈 폴더 (각자의 저장소, ws sync 가 넣는다)"
    add = ([] if header in have else ["", header]) + [f"/{rel}/"]
    gi.write_text("\n".join(have + add).lstrip("\n") + "\n", encoding="utf-8")
    print(f"· .gitignore 에 /{rel}/ 추가 — 워크스페이스 저장소에 올리지 않는다 (이 변경은 워크스페이스 MR 로)")


def _guide(root: Path) -> str:
    """원본 지침 파일 이름: AGENTS.md 가 한 줄 @import 가 아니면 그것, 아니면 CLAUDE.md."""
    for name in ("AGENTS.md", "CLAUDE.md"):
        f = root / name
        if f.is_file() and not re.fullmatch(r"\s*@\S+\s*", f.read_text(encoding="utf-8")):
            return name
    return "AGENTS.md"


def _section(path: Path, title: str, limit: int = 2500) -> str:
    """마크다운 파일에서 `## <title>` 절의 본문을 꺼낸다."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return ""
    m = re.search(rf"^## {re.escape(title)}\s*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m.group(1).strip()[:limit] if m else ""


def _select(ws: Workspace, names: list[str]) -> list[Module]:
    return [ws.module(n) for n in names] if names else ws.modules


def _w(s: str) -> int:
    # 한글은 터미널에서 두 칸
    return sum(2 if ord(c) > 0x1100 else 1 for c in s)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="ws", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sync")
    s.add_argument("--locked", action="store_true")
    s.add_argument("modules", nargs="*")
    st = sub.add_parser("status")
    st.add_argument("--fetch", action="store_true")
    sub.add_parser("lock")
    sub.add_parser("link")
    sub.add_parser("brief")
    d = sub.add_parser("decisions")
    d.add_argument("--open", action="store_true")
    sub.add_parser("check")
    sub.add_parser("guard")
    fg = sub.add_parser("forge")
    fg.add_argument("modules", nargs="*", help="생략하면 전부. 워크스페이스 저장소는 workspace")
    fg.add_argument("--json", action="store_true")
    fg.add_argument("--links", action="store_true", help="바뀐 파일의 커밋 고정 링크 (개요용 마크다운)")
    fg.add_argument("--base", default="", help="비교 기준 (기본: origin/<기본 브랜치>)")
    fg.add_argument("--setup", action="store_true", help="호스트에 맞는 CLI·로그인·템플릿·저장소 설정 점검")
    fg.add_argument("--install", action="store_true", help="--setup 과 함께: 없는 CLI 를 ~/.local/bin 에 설치")
    dr = sub.add_parser("drift")
    dr.add_argument("modules", nargs="*", help="생략하면 전부. 워크스페이스 저장소는 workspace")
    dr.add_argument("--merged", action="store_true", help="workspace.lock 이후 기본 브랜치에 합쳐진 변경")
    dr.add_argument("--json", action="store_true")
    br = sub.add_parser("branch")
    br.add_argument("name")
    br.add_argument("modules", nargs="*")
    br.add_argument("--workspace", action="store_true", help="워크스페이스 저장소에도 같은 브랜치")
    sc = sub.add_parser("scan")
    sc.add_argument("dir", nargs="?", default=".")
    sc.add_argument("--json", action="store_true")
    sc.add_argument("--depth", type=int, default=2)
    it = sub.add_parser("init")
    it.add_argument("dir", nargs="?", default=".")
    it.add_argument("--name")
    it.add_argument("--marketplace", help="팀원에게 collab 플러그인을 권할 마켓플레이스 (git URL 은 .git 으로 끝나게)")
    it.add_argument("--kit", help="./ws 가 키트를 받아 올 위치 (uv/pip 설치 지정자). "
                    "workspace.toml [workspace] kit 에 적힌다")
    it.add_argument("--vendor", action="store_true", help="키트 코드를 tools/collab_ws 에 복사 (오프라인·uv 없는 환경)")
    ad = sub.add_parser("add", help="진행 중에 모듈 합류: incoming 으로 추가, 받기, 분석")
    ad.add_argument("name")
    ad.add_argument("--url", help="git 저장소 주소")
    ad.add_argument("--link", action="append", help="git 밖 주소 (Figma, Notion …). 여러 번 가능")
    ad.add_argument("--branch", default="main")
    ad.add_argument("--path")
    ad.add_argument("--role")
    ad.add_argument("--uses", help="쉼표로: a,b")
    ad.add_argument("--work", choices=["code", "design", "doc"])
    ad.add_argument("--mcp")
    ad.add_argument("--owner", action="append")
    ad.add_argument("--no-sync", action="store_true", help="받지 않고 매니페스트만")
    ig = sub.add_parser("ignore", help="워크스페이스 .gitignore 를 허용 목록으로 (워크스페이스 경로 밖은 모두 제외)")
    ig.add_argument("--check", action="store_true", help="바꾸지 않고 배치 문제만 보여 준다")
    rd = sub.add_parser("ready", help="합류 준비 점검, --promote 로 active")
    rd.add_argument("name")
    rd.add_argument("--promote", action="store_true")
    rd.add_argument("--json", action="store_true")
    lk = sub.add_parser("links", help="링크 모듈(git 밖: Figma, Notion …)과 이슈 관리 위치, 읽을 MCP")
    lk.add_argument("modules", nargs="*")
    lk.add_argument("--json", action="store_true")
    rv = sub.add_parser("review", help="모듈의 업무 종류에 맞는 검증 단계·리뷰 템플릿·승인 후보")
    rv.add_argument("module")
    rv.add_argument("--json", action="store_true")
    mc = sub.add_parser("mcp", help="워크스페이스 도구를 MCP 서버(stdio)로 연다")
    mc.add_argument("--root", help="워크스페이스 루트 (기본: COLLAB_WORKSPACE 또는 현재 폴더에서 위로)")
    mc.add_argument("--print-config", action="store_true", help="MCP 클라이언트 설정 JSON 을 출력")
    sub.add_parser("version")
    sub.add_parser("templates", help="템플릿 폴더 경로를 출력")
    cx = sub.add_parser("codex", help="OpenAI Codex 에 스킬·훅·규칙을 사용자 범위로 설치")
    cx.add_argument("action", choices=["install", "uninstall", "status"])
    cx.add_argument("--home", help="홈 폴더 대신 쓸 경로 (시험용)")
    hk = sub.add_parser("hook", help="Claude Code·Codex 훅에서 부른다")
    hk.add_argument("event", choices=["session-start", "pre-tool-use"])
    a = p.parse_args(argv)

    if a.cmd == "version":
        print(f"collab-ws {__version__}")
        return 0
    if a.cmd == "templates":
        print(Path(__file__).resolve().parent / "templates")
        return 0
    if a.cmd == "mcp":
        from . import mcp_server

        return mcp_server.print_config(a.root) if a.print_config else mcp_server.serve(a.root)
    if a.cmd == "codex":
        from . import codex

        return codex.run(a.action, a.home)
    if a.cmd == "hook":
        if a.event == "pre-tool-use":
            from . import guard

            return guard.main()
        a.cmd = "brief"  # session-start
    if a.cmd in ("scan", "init"):
        from . import bootstrap

        if a.cmd == "scan":
            result = bootstrap.scan(Path(a.dir), a.depth)
            print(json.dumps(result, ensure_ascii=False, indent=2) if a.json else bootstrap.to_markdown(result))
            return 0
        templates = Path(__file__).resolve().parent / "templates"
        for line in bootstrap.init(Path(a.dir), templates, a.name, a.marketplace, a.kit, a.vendor):
            print(line)
        return 0

    if a.cmd == "brief":
        # 훅에서 부르므로 워크스페이스 밖이면 조용히 끝낸다
        if find_root(Path.cwd().resolve()) is None:
            return 0
        try:
            return cmd_brief(load())
        except Exception as e:  # 훅이 세션 시작을 막지 않게
            print(f"[workspace] 요약 실패: {e}")
            return 0
    ws = load()
    match a.cmd:
        case "sync":
            return cmd_sync(ws, a.modules, a.locked)
        case "status":
            return cmd_status(ws, a.fetch)
        case "lock":
            return cmd_lock(ws)
        case "link":
            return cmd_link(ws)
        case "decisions":
            return cmd_decisions(ws, a.open)
        case "check":
            return cmd_check(ws)
        case "guard":
            return cmd_guard(ws)
        case "forge":
            from . import forge

            data = tomllib.loads((ws.root / MANIFEST).read_text(encoding="utf-8"))
            if a.setup or a.install:
                from . import forge_setup

                return forge_setup.run(ws, a.modules, a.json, data, a.install)
            return forge.run(ws, a.modules, a.json, data, a.links, a.base)
        case "drift":
            from . import drift

            return drift.run(ws, a.modules, a.merged, a.json, protected(ws))
        case "branch":
            return cmd_branch(ws, a.name, a.modules, a.workspace)
        case "add":
            from . import join

            for line in join.add(ws, a):
                print(line)
            ws = load()
            m = ws.module(a.name)
            rc = 0 if (a.no_sync or m.kind == "link") else cmd_sync(ws, [a.name], False)
            _, dst = join.analyze(ws, a.name)
            print(f"✓ 분석: {dst.relative_to(ws.root)}  (다음: `ws ready {a.name}`, 합류 결정은 /collab:add)")
            return rc
        case "ignore":
            from . import layout

            data = tomllib.loads((ws.root / MANIFEST).read_text(encoding="utf-8"))
            if not a.check:
                print(layout.apply(ws.root, data))
            probs = layout.problems(ws.root, data)
            print("\n".join(f"  - {p}" for p in probs) if probs else "배치 문제 없음")
            return 1 if probs else 0
        case "ready":
            from . import join

            r = join.readiness(ws, a.name)
            if a.promote:
                if not r["ready"]:
                    join.print_ready(r, False)
                    print("ws: 필수 항목이 남아 있어 active 로 올리지 않습니다")
                    return 1
                print(join.promote(ws, a.name))
                return 0
            return join.print_ready(r, a.json)
        case "links":
            return work.print_links(work.links(ws, a.modules), a.json)
        case "review":
            return work.print_review(work.review_plan(ws, a.module), a.json)
    return 2


if __name__ == "__main__":
    sys.exit(main())
