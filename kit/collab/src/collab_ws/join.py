"""모듈 합류 — 진행 중인 워크스페이스에 모듈을 추가하고, 분석하고, 준비가 되면 active 로 올린다.

단계 (workspace.toml 의 status):
  incoming  합류 중. 받아서 읽고 분석한다. 다른 모듈이 이 모듈에 새로 기대는 변경(호출·계약)은
            합류 결정에 적은 범위만 한다. 모듈 자체의 변경은 합류 준비(지침·템플릿·CI)부터.
  active    합류 끝. 공통 규칙·잠금·승인 규칙을 다른 모듈과 똑같이 따른다.
  (그 밖에 planned · merging · archived 는 그대로)

  ws add <이름> --url <git 주소> [--branch main] [--role …] [--uses a,b] [--work code|design|doc] [--path P]
  ws add <이름> --link <주소> [--link …] [--mcp figma] [--owner u] [--work design]
      workspace.toml 에 status = "incoming" 으로 덧붙이고, 받고(.gitignore 포함), 분석을 .collab/join-<이름>.md 에 쓴다
  ws ready <이름> [--promote] [--json]
      합류 준비 점검. 필수 항목이 모두 통과하고 합류 결정이 Accepted 면 --promote 가 status 를 active 로 바꾼다

합류 결정은 모듈의 `decision = "NNNN"` 으로 잇는다 (결정 기록: 왜 지금, 역할·경계, 계약, 충돌과 해결, active 전 범위).
"""

from __future__ import annotations

import json
import re
import subprocess
import tomllib
from pathlib import Path

NAME = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
STATE = re.compile(r"^- 상태:\s*(\S+)", re.M)


def _q(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def add_block(name: str, a) -> str:
    lines = ["", f"[modules.{name}]"]
    if a.link:
        lines += ['kind = "link"', f"work = {_q(a.work or 'doc')}",
                  "links = [" + ", ".join(_q(u) for u in a.link) + "]"]
        if a.mcp:
            lines.append(f"mcp = {_q(a.mcp)}")
    else:
        lines += [f"url = {_q(a.url)}", f"branch = {_q(a.branch)}"]
        if a.work and a.work != "code":
            lines.append(f"work = {_q(a.work)}")
        if a.path:
            lines.append(f"path = {_q(a.path)}")
    lines.append('status = "incoming"  # 합류 중 — `ws ready ' + name + '` 통과 + 합류 결정 Accepted 후 active')
    lines.append(f"role = {_q(a.role or '')}")
    uses = [u.strip() for u in (a.uses or "").split(",") if u.strip()]
    if uses:
        lines.append("uses = [" + ", ".join(_q(u) for u in uses) + "]")
    if a.owner:
        lines.append("owners = [" + ", ".join(_q(o) for o in a.owner) + "]")
    lines.append('# decision = "NNNN"   # 합류 결정 번호 (/collab:add 가 채운다)')
    return "\n".join(lines) + "\n"


def add(ws, a) -> list[str]:
    name = a.name
    if not NAME.match(name):
        raise SystemExit(f"ws: 모듈 이름은 소문자·숫자·. _ - 만: {name}")
    data = tomllib.loads((ws.root / "workspace.toml").read_text(encoding="utf-8"))
    if name in data.get("modules", {}):
        raise SystemExit(f"ws: 이미 있는 모듈: {name} (`ws ready {name}`)")
    if bool(a.url) == bool(a.link):
        raise SystemExit("ws: --url(git 저장소) 와 --link(git 밖 주소) 중 하나를 주세요")
    if not a.link:
        from . import layout

        clash = layout.collisions_for_new(data, name, a.path, a.url)
        if clash:
            raise SystemExit("ws: 추가하지 않습니다 —\n  " + "\n  ".join(clash))
    f = ws.root / "workspace.toml"
    text = f.read_text(encoding="utf-8")
    f.write_text(text.rstrip("\n") + "\n" + add_block(name, a), encoding="utf-8")
    tomllib.loads(f.read_text(encoding="utf-8"))  # 깨졌으면 여기서 멈춘다
    return [f"✓ workspace.toml 에 [modules.{name}] (status = incoming)"]


def analyze(ws, name: str) -> tuple[dict, Path]:
    """새 모듈의 사실: 스캔 결과, 다른 모듈과 서로 언급, 이 모듈을 언급하는 결정 기록."""
    from . import bootstrap

    data = tomllib.loads((ws.root / "workspace.toml").read_text(encoding="utf-8"))
    spec = data["modules"][name]
    out: dict = {"module": name, "kind": spec.get("kind", "repo"), "repo": None, "mentions_out": {},
                 "mentions_in": {}, "uses_draft": [], "used_by_draft": [], "decisions": []}
    if spec.get("kind") != "link":
        rel = spec.get("path", name)
        result = bootstrap.scan(ws.root, 2)
        uses = bootstrap.infer_uses(result)
        for r in result["repos"]:
            if r["path"] == rel:
                out["repo"] = r
                out["mentions_out"] = r["mentions"]
                out["uses_draft"] = uses.get(r["name"], [])
            elif Path(rel).name in r["mentions"]:
                m = r["mentions"][Path(rel).name]
                out["mentions_in"][r["name"]] = m
                if m["files"] >= 2:
                    out["used_by_draft"].append(r["name"])
    if ws.decisions_dir.is_dir():
        for d in sorted(ws.decisions_dir.glob("[0-9][0-9][0-9][0-9]-*.md")):
            text = d.read_text(encoding="utf-8")
            if re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text):
                st = STATE.search(text)
                out["decisions"].append({"file": d.name, "state": st.group(1) if st else "?"})
    md = to_markdown(out)
    dst = ws.root / ".collab" / f"join-{name}.md"
    dst.parent.mkdir(exist_ok=True)
    dst.write_text(md, encoding="utf-8")
    (ws.root / ".collab" / f"join-{name}.json").write_text(json.dumps(out, ensure_ascii=False, indent=2),
                                                           encoding="utf-8")
    _ignore_collab(ws.root)
    return out, dst


