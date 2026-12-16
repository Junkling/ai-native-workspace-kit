"""ws drift — 이번 변경이 기획·결정·계약과 어긋날 수 있는 곳과, 승인받을 사람 후보를 기계적으로 찾는다.

판단은 하지 않는다. "이 파일이 바뀌었다 / 이 결정이 이 파일을 가리킨다 / 다른 브랜치도 이 파일을 고친다" 같은
신호만 모으고, 실제로 기획과 달라졌는지는 Claude(`/collab:mr`, `/collab:sync`)가 diff 와 문서를 읽고 판단한다.

두 가지 모드:
  브랜치 모드(기본): 작업 브랜치의 origin/<기본 브랜치>...HEAD + 커밋 안 한 변경. push·MR 전에.
  --merged        : workspace.lock 의 커밋..origin/<기본 브랜치>. 합쳐진 뒤 워크스페이스가 따라왔는지 볼 때.

신호 종류(kind):
  contract   모듈 사이 계약 문서(workspace.toml 의 contract), openapi·proto·graphql 스키마
  decision   결정 기록이 가리키는 파일, 또는 decisions/ 자체
  planning   status.md (이터레이션 목표·할 일)
  migration  DB 마이그레이션
  deploy     deploy/, Dockerfile, compose, CI 설정
  env        환경 변수 예시 파일
  guide      CLAUDE.md, AGENTS.md, CONVENTIONS.md
  docs       그 밖의 문서
  incoming   합류 중(status = incoming) 모듈 이름을 새로 언급하는 추가 줄 (값은 모듈 이름)
  (사용자 정의) workspace.toml 의 [[drift.signals]] kind/paths.
승인 규칙 when 에는 work:<code|design|doc> 도 쓸 수 있다.
링크 모듈(git 밖)은 파일 diff 가 없어 목록만 내고, 에이전트가 그 모듈의 MCP 로 읽어 비교한다.
"""

from __future__ import annotations

import fnmatch
import json
import re
import time
import tomllib
from pathlib import Path

KIND_PATTERNS: dict[str, list[str]] = {
    "contract": [r"(^|/)openapi[^/]*\.(json|ya?ml)$", r"\.proto$", r"(^|/)schema\.graphql$"],
    "migration": [r"(^|/)migrations?/", r"(^|/)alembic/versions/", r"(^|/)db/migrate/"],
    "deploy": [r"(^|/)deploy/", r"(^|/)Dockerfile[^/]*$", r"(^|/)(docker-)?compose[^/]*\.ya?ml$",
               r"(^|/)\.gitlab-ci\.yml$", r"(^|/)\.github/workflows/", r"(^|/)(k8s|helm)/"],
    "env": [r"(^|/)[^/]*\.env\.(example|sample|template)$", r"(^|/)\.env\.(example|sample|template)$"],
    "guide": [r"(^|/)(CLAUDE|AGENTS|CONVENTIONS)\.md$"],
    "planning": [r"^status\.md$"],
    "decision": [r"^decisions/\d{4}-.*\.md$"],
    "docs": [r"\.(md|mdx|rst|adoc)$"],
}
PATH_TOKEN = re.compile(r"`([A-Za-z0-9_./-]+\.[A-Za-z0-9]+)`")


def _git(repo: Path, *args: str) -> str:
    import subprocess

    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return r.stdout.rstrip() if r.returncode == 0 else ""  # 앞 공백은 porcelain 형식의 일부라 남긴다


def _lines(s: str) -> list[str]:
    return [x for x in s.splitlines() if x]


def decision_refs(ws) -> dict[str, list[str]]:
    """결정 기록 → 그 안에 백틱으로 적힌 파일 경로들."""
    out: dict[str, list[str]] = {}
    if ws.decisions_dir.is_dir():
        for f in sorted(ws.decisions_dir.glob("[0-9][0-9][0-9][0-9]-*.md")):
            tokens = {t for t in PATH_TOKEN.findall(f.read_text(encoding="utf-8")) if "/" in t}
            if tokens:
                out[f.name[:4]] = sorted(tokens)
    return out


def classify(path: str, contracts: set[str]) -> list[str]:
    kinds = []
    if path in contracts:
        kinds.append("contract")
    for kind, pats in KIND_PATTERNS.items():
        if kind == "docs" and kinds:
            continue
        if any(re.search(p, path) for p in pats) and kind not in kinds:
            kinds.append(kind)
    return kinds


