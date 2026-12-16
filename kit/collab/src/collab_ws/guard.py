#!/usr/bin/env python3
"""PreToolUse 훅(Claude Code Bash, Codex 셸) — 워크스페이스 안의 저장소에서 브랜치·MR 규칙을 지키게 막는다.

막는 것 (워크스페이스 = 위로 올라가며 workspace.toml 이 있는 폴더. 그 밖의 저장소는 건드리지 않는다):
  - 보호 브랜치(모듈의 기본 브랜치, main, master)에서 git commit / git merge
  - 보호 브랜치로 git push (refspec 지정 포함), 보호 브랜치에서 인자 없는 git push
  - git push --force / -f (보호 브랜치가 아니면 --force-with-lease 는 허용)
  - glab mr merge / glab mr accept / gh pr merge (합치기는 리뷰어가 GitHub·GitLab 에서)

예외: 아직 커밋이 하나도 없는 저장소의 첫 커밋(저장소를 처음 만들 때).
막을 때는 종료 코드 2 와 stderr 로 이유를 에이전트에게 돌려준다. 그 밖의 오류는 막지 않는다(fail-open):
최종 방어선은 GitLab 보호 브랜치이고, 이 훅은 실수를 일찍 잡는 장치다.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
import tomllib
from pathlib import Path

ALWAYS_PROTECTED = {"main", "master"}
SEGMENT_SPLIT = re.compile(r"\s*(?:&&|\|\||;|\n|\|)\s*")


def git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=5)
    return r.stdout.strip() if r.returncode == 0 else ""


def repo_root(p: Path) -> Path | None:
    out = git(p, "rev-parse", "--show-toplevel")
    return Path(out) if out else None


def protected_for(repo: Path) -> set[str] | None:
    """워크스페이스 안이면 보호 브랜치 집합, 밖이면 None."""
    for d in [repo, *repo.parents]:
        f = d / "workspace.toml"
        if f.is_file():
            names = set(ALWAYS_PROTECTED)
            try:
                data = tomllib.loads(f.read_text(encoding="utf-8"))
                names |= {m.get("branch", "main") for m in data.get("modules", {}).values()}
                names |= set(data.get("workspace", {}).get("protected", []))
            except (OSError, tomllib.TOMLDecodeError):
                pass
            return names
    return None


def check_git(argv: list[str], cwd: Path) -> str | None:
    """git 명령 하나를 보고 막을 이유를 돌려준다."""
    args = argv[1:]
    repo_dir = cwd
    while args and args[0].startswith("-"):
        if args[0] == "-C" and len(args) > 1:
            repo_dir = (cwd / args[1]).resolve()
            args = args[2:]
        elif args[0] in ("-c",) and len(args) > 1:
            args = args[2:]
        else:
            args = args[1:]
    if not args:
        return None
    sub, rest = args[0], args[1:]
    if sub not in ("commit", "push", "merge"):
        return None
    repo = repo_root(repo_dir)
    if repo is None:
        return None
    protected = protected_for(repo)
    if protected is None:
        return None
    branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    has_commits = bool(git(repo, "rev-parse", "--verify", "-q", "HEAD"))
    where = f"{repo.name}@{branch or '?'}"

    if sub == "commit":
        if branch in protected and has_commits:
            return (f"{where}: 보호 브랜치에 직접 커밋하지 않습니다. "
                    f"작업 브랜치를 만드세요 (`ws branch <type>/<이슈>-<요약> {repo.name}` 또는 `git switch -c …`).")
        return None
    if sub == "merge":
        if branch in protected and not ({"--abort", "--continue", "--quit"} & set(rest)):
            return (f"{where}: 보호 브랜치로의 합치기는 리뷰 요청(PR/MR)에서 리뷰어가 합니다. "
                    "로컬에서 merge 하지 않습니다.")
        return None
    # push
    force = any(a in ("-f", "--force") or a.startswith("--force=") for a in rest)
    lease = any(a.startswith("--force-with-lease") for a in rest)
    positional = [a for a in rest if not a.startswith("-")]
    refspecs = positional[1:]  # 첫 번째는 원격 이름
    targets = set()
    for spec in refspecs:
        dst = spec.split(":", 1)[1] if ":" in spec else spec
        dst = dst.lstrip("+").removeprefix("refs/heads/")
        if dst == "HEAD":
            dst = branch
        targets.add(dst)
        if spec.startswith("+"):
            force = True
    if not refspecs:
        targets.add(branch)
    hit = targets & protected
    if hit:
        return (f"{where}: 보호 브랜치({', '.join(sorted(hit))})로 push 하지 않습니다. "
                "작업 브랜치를 push 하고 리뷰 요청(PR/MR)을 여세요 (`/collab:mr`, Codex `$collab-mr`).")
    if force and not lease:
        return f"{where}: --force 대신 --force-with-lease 를 씁니다 (남의 커밋을 덮지 않게)."
    return None


MERGE_CLI = re.compile(
    r"^(glab\s+mr\s+(merge|accept)|gh\s+pr\s+merge"
    r"|gh\s+api\s+.*pulls/\d+/merge|glab\s+api\s+.*merge_requests/\d+/merge)\b"
)


def check(command: str, cwd: Path) -> str | None:
    for seg in SEGMENT_SPLIT.split(command):
        seg = seg.strip()
        if not seg:
            continue
        if MERGE_CLI.match(seg):
            return "PR/MR 합치기는 사람이(리뷰어가) GitHub·GitLab 에서 합니다. 에이전트는 합치지 않습니다."
        try:
            argv = shlex.split(seg)
        except ValueError:
            continue
        # 앞쪽 환경 변수 지정(FOO=1 git …)을 건너뛴다
        while argv and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", argv[0]):
            argv = argv[1:]
        if not argv:
            continue
        if argv[0] == "cd" and len(argv) > 1:
            cwd = (cwd / Path(argv[1]).expanduser()).resolve()
            continue
        if Path(argv[0]).name == "git":
            reason = check_git(argv, cwd)
            if reason:
                return reason
    return None


def main() -> int:
    try:
        data = json.load(sys.stdin)
        # Claude Code 는 tool_name "Bash", Codex 는 셸 도구 이름이 버전마다 다를 수 있어 command 문자열로 판단한다
        tool_input = data.get("tool_input") or {}
        command = tool_input.get("command", "") if isinstance(tool_input, dict) else ""
        if isinstance(command, list):  # 일부 클라이언트는 argv 배열로 준다
            command = " ".join(shlex.quote(c) for c in command)
        if not isinstance(command, str) or not command:
            return 0
        cwd = Path(data.get("cwd") or ".").resolve()
        reason = check(command, cwd)
    except Exception:  # 훅 자체 오류로 작업을 막지 않는다
        return 0
    if reason:
        print(f"[collab 브랜치 규칙] {reason}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