def _ignore_collab(root: Path) -> None:
    if not (root / ".git").exists():
        return
    r = subprocess.run(["git", "-C", str(root), "check-ignore", "-q", "--no-index", ".collab/"], capture_output=True)
    if r.returncode != 0:
        gi = root / ".gitignore"
        have = gi.read_text(encoding="utf-8").splitlines() if gi.exists() else []
        gi.write_text("\n".join(have + ["/.collab/"]).lstrip("\n") + "\n", encoding="utf-8")


def _mentions(m: dict) -> str:
    return "; ".join(f"{k} {v['files']}곳" for k, v in m.items())


def to_markdown(a: dict) -> str:
    out = [f"# 합류 분석: {a['module']}", "", "판단 없는 사실이다. 역할·경계·충돌은 사람이(/collab:add) 정한다.", ""]
    r = a["repo"]
    if r:
        out += [f"- 원격: {r['remote'] or '-'} · 브랜치 {r['branch']} · 커밋 {r['commits']}"
                f" · 기여자 {r['contributors']}명",
                f"- 언어: {', '.join(f'{k} {v}' for k, v in r['languages'][:6]) or '-'}",
                f"- 의존성 파일: {', '.join(r['manifests']) or '-'} · CI: {', '.join(r['ci']) or '-'}"
                f" · Docker: {', '.join(r['docker']) or '-'}",
                f"- AI 지침: {', '.join(r['ai_guides']) or '없음'}"
                f" · 결정 문서: {', '.join(r['decision_docs'][:6]) or '-'}",
                f"- 환경 변수 접두어: {', '.join(r['env_prefixes'][:8]) or '-'}"]
    elif a["kind"] == "link":
        out.append("- 링크 모듈: 저장소가 없다. 연결된 MCP 서버로 내용을 읽어 분석한다.")
    if a["mentions_out"]:
        out.append("- 이 모듈이 언급하는 모듈: " + _mentions(a["mentions_out"]))
    if a["mentions_in"]:
        out.append("- 이 모듈을 언급하는 모듈: " + _mentions(a["mentions_in"]))
    out.append(f"- uses 초안: {', '.join(a['uses_draft']) or '없음'} · 이 모듈을 쓰는 쪽 초안: "
               f"{', '.join(a['used_by_draft']) or '없음'}")
    out.append("- 이 모듈을 언급하는 결정 기록: " + (", ".join(f"{d['file']} ({d['state']})" for d in a["decisions"])
                                            or "없음"))
    if r and r.get("recent"):
        out += ["- 최근 커밋:", *[f"  - {c}" for c in r["recent"][:8]]]
    return "\n".join(out) + "\n"