def overlaps(repo: Path, base: str, mine: set[str], exclude: set[str]) -> list[dict]:
    """origin 의 다른 브랜치 중 같은 파일을 고치는 것 (최근 30일)."""
    out = []
    refs = _lines(_git(repo, "for-each-ref", "--sort=-committerdate", "--format=%(refname:short) %(committerdate:unix)",
                       "refs/remotes/origin"))
    now = time.time()
    for line in refs[:40]:
        ref, _, ts = line.partition(" ")
        if ref in exclude or ref.endswith("/HEAD") or ref == "origin" or not ts.isdigit():
            continue
        if now - int(ts) > 30 * 86400:
            continue
        theirs = set(_lines(_git(repo, "diff", "--name-only", f"{base}...{ref}")))
        common = sorted(mine & theirs)
        if common:
            out.append({"branch": ref.removeprefix("origin/"), "files": common[:10]})
    return out


def collect(ws, names: list[str], merged: bool, protected: set[str]) -> dict:
    lock = {}
    lf = ws.root / "workspace.lock"
    if lf.is_file():
        locked = tomllib.loads(lf.read_text(encoding="utf-8")).get("modules", {})
        lock = {k: v.get("commit", "") for k, v in locked.items()}
    contracts_ws = {}  # 모듈 이름 → 그 모듈 안의 계약 파일 경로
    data = tomllib.loads((ws.root / "workspace.toml").read_text(encoding="utf-8"))
    for spec in data.get("modules", {}).values():
        for c in ([spec["contract"]] if isinstance(spec.get("contract"), str) else spec.get("contract", [])):
            mod, _, rel = c.partition("/")
            contracts_ws.setdefault(mod, set()).add(rel)
    refs = decision_refs(ws)
    from . import work

    custom = work.custom_signals(data)
    works = {n: work.work_of(s) for n, s in data.get("modules", {}).items()}
    incoming = [n for n, s in data.get("modules", {}).items() if s.get("status") == "incoming"]

    targets = [("(workspace)", ws.root, "main")] if (ws.root / ".git").exists() else []
    targets += [(m.name, m.path, m.branch) for m in ws.modules if (m.path / ".git").exists()]
    if names:
        targets = [t for t in targets if t[0] in names or (t[0] == "(workspace)" and "workspace" in names)]

    repos = []
    for name, path, default in targets:
        branch = _git(path, "rev-parse", "--abbrev-ref", "HEAD")
        base = f"origin/{default}" if _git(path, "rev-parse", "--verify", "-q", f"origin/{default}") else default
        if merged:
            since = lock.get(name, "")
            if not since:
                continue
            rng = f"{since}..{base}"
            files = set(_lines(_git(path, "diff", "--name-only", rng)))
            commits = _lines(_git(path, "log", "--format=%h %s", rng))
        else:
            if branch in protected and not _git(path, "status", "--porcelain"):
                continue
            files = set(_lines(_git(path, "diff", "--name-only", f"{base}...HEAD")))
            files |= {ln[3:].split(" -> ")[-1] for ln in _lines(_git(path, "status", "--porcelain"))}
            commits = _lines(_git(path, "log", "--format=%h %s", f"{base}..HEAD"))
        if not files and not commits:
            continue
        contracts = contracts_ws.get(name, set())
        signals: dict[str, list[str]] = {}
        for f in sorted(files):
            for k in classify(f, contracts) + work.match_custom(name, f, custom):
                signals.setdefault(k, []).append(f)
        linked = {}
        for did, tokens in refs.items():
            hit = [f for f in files if any(f == t or f.endswith("/" + t) or t.endswith("/" + f) for t in tokens)]
            if hit:
                linked[did] = sorted(hit)
        if linked:
            signals.setdefault("decision", []).extend(sorted({f for v in linked.values() for f in v}))
        # 합류 중(incoming) 모듈을 다른 모듈이 새로 언급하는 변경: 합류 결정의 범위인지 사람이 본다
        added = _git(path, "diff", "-U0", rng if merged else f"{base}...HEAD")
        if not merged:
            added += "\n" + _git(path, "diff", "-U0")
            for f in _lines(_git(path, "ls-files", "--others", "--exclude-standard"))[:200]:  # 새 파일
                try:
                    added += "\n" + "\n".join("+" + ln for ln in (path / f).read_text(encoding="utf-8")[:200_000]
                                               .splitlines())
                except (OSError, UnicodeDecodeError):
                    continue
        for inc in incoming:
            if inc != name and re.search(rf"^\+.*(?<![\w-]){re.escape(inc)}(?![\w-])", added, flags=re.M):
                signals.setdefault("incoming", []).append(inc)
        unref = [c for c in commits if not re.search(r"WS-\d{4}|#\d+|!\d+", c)]
        repos.append({
            "repo": name,
            "work": works.get(name, "code"),
            "branch": branch,
            "base": base,
            "files": sorted(files),
            "commits": commits[:30],
            "commits_without_ref": unref[:30] if merged else [],
            "signals": {k: sorted(set(v)) for k, v in signals.items()},
            "decisions_linked": linked,
            "overlaps": [] if merged else overlaps(path, base, files, {base, f"origin/{branch}"}),
        })
    # 링크 모듈은 diff 가 없다: 에이전트가 MCP 로 최신 상태를 읽어 결정·현황과 비교한다
    link_mods = [work.link_entry(n, s) for n, s in data.get("modules", {}).items()
                 if work.kind_of(s) == "link" and (not names or n in names)]
    return {"mode": "merged" if merged else "branch", "repos": repos, "links": link_mods,
            "approvers": suggest_approvers(data, repos)}


