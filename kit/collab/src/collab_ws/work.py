"""업무 종류(코드·디자인·문서)와 링크 모듈, 검증 단계, 리뷰 템플릿, 사용자 정의 변경 신호.

코드만이 아니라 디자인·기획 문서도 같은 흐름(결정 → 작업 → 검증 → 리뷰 요청 → 사람 승인)으로 돌리기 위한 것.

workspace.toml 에서 쓰는 키:

  [modules.<이름>]
  kind   = "repo" | "link"          repo(기본): git 저장소를 받는다.
                                    link: 받지 않고 주소만 둔다 (Figma, Notion, 드라이브 …)
  work   = "code" | "design" | "doc"  업무 종류. 기본은 repo → code, link → doc
  links  = ["https://…"]            link 모듈의 주소 (여러 개 가능)
  mcp    = "figma"                  에이전트가 이 모듈을 읽을 MCP 서버 이름 (클라이언트에 연결된 이름)
  mcp_hint = "…"                    그 MCP 로 무엇을 어떻게 읽을지 한 줄 (선택)
  owners = ["host-username"]        담당자 (승인 추천에 들어간다)
  review = ["lint", "test"]         검증 단계 이름. 없으면 work 의 기본값

  [checks.<이름>]                    검증 단계 정의 (키트 기본값을 덮어쓰거나 새로 만든다)
  title = "…"   run = "명령"   how = "어떻게"   items = ["체크 항목", …]   mcp_hint = "…"

  [[drift.signals]]                  ws drift 의 신호를 추가한다 (승인 규칙 when 에 kind 를 그대로 쓸 수 있다)
  kind = "design-token"   paths = ["design-system/tokens/**", "*/tokens/*.json"]
  (글롭은 "<저장소>/<경로>" 또는 "<경로>" 에 맞춘다)

  [workspace.issues]                 이슈를 어디서 관리하나 (선택)
  tracker = "gitlab" | "github" | "linear" | "jira" | …   mcp = "linear"   url = "https://…"
"""

from __future__ import annotations

import fnmatch
import json
import tomllib
from pathlib import Path

WORKS = ("code", "design", "doc")

CHECKS: dict[str, dict] = {
    "lint": {"title": "린트", "how": "모듈 지침(AGENTS.md / CLAUDE.md) Commands 의 lint 명령을 CI 와 같게 실행한다"},
    "test": {"title": "테스트", "how": "모듈 지침의 단위 테스트 명령을 실행한다. "
                                        "못 돌린 테스트(서비스·실데이터 필요)는 적는다"},
    "design-checklist": {
        "title": "디자인 검토",
        "how": "바뀐 화면·컴포넌트를 하나씩 보고 항목마다 근거(프레임 이름·스크린샷)를 남긴다",
        "items": [
            "관련 결정과 이터레이션 목표(status.md)에 맞는다",
            "디자인 시스템의 컴포넌트·변수(색, 글꼴, 간격)를 쓰고 임의 값이 없다",
            "상태별 화면이 있다: 빈 상태, 로딩, 오류, 긴 텍스트, 권한 없음",
            "화면 크기별 배치(모바일·데스크톱)가 정해져 있다",
            "개발 전달 준비: 레이어·컴포넌트 이름, 상호작용 설명, 내보낼 에셋",
        ],
        "mcp_hint": "Figma MCP: get_metadata 로 바뀐 페이지·프레임, get_variable_defs 로 변수 사용, "
                    "get_design_context 로 구조, get_screenshot 으로 근거 이미지",
    },
    "a11y": {
        "title": "접근성",
        "items": [
            "글자 명도 대비 4.5:1 이상 (큰 글자 3:1)",
            "누르는 대상 44×44pt 이상",
            "색만으로 정보를 구분하지 않는다",
            "포커스 순서와 키보드 동작이 정해져 있다",
            "아이콘·이미지에 레이블 또는 대체 텍스트가 있다",
        ],
    },
    "doc-review": {
        "title": "문서 검토",
        "how": "최신 본문을 읽고 항목마다 해당 문단을 인용해 판단한다",
        "items": [
            "읽는 사람과 목적이 첫 부분에 있다",
            "결정·현황과 어긋나지 않는다 (어긋나면 결정 기록이나 status.md 를 같이 고친다)",
            "주장마다 근거·출처가 있다",
            "열린 질문은 status.md 로 옮겼다",
            "용어가 워크스페이스 문서와 같다",
        ],
        "mcp_hint": "Notion·Google Docs 등 MCP 가 있으면 최신 본문과 수정 이력을 읽는다",
    },
}