# ── 준비 점검 ─────────────────────────────────────────────────────────
def readiness(ws, name: str) -> dict:
    from . import forge
    from .guard import unignored_modules

    data = tomllib.loads((ws.root / "workspace.toml").read_text(encoding="utf-8"))
    spec = data.get("modules", {}).get(name)
    if spec is None:
        raise SystemExit(f"ws: 매니페스트에 없는 모듈: {name}")
    items: list[dict] = []

    def item(key: str, ok: bool, required: bool, detail: str) -> None:
        items.append({"check": key, "ok": ok, "required": required, "detail": detail})

    item("역할", bool(spec.get("role")), True, spec.get("role") or "workspace.toml 에 role 을 적는다")
    did = str(spec.get("decision", "")).zfill(4) if spec.get("decision") else ""
    dstate = ""
    if did and ws.decisions_dir.is_dir():
        hit = sorted(ws.decisions_dir.glob(f"{did}-*.md"))
        if hit:
            st = STATE.search(hit[0].read_text(encoding="utf-8"))
            dstate = st.group(1) if st else "?"
    item("합류 결정", dstate == "Accepted", True,
         f"{did} {dstate}" if did else "decision = \"NNNN\" 이 없다 (/collab:decide 로 합류 결정)")
    if spec.get("kind") == "link":
        item("링크", bool(spec.get("links")), True, ", ".join(spec.get("links", [])) or "links 가 없다")
        item("읽는 방법", bool(spec.get("mcp") or spec.get("owners")), True,
             f"MCP {spec.get('mcp')}" if spec.get("mcp") else (", ".join(spec.get("owners", [])) or "mcp 또는 owners"))
    else:
        path = ws.root / spec.get("path", name)
        cloned = (path / ".git").exists()
        item("받음", cloned, True, str(path) if cloned else "`ws sync " + name + "`")
        rel = spec.get("path", name)
        item("워크스페이스에서 제외", cloned and rel not in unignored_modules(ws.root), True,
             f"/{rel}/ 가 .gitignore 에 있다" if cloned else "받은 뒤 확인")
        if cloned:
            guide = next((g for g in ("AGENTS.md", "CLAUDE.md") if (path / g).is_file()), "")
            stub = guide == "AGENTS.md" and re.fullmatch(r"\s*@\S+\s*", (path / guide).read_text(encoding="utf-8"))
            item("지침 파일", bool(guide), True, (guide + (" (CLAUDE.md 를 불러오는 한 줄 — 원본을 AGENTS.md 로)"
                                                       if stub else "")) if guide else "AGENTS.md 가 없다")
            info = forge.describe(path, spec.get("branch", "main"),
                                  spec.get("host", data.get("workspace", {}).get("host", "")), check_cli=False)
            tpl = info.get("template", "")
            item("리뷰 요청 템플릿", bool(tpl) and (path / tpl).is_file(), True,
                 tpl or "호스트를 모른다 (host = \"github\"|\"gitlab\")")
            ci = any((path / c).exists() for c in (".gitlab-ci.yml", ".github/workflows"))
            item("CI", ci, False, "있음" if ci else "리뷰 요청에서 lint·test 가 돌게")
        lock = ws.root / "workspace.lock"
        locked = lock.is_file() and name in tomllib.loads(lock.read_text(encoding="utf-8")).get("modules", {})
        item("잠금", locked, False, "workspace.lock 에 있음" if locked else "active 로 올리는 MR 에서 `ws lock`")
    rules = data.get("approvals", {}).get("rules", [])
    has_rule = any(f"module:{name}" in (r.get("when") if isinstance(r.get("when"), list) else [r.get("when")])
                   for r in rules) or bool(spec.get("owners"))
    item("승인 규칙", has_rule, False, "module:" + name + " 규칙 또는 owners" if not has_rule else "있음")
    contract_needed = bool(spec.get("uses")) or any(name in s.get("uses", []) for s in data["modules"].values())
    if contract_needed:
        item("계약 문서", bool(spec.get("contract")) or any(
            str(c).startswith(name + "/") for s in data["modules"].values()
            for c in ([s["contract"]] if isinstance(s.get("contract"), str) else s.get("contract", []))),
            False, "다른 모듈과 주고받는다면 contract 를 적는다")
    ready = all(i["ok"] for i in items if i["required"])
    return {"module": name, "status": spec.get("status", "active"), "ready": ready, "items": items}


def promote(ws, name: str) -> str:
    f = ws.root / "workspace.toml"
    text = f.read_text(encoding="utf-8")
    m = re.search(rf"^\[modules\.{re.escape(name)}\]\s*$(.*?)(?=^\[|\Z)", text, flags=re.M | re.S)
    if not m:
        raise SystemExit(f"ws: [modules.{name}] 를 찾지 못했습니다")
    body = re.sub(r'^status\s*=\s*"incoming".*$', 'status = "active"', m.group(1), count=1, flags=re.M)
    if body == m.group(1):
        return f"· {name}: status 가 incoming 이 아니다 — 바꾸지 않음"
    f.write_text(text[:m.start(1)] + body + text[m.end(1):], encoding="utf-8")
    tomllib.loads(f.read_text(encoding="utf-8"))
    return f"✓ {name}: status = active (이 변경과 `ws lock` 을 워크스페이스 MR 로)"


def print_ready(r: dict, as_json: bool) -> int:
    if as_json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r["ready"] else 1
    print(f"# {r['module']} 합류 준비 (지금 {r['status']})")
    for i in r["items"]:
        mark = "✓" if i["ok"] else ("✗" if i["required"] else "·")
        print(f"{mark} {i['check']}{'' if i['required'] else ' (권장)'}: {i['detail']}")
    print("→ active 로 올릴 수 있음: `ws ready " + r["module"] + " --promote`" if r["ready"]
          else "→ 필수(✗)를 채우면 active 로 올릴 수 있다")
    return 0 if r["ready"] else 1