def suggest_approvers(data: dict, repos: list[dict]) -> dict:
    team = data.get("team", {})
    members = team.get("members", {})
    rules = data.get("approvals", {}).get("rules", [])
    hits: dict[str, set[str]] = {}

    def add(who: str, why: str) -> None:
        hits.setdefault(who, set()).add(why)

    for rule in rules:
        whens = rule.get("when", [])
        whens = [whens] if isinstance(whens, str) else whens
        reasons = []
        for w in whens:
            for r in repos:
                in_module = w.startswith("module:") and w.split(":", 1)[1] == r["repo"]
                in_work = w.startswith("work:") and w[5:] == r.get("work")
                in_path = w.startswith("path:") and any(fnmatch.fnmatch(f"{r['repo']}/{f}", w[5:]) for f in r["files"])
                if w in r["signals"]:
                    reasons.append(f"{r['repo']}:{w}")
                elif in_module or in_path or in_work:
                    reasons.append(w)
        if not reasons:
            continue
        why = ", ".join(sorted(set(reasons)))
        for user in rule.get("members", []):
            add(user, why)
        for role in rule.get("roles", []):
            for user, spec in members.items():
                if role in spec.get("roles", []):
                    add(user, f"{role} ← {why}")
    return {
        "minimum": data.get("approvals", {}).get("minimum", 1),
        "members": {u: {"name": s.get("name", u), "roles": s.get("roles", [])} for u, s in members.items()},
        "suggested": {u: sorted(w) for u, w in hits.items()},
    }


def to_markdown(result: dict) -> str:
    out = [f"# drift ({'합쳐진 변경' if result['mode'] == 'merged' else '작업 브랜치'})", ""]
    if not result["repos"]:
        out.append("비교할 변경이 없습니다.")
    for r in result["repos"]:
        out.append(f"## {r['repo']}  {r['branch']} vs {r['base']}  (파일 {len(r['files'])}, 커밋 {len(r['commits'])})")
        for k, files in r["signals"].items():
            out.append(f"- {k}: " + ", ".join(f"`{f}`" for f in files[:8]) + (" …" if len(files) > 8 else ""))
        for did, files in r["decisions_linked"].items():
            out.append(f"- 결정 {did} 이 가리키는 파일 변경: " + ", ".join(f"`{f}`" for f in files[:6]))
        for o in r["overlaps"]:
            out.append(f"- 겹침: origin/{o['branch']} 도 " + ", ".join(f"`{f}`" for f in o["files"][:6]) + " 를 고침")
        if r["commits_without_ref"]:
            out.append("- 이슈·결정 번호 없는 커밋: " + "; ".join(r["commits_without_ref"][:8]))
        out.append("")
    for lk in result.get("links", []):
        how = f"MCP {lk['mcp']} 로 최신 상태를 읽어" if lk["mcp"] else "사람이 열어 보고"
        out.append(f"## 링크 {lk['module']} ({lk['work']}) — {how} 결정·현황과 비교: " + ", ".join(lk["links"]))
    if result.get("links"):
        out.append("")
    ap = result["approvers"]
    out.append(f"## 승인 후보 (최소 {ap['minimum']}명)")
    if not ap["members"]:
        out.append("- workspace.toml 에 [team.members] 가 없습니다. 승인자를 직접 고르세요.")
    for user, spec in ap["members"].items():
        why = ap["suggested"].get(user)
        mark = f"추천: {'; '.join(why)}" if why else ""
        out.append(f"- @{user} {spec['name']} ({', '.join(spec['roles'])}) {mark}".rstrip())
    return "\n".join(out) + "\n"


def run(ws, names: list[str], merged: bool, as_json: bool, protected: set[str]) -> int:
    result = collect(ws, names, merged, protected)
    print(json.dumps(result, ensure_ascii=False, indent=2) if as_json else to_markdown(result))
    return 0