WORK_CHECKS = {"code": ["lint", "test"], "design": ["design-checklist", "a11y"], "doc": ["doc-review"]}
WORK_TEMPLATE = {"code": "review_request.md", "design": "review_design.md", "doc": "review_doc.md"}
TEMPLATE_PATHS = {
    "gitlab": {"code": ".gitlab/merge_request_templates/Default.md",
               "design": ".gitlab/merge_request_templates/Design.md",
               "doc": ".gitlab/merge_request_templates/Doc.md"},
    "github": {"code": ".github/pull_request_template.md",
               "design": ".github/PULL_REQUEST_TEMPLATE/design.md",
               "doc": ".github/PULL_REQUEST_TEMPLATE/doc.md"},
}
WORK_ROLES = {"design": ["design"], "doc": ["planning"]}


def manifest(ws) -> dict:
    return tomllib.loads((ws.root / "workspace.toml").read_text(encoding="utf-8"))


def spec_of(data: dict, name: str) -> dict:
    return data.get("modules", {}).get(name, {})


def kind_of(spec: dict) -> str:
    return "link" if spec.get("kind") == "link" else "repo"


def work_of(spec: dict) -> str:
    w = spec.get("work") or ("doc" if kind_of(spec) == "link" else "code")
    return w if w in WORKS else "code"


def checks_for(data: dict, spec: dict) -> list[dict]:
    names = spec.get("review") or WORK_CHECKS[work_of(spec)]
    custom = data.get("checks", {})
    out = []
    for n in names:
        c = {**CHECKS.get(n, {}), **custom.get(n, {})}
        if not c:
            c = {"how": "정의되지 않은 검증 단계입니다. workspace.toml 에 [checks." + n + "] 를 적으세요"}
        out.append({"name": n, "title": c.get("title", n), "run": c.get("run", ""), "how": c.get("how", ""),
                    "items": list(c.get("items", [])), "mcp_hint": c.get("mcp_hint", "")})
    return out


def template_for(ws, data: dict, work: str, host: str, review_repo: Path) -> dict:
    kit = Path(__file__).resolve().parent / "templates" / WORK_TEMPLATE[work]
    paths = TEMPLATE_PATHS.get(host, {})
    rel = paths.get(work, "")
    if rel and (review_repo / rel).is_file():
        return {"path": rel, "exists": True, "kit_fallback": str(kit)}
    return {"path": rel, "exists": False, "kit_fallback": str(kit)}


def link_entry(name: str, spec: dict) -> dict:
    return {"module": name, "work": work_of(spec), "status": spec.get("status", "active"),
            "role": spec.get("role", ""), "links": list(spec.get("links", [])), "mcp": spec.get("mcp", ""),
            "mcp_hint": spec.get("mcp_hint", ""), "owners": list(spec.get("owners", []))}


def links(ws, names: list[str]) -> dict:
    data = manifest(ws)
    mods = [link_entry(n, s) for n, s in data.get("modules", {}).items()
            if kind_of(s) == "link" and (not names or n in names)]
    return {"issues": data.get("workspace", {}).get("issues", {}), "modules": mods}


def approvers_for_module(data: dict, name: str, spec: dict) -> dict:
    """링크 모듈처럼 파일 diff 가 없는 작업의 승인 후보: 담당자, work 기본 역할, module:/work: 규칙."""
    members = data.get("team", {}).get("members", {})
    hits: dict[str, set[str]] = {}
    for o in spec.get("owners", []):
        hits.setdefault(o, set()).add("담당자")
    roles = set(WORK_ROLES.get(work_of(spec), []))
    for rule in data.get("approvals", {}).get("rules", []):
        whens = rule.get("when", [])
        whens = [whens] if isinstance(whens, str) else whens
        if f"module:{name}" in whens or f"work:{work_of(spec)}" in whens:
            roles |= set(rule.get("roles", []))
            for u in rule.get("members", []):
                hits.setdefault(u, set()).add("규칙")
    for user, s in members.items():
        for r in roles & set(s.get("roles", [])):
            hits.setdefault(user, set()).add(r)
    return {"minimum": data.get("approvals", {}).get("minimum", 1),
            "members": {u: {"name": s.get("name", u), "roles": s.get("roles", [])} for u, s in members.items()},
            "suggested": {u: sorted(w) for u, w in hits.items()}}


