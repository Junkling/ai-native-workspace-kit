"""ws codex install|uninstall|status — 같은 키트를 OpenAI Codex 에서도 쓰게 사용자 범위로 설치한다.

Claude Code 는 플러그인(skills/, agents/, hooks/)으로 받는다. Codex 에는 같은 원본을 아래로 옮겨 놓는다:
  스킬   ~/.agents/skills/collab-<이름>/SKILL.md   ($collab-sync, $collab-mr … 로 부른다)
  훅     $CODEX_HOME/hooks.json                    SessionStart(요약), PreToolUse(브랜치 규칙)
  MCP    $CODEX_HOME/config.toml [mcp_servers.collab-workspace]  워크스페이스 읽기 도구
  규칙   $CODEX_HOME/rules/collab.rules            PR/MR 합치기·강제 push 를 항상 금지 (훅이 못 잡는 경우의 두 번째 층)

모듈은 각자 git 저장소라 Codex 의 프로젝트 범위(.agents/skills, .codex/)는 모듈 안에서 워크스페이스 것을 못 본다.
그래서 사용자 범위에 둔다. 다시 실행하면 같은 내용으로 갱신된다(우리가 만든 것만 고친다).
Codex 는 새 훅을 처음 볼 때 사람이 검토·신뢰해야 동작한다 (Codex 안에서 /hooks).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import sys
from pathlib import Path

from . import __version__

MARK = ".collab-ws"
HOOK_TAG = "collab-ws"
RULES = """# collab-ws 가 설치한 규칙. 합치기는 사람이 호스트(GitHub/GitLab)에서 하고, 강제 push 는 쓰지 않는다.
# 보호 브랜치 커밋·push 는 조건부라 규칙으로 못 쓰고 PreToolUse 훅(collab-ws hook pre-tool-use)이 막는다.
prefix_rule(pattern = ["gh", "pr", "merge"], decision = "forbidden",
            justification = "PR 합치기는 리뷰어가 GitHub 에서 한다")
prefix_rule(pattern = ["glab", "mr", ["merge", "accept"]], decision = "forbidden",
            justification = "MR 합치기는 리뷰어가 GitLab 에서 한다")
prefix_rule(pattern = ["git", "push", ["--force", "-f"]], decision = "forbidden",
            justification = "--force 대신 --force-with-lease 를 쓴다")
