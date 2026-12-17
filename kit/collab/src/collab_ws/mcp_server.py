"""ws mcp — 워크스페이스 도구를 MCP 서버(stdio, JSON-RPC 2.0, 줄 단위)로 연다. 표준 라이브러리만 쓴다.

터미널이 없는 곳(Claude Desktop, Codex, 그 밖의 MCP 클라이언트)에서도 현황·결정·검증 계획을 읽게 하려는 것.
도구는 모두 읽기 전용이다. 브랜치·커밋·리뷰 요청처럼 바꾸는 일은 스킬과 사람의 흐름으로 한다.

루트: --root → 환경 변수 COLLAB_WORKSPACE → 현재 폴더에서 위로 workspace.toml.
각 도구는 같은 패키지의 CLI 를 하위 프로세스로 돌려 결과를 텍스트로 돌려준다(서버의 stdout 을 더럽히지 않게).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from . import __version__

PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
READ_SUFFIXES = {".md", ".toml", ".lock", ".txt"}
SECRET = re.compile(r"(^|/)(\.env[^/]*|kb\.env|tokens\.json|secrets/|certs/|\.git/)")

_str_list = {"type": "array", "items": {"type": "string"}}
TOOLS = [
    {"name": "brief", "description": "워크스페이스 요약: 공통 지침 위치, 링크 모듈, 대기 중 결정, lock 어긋남, "
                                     "보호 브랜치 작업",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "status", "description": "모듈별 브랜치·커밋·변경·원격 대비·lock 일치. 링크 모듈은 MCP 이름",
     "inputSchema": {"type": "object", "properties": {"fetch": {"type": "boolean", "description": "먼저 git fetch"}}}},
    {"name": "check", "description": "브랜치 규칙 위반: 보호 브랜치 작업, 이름 규칙, 뒤처짐, 오래된 브랜치",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "decisions", "description": "결정 기록 목록 (번호, 상태, 제목, 파일)",
     "inputSchema": {"type": "object", "properties": {"open": {"type": "boolean", "description": "Proposed 만"}}}},
    {"name": "read", "description": "워크스페이스 안의 문서 하나를 읽는다 (.md .toml .lock .txt). "
                                    "예: status.md, AGENTS.md, decisions/0014-branch-and-mr.md, log/…",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string", "description": "루트 기준 경로"}},
                     "required": ["path"]}},
    {"name": "links", "description": "링크 모듈(git 밖: Figma, Notion …)의 주소, 읽을 MCP 서버, 담당자, 이슈 관리 위치",
     "inputSchema": {"type": "object", "properties": {"modules": _str_list}}},
    {"name": "review_plan",
     "description": "모듈의 업무 종류(code·design·doc)에 맞는 검증 단계·체크 항목·리뷰 템플릿·승인 후보",
     "inputSchema": {"type": "object", "properties": {"module": {"type": "string"}}, "required": ["module"]}},
    {"name": "drift", "description": "기획·결정·계약과 어긋날 수 있는 변경 신호, 겹치는 브랜치, 링크 모듈, 승인 후보",
     "inputSchema": {"type": "object", "properties": {"modules": _str_list, "merged": {
         "type": "boolean", "description": "lock 이후 합쳐진 변경"}}}},
    {"name": "forge", "description": "저장소별 Git 호스트(GitHub/GitLab), 웹 주소, 리뷰 요청 명령, 템플릿 위치. "
                                     "links=true 면 바뀐 파일의 커밋 고정 링크(리뷰 요청 개요용)",
     "inputSchema": {"type": "object", "properties": {"modules": _str_list, "links": {"type": "boolean"}}}},
]
for _t in TOOLS:
    _t["annotations"] = {"readOnlyHint": True, "openWorldHint": False}


def resolve_root(root: str | None) -> Path | None:
    from .cli import find_root

    start = root or os.environ.get("COLLAB_WORKSPACE") or os.getcwd()
    return find_root(Path(start).expanduser().resolve())


def _cli(root: Path, args: list[str]) -> tuple[str, bool]:
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]))
    try:
        r = subprocess.run([sys.executable, "-m", "collab_ws", *args], cwd=root, capture_output=True,
                           text=True, timeout=120, env=env)
    except subprocess.TimeoutExpired:
        return "시간 초과 (120초)", True
    out = (r.stdout + (("\n" + r.stderr) if r.stderr.strip() else "")).strip()
    return out or "(출력 없음)", r.returncode not in (0, 1)


def _read(root: Path, rel: str) -> tuple[str, bool]:
    p = (root / rel).resolve()
    try:
        relp = p.relative_to(root.resolve()).as_posix()
    except ValueError:
        return "워크스페이스 밖의 경로는 읽지 않습니다", True
    if SECRET.search(relp) or p.suffix not in READ_SUFFIXES:
        return f"읽지 않는 파일입니다 (허용: {', '.join(sorted(READ_SUFFIXES))}, 비밀 파일 제외)", True
    if not p.is_file():
        return f"없는 파일: {relp}", True
    data = p.read_text(encoding="utf-8", errors="replace")
    return (data[:200_000] + ("\n… (잘림)" if len(data) > 200_000 else "")), False


def call(root: Path | None, name: str, args: dict) -> tuple[str, bool]:
    if root is None:
        return ("워크스페이스를 찾지 못했습니다. 서버를 --root <워크스페이스> 로 띄우거나 "
                "COLLAB_WORKSPACE 를 설정하세요.", True)
    mods = [m for m in args.get("modules", []) if isinstance(m, str)]
    match name:
        case "brief":
            return _cli(root, ["brief"])
        case "status":
            return _cli(root, ["status"] + (["--fetch"] if args.get("fetch") else []))
        case "check":
            return _cli(root, ["check"])
        case "decisions":
            return _cli(root, ["decisions"] + (["--open"] if args.get("open") else []))
        case "read":
            return _read(root, str(args.get("path", "")))
        case "links":
            return _cli(root, ["links", *mods, "--json"])
        case "review_plan":
            return _cli(root, ["review", str(args.get("module", "")), "--json"])
        case "drift":
            return _cli(root, ["drift", *mods, "--json"] + (["--merged"] if args.get("merged") else []))
        case "forge":
            return _cli(root, ["forge", *mods, "--json"] + (["--links"] if args.get("links") else []))
    return f"알 수 없는 도구: {name}", True


def handle(msg: dict, root: Path | None) -> dict | None:
    mid, method = msg.get("id"), msg.get("method", "")
    if mid is None:  # 알림 (notifications/initialized 등)
        return None
    if method == "initialize":
        want = msg.get("params", {}).get("protocolVersion", PROTOCOLS[0])
        result = {"protocolVersion": want if want in PROTOCOLS else PROTOCOLS[0],
                  "capabilities": {"tools": {"listChanged": False}},
                  "serverInfo": {"name": "collab-workspace", "version": __version__},
                  "instructions": "워크스페이스(workspace.toml)의 현황·결정·검증 계획을 읽는 도구. 먼저 brief, "
                                  "작업 전 decisions/read 로 관련 결정, 리뷰 요청 전 review_plan·drift."}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        p = msg.get("params", {})
        text, err = call(root, p.get("name", ""), p.get("arguments") or {})
        result = {"content": [{"type": "text", "text": text}], "isError": err}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def serve(root_arg: str | None) -> int:
    root = resolve_root(root_arg)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            out = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            try:
                out = handle(msg, root) if isinstance(msg, dict) else None
            except Exception as e:  # 서버가 죽지 않게
                out = {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32603, "message": str(e)}}
        if out is not None:
            sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


def server_command(root: str | None) -> dict:
    """MCP 클라이언트 설정에 넣을 실행 명령 (command, args, env)."""
    import shutil

    args = ["mcp"] + (["--root", str(Path(root).expanduser().resolve())] if root else [])
    if shutil.which("collab-ws"):
        return {"command": "collab-ws", "args": args}
    return {"command": sys.executable, "args": ["-m", "collab_ws", *args],
            "env": {"PYTHONPATH": str(Path(__file__).resolve().parents[1])}}


def print_config(root: str | None) -> int:
    r = resolve_root(root)
    cfg = {"mcpServers": {"collab-workspace": server_command(str(r) if r else root)}}
    print(json.dumps(cfg, ensure_ascii=False, indent=2))
    if r is None:
        print("주의: 워크스페이스를 찾지 못했습니다. --root <워크스페이스 경로> 를 주세요.", file=sys.stderr)
    return 0