def review_plan(ws, name: str) -> dict:
    from . import forge

    data = manifest(ws)
    spec = spec_of(data, name)
    if not spec:
        raise SystemExit(f"ws: 매니페스트에 없는 모듈: {name}")
    kind, work = kind_of(spec), work_of(spec)
    ws_host = data.get("workspace", {}).get("host", "")
    if kind == "repo":
        repo_name, repo = name, ws.root / spec.get("path", name)
        override = spec.get("host", ws_host)
    else:
        # 링크 모듈의 결과물은 git 밖에 있으므로 리뷰 요청은 워크스페이스 저장소에 올린다(링크·근거·결정 변경)
        repo_name, repo, override = "(workspace)", ws.root, ws_host
    host = forge.describe(repo, "main", override, check_cli=False)["kind"] if (repo / ".git").exists() else \
        (override or "unknown")
    plan = {
        "module": name, "kind": kind, "work": work, "role": spec.get("role", ""),
        "review_repo": repo_name, "host": host,
        "checks": checks_for(data, spec),
        "template": template_for(ws, data, work, host, repo),
        "approvers": approvers_for_module(data, name, spec),
    }
    if kind == "link":
        plan["link"] = link_entry(name, spec)
    return plan


def custom_signals(data: dict) -> list[tuple[str, list[str]]]:
    out = []
    for s in data.get("drift", {}).get("signals", []):
        paths = s.get("paths", [])
        if s.get("kind") and paths:
            out.append((s["kind"], [paths] if isinstance(paths, str) else list(paths)))
    return out


def match_custom(repo: str, path: str, signals: list[tuple[str, list[str]]]) -> list[str]:
    full = f"{repo}/{path}"
    return [k for k, pats in signals if any(fnmatch.fnmatch(full, p) or fnmatch.fnmatch(path, p) for p in pats)]


# ── 출력 ─────────────────────────────────────────────────────────────
def print_links(result: dict, as_json: bool) -> int:
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    iss = result["issues"]
    if iss:
        print(f"이슈: {iss.get('tracker', '?')}" + (f" · MCP {iss['mcp']}" if iss.get("mcp") else "")
              + (f" · {iss['url']}" if iss.get("url") else ""))
    if not result["modules"]:
        print("링크 모듈이 없습니다 (workspace.toml 의 kind = \"link\").")
    for m in result["modules"]:
        print(f"{m['module']:<16} {m['work']:<6} MCP {m['mcp'] or '-':<10} 담당 {', '.join(m['owners']) or '-'}")
        for u in m["links"]:
            print(f"    {u}")
    return 0


def print_review(plan: dict, as_json: bool) -> int:
    if as_json:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return 0
    print(f"# {plan['module']} ({plan['kind']}, {plan['work']}) — 리뷰 요청은 {plan['review_repo']} ({plan['host']})")
    if plan.get("link"):
        lk = plan["link"]
        print(f"링크: {', '.join(lk['links']) or '-'} · MCP {lk['mcp'] or '없음 (사람이 열어 본다)'}")
    for c in plan["checks"]:
        print(f"\n## {c['title']} [{c['name']}]")
        if c["run"]:
            print(f"실행: {c['run']}")
        if c["how"]:
            print(c["how"])
        for it in c["items"]:
            print(f"- [ ] {it}")
        if c["mcp_hint"]:
            print(f"MCP: {c['mcp_hint']}")
    t = plan["template"]
    print(f"\n템플릿: {t['path'] or '-'}" + ("" if t["exists"] else f" (없음 → {t['kit_fallback']})"))
    sug = plan["approvers"]["suggested"]
    print("승인 후보: " + (", ".join(f"@{u} ({'/'.join(w)})" for u, w in sug.items()) or "없음 — 직접 고른다"))
    return 0