"""
CODEX_NOTE = (
    "> Codex 용으로 collab-ws {version} 가 설치한 스킬이다(원본: 키트의 skills/{name}). "
    "AskUserQuestion 이라고 적힌 곳은 대화에서 번호 목록으로 묻고 여러 번호를 받는다. "
    "에이전트(collab:repo-analyst)를 띄우라는 곳은 하위 에이전트를 쓸 수 있으면 `references/repo-analyst.md` 를 "
    "지시문으로 주고, 아니면 그 지시문대로 저장소를 하나씩 직접 분석한다.\n"
)


def kit_dir() -> Path:
    """플러그인 원본(skills/, agents/) 위치: 소스 배치면 kit/collab, 설치된 패키지면 collab_ws/_plugin."""
    pkg = Path(__file__).resolve().parent
    for cand in (pkg.parents[1], pkg / "_plugin"):
        if (cand / "skills").is_dir():
            return cand
    raise SystemExit("ws: 스킬 원본을 찾지 못했습니다 (키트 설치가 불완전합니다)")


def homes(home: str | None) -> tuple[Path, Path]:
    base = Path(home).expanduser() if home else Path.home()
    codex_home = Path(os.environ["CODEX_HOME"]).expanduser() if (os.environ.get("CODEX_HOME") and not home) \
        else base / ".codex"
    return base / ".agents" / "skills", codex_home


def launcher() -> tuple[str, str]:
    """훅이 부를 명령과 경고."""
    if shutil.which("collab-ws"):
        return "collab-ws", ""
    pkg_parent = Path(__file__).resolve().parents[1]
    cmd = f"PYTHONPATH={shlex.quote(str(pkg_parent))} {shlex.quote(sys.executable)} -m collab_ws"
    warn = ""
    if "archive-v0" in str(pkg_parent) or "/.cache/uv/" in str(pkg_parent):
        warn = ("uvx 임시 환경에서 실행 중이라 경로가 바뀔 수 있습니다. "
                "`uv tool install '<kit>'` 로 설치한 뒤 다시 `collab-ws codex install` 하세요.")
    return cmd, warn


def transform(text: str, name: str) -> str:
    text = re.sub(r"^name:\s*.+$", f"name: collab-{name}", text, count=1, flags=re.M)
    text = text.replace('"${CLAUDE_SKILL_DIR}/../../bin/ws"', "collab-ws")
    text = text.replace("${CLAUDE_SKILL_DIR}/../../src/collab_ws/templates/", "$(collab-ws templates)/")
    text = re.sub(r"/collab:([a-z-]+)", r"$collab-\1", text)
    # 프론트매터 다음에 Codex 안내 한 줄
    parts = text.split("---", 2)
    if len(parts) == 3:
        text = f"---{parts[1]}---\n\n{CODEX_NOTE.format(version=__version__, name=name)}{parts[2]}"
    return text


def install(home: str | None) -> list[str]:
    skills_dst, codex_home = homes(home)
    src = kit_dir()
    report = []
    for skill in sorted((src / "skills").iterdir()):
        f = skill / "SKILL.md"
        if not f.is_file():
            continue
        dst = skills_dst / f"collab-{skill.name}"
        if dst.exists() and not (dst / MARK).exists():
            report.append(f"건너뜀 {dst} (직접 만든 스킬로 보임)")
            continue
        if dst.exists():
            shutil.rmtree(dst)
        dst.mkdir(parents=True)
        (dst / "SKILL.md").write_text(transform(f.read_text(encoding="utf-8"), skill.name), encoding="utf-8")
        if skill.name == "adopt":
            (dst / "references").mkdir()
            shutil.copyfile(src / "agents" / "repo-analyst.md", dst / "references" / "repo-analyst.md")
        (dst / MARK).write_text(__version__ + "\n", encoding="utf-8")
        report.append(f"스킬 {dst}")

    cmd, warn = launcher()
    hooks_file = codex_home / "hooks.json"
    data = json.loads(hooks_file.read_text(encoding="utf-8")) if hooks_file.exists() else {}
    hooks = data.setdefault("hooks", {})
    for event, arg in (("SessionStart", "session-start"), ("PreToolUse", "pre-tool-use")):
        groups = [g for g in hooks.get(event, []) if not _ours(g)]
        groups.append({"hooks": [{"type": "command", "command": f"{cmd} hook {arg}", "timeout": 15,
                                  "statusMessage": HOOK_TAG}]})
        hooks[event] = groups
    codex_home.mkdir(parents=True, exist_ok=True)
    hooks_file.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    report.append(f"훅 {hooks_file} (SessionStart, PreToolUse)")

    rules = codex_home / "rules" / "collab.rules"
    rules.parent.mkdir(parents=True, exist_ok=True)
    rules.write_text(RULES, encoding="utf-8")
    report.append(f"규칙 {rules}")
    report.append(set_mcp(codex_home, True))
    if warn:
        report.append("주의: " + warn)
    report.append("다음: Codex 를 새로 시작하고 /hooks 에서 collab-ws 훅을 검토·신뢰한다. "
                  "스킬은 $collab-sync, $collab-start, $collab-mr, $collab-decide, $collab-handoff, "
                  "$collab-add, $collab-adopt")
    return report


def uninstall(home: str | None) -> list[str]:
    skills_dst, codex_home = homes(home)
    report = []
    if skills_dst.is_dir():
        for d in sorted(skills_dst.glob("collab-*")):
            if (d / MARK).exists():
                shutil.rmtree(d)
                report.append(f"지움 {d}")
    hooks_file = codex_home / "hooks.json"
    if hooks_file.exists():
        data = json.loads(hooks_file.read_text(encoding="utf-8"))
        for event, groups in list(data.get("hooks", {}).items()):
            data["hooks"][event] = [g for g in groups if not _ours(g)]
            if not data["hooks"][event]:
                del data["hooks"][event]
        hooks_file.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        report.append(f"훅 정리 {hooks_file}")
    rules = codex_home / "rules" / "collab.rules"
    if rules.exists():
        rules.unlink()
        report.append(f"지움 {rules}")
    report.append(set_mcp(codex_home, False))
    return report


def status(home: str | None) -> list[str]:
    skills_dst, codex_home = homes(home)
    out = []
    installed = sorted(d.name for d in skills_dst.glob("collab-*") if (d / MARK).exists())
    out.append(f"스킬: {', '.join(installed) or '없음'} ({skills_dst})")
    hooks_file = codex_home / "hooks.json"
    ours = []
    if hooks_file.exists():
        data = json.loads(hooks_file.read_text(encoding="utf-8"))
        ours = [e for e, gs in data.get("hooks", {}).items() if any(_ours(g) for g in gs)]
    out.append(f"훅: {', '.join(ours) or '없음'} ({hooks_file})")
    out.append(f"규칙: {'있음' if (codex_home / 'rules' / 'collab.rules').exists() else '없음'}")
    cfg = codex_home / "config.toml"
    has = cfg.exists() and MCP_BEGIN in cfg.read_text(encoding="utf-8")
    out.append(f"MCP 서버: {'collab-workspace 있음' if has else '없음'} ({cfg})")
    return out


MCP_BEGIN = "# >>> collab-ws mcp (collab-ws codex install 이 관리)"
MCP_END = "# <<< collab-ws mcp"


def set_mcp(codex_home: Path, on: bool) -> str:
    """config.toml 에 워크스페이스 MCP 서버를 넣거나 뺀다. 표시 줄 사이만 고친다."""
    from .mcp_server import server_command

    cfg = codex_home / "config.toml"
    text = cfg.read_text(encoding="utf-8") if cfg.exists() else ""
    text = re.sub(re.escape(MCP_BEGIN) + r".*?" + re.escape(MCP_END) + r"\n?", "", text, flags=re.S)
    if not on:
        if cfg.exists():
            cfg.write_text(text, encoding="utf-8")
        return f"MCP 서버 정리 {cfg}"
    if re.search(r"^\[mcp_servers\.(\"?)collab-workspace\1\]", text, flags=re.M):
        return f"건너뜀 MCP 서버: {cfg} 에 직접 적은 collab-workspace 가 있음"
    sc = server_command(None)  # 루트는 Codex 를 시작한 폴더에서 위로 찾는다
    lines = [MCP_BEGIN, "[mcp_servers.collab-workspace]", f"command = {json.dumps(sc['command'])}",
             "args = [" + ", ".join(json.dumps(a) for a in sc["args"]) + "]"]
    if sc.get("env"):
        lines.append("env = { " + ", ".join(f"{k} = {json.dumps(v)}" for k, v in sc["env"].items()) + " }")
    lines.append(MCP_END)
    block = "\n".join(lines) + "\n"
    text = (text.rstrip("\n") + "\n\n" if text.strip() else "") + block
    codex_home.mkdir(parents=True, exist_ok=True)
    cfg.write_text(text, encoding="utf-8")
    return f"MCP 서버 {cfg} (collab-workspace: brief, status, decisions, read, links, review_plan, drift …)"


def _ours(group: dict) -> bool:
    return any(h.get("statusMessage") == HOOK_TAG for h in group.get("hooks", []))


def run(action: str, home: str | None) -> int:
    fn = {"install": install, "uninstall": uninstall, "status": status}[action]
    for line in fn(home):
        print(line)
    return 0
