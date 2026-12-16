"""ws forge — 저장소가 어느 Git 호스트(GitHub / GitLab)에 있는지 알아내고, 호스트별 리뷰 요청 방법을 알려 준다.

스킬과 문서는 호스트 이름을 하드코딩하지 않고 이 결과를 쓴다.
용어: GitLab 의 MR(Merge Request) = GitHub 의 PR(Pull Request).
이 키트의 문서에서 "리뷰 요청" 은 둘 다를 뜻한다.

판단 순서: workspace.toml 의 모듈 `host` → [workspace] `host` → 원격 URL 의 호스트 이름(github / gitlab 포함 여부).
자체 호스팅(GitHub Enterprise, 사내 GitLab) 주소가 이름으로 구분되지 않으면 `host = "github"|"gitlab"` 를 적는다.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

TEMPLATE_PATHS = {
    "gitlab": ".gitlab/merge_request_templates/Default.md",
    "github": ".github/pull_request_template.md",
}


def web_url(remote: str) -> tuple[str, str]:
    """원격 URL → (호스트 이름, 웹 주소). 자격증명은 버린다."""
    r = remote.strip()
    m = re.match(r"^(?:ssh://)?git@([^:/]+)[:/](.+?)(?:\.git)?/?$", r)
    if m:
        return m.group(1), f"https://{m.group(1)}/{m.group(2)}"
    m = re.match(r"^https?://(?:[^@/]+@)?([^/]+)/(.+?)(?:\.git)?/?$", r)
    if m:
        return m.group(1), f"https://{m.group(1)}/{m.group(2)}"
    return "", ""


def kind_of(host: str, override: str = "") -> str:
    if override in ("github", "gitlab"):
        return override
    h = host.lower()
    if "github" in h:
        return "github"
    if "gitlab" in h:
        return "gitlab"
    return "unknown"


def _cli_ready(cli: str, host: str) -> bool:
    if not shutil.which(cli):
        return False
    args = [cli, "auth", "status"] + (["--hostname", host] if host else [])
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=8).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def describe(repo: Path, branch_default: str, override: str = "", check_cli: bool = True) -> dict:
    remote = subprocess.run(["git", "-C", str(repo), "remote", "get-url", "origin"],
                            capture_output=True, text=True).stdout.strip()
    host, web = web_url(remote)
    kind = kind_of(host, override)
    branch = subprocess.run(["git", "-C", str(repo), "rev-parse", "--abbrev-ref", "HEAD"],
                            capture_output=True, text=True).stdout.strip()
    info = {"kind": kind, "host": host, "web": web, "default_branch": branch_default, "branch": branch}
    if kind == "gitlab":
        info |= {
            "term": "MR",
            "cli": "glab",
            "template": TEMPLATE_PATHS["gitlab"],
            "new_url": f"{web}/-/merge_requests/new?merge_request[source_branch]={branch}"
                       f"&merge_request[target_branch]={branch_default}" if web else "",
            "create": f'glab mr create --draft --target-branch {branch_default} --title "<제목>" '
                      '--description "$(cat <설명파일>)" --reviewer <u1>,<u2> --remove-source-branch '
                      "--squash-before-merge",
            "view": "glab mr view <번호>",
            "approvals": "glab api projects/:id/merge_requests/<번호>/approvals",
            "settings": "Settings → Repository → Protected branches (기본 브랜치: push 금지, merge Developer+); "
                        "Settings → Merge requests (Pipelines must succeed, All threads resolved, Squash, "
                        "Delete source branch); 승인: Premium 이상에서 Approval rules",
        }
    elif kind == "github":
        info |= {
            "term": "PR",
            "cli": "gh",
            "template": TEMPLATE_PATHS["github"],
            "new_url": f"{web}/compare/{branch_default}...{branch}?expand=1" if web else "",
            "create": f'gh pr create --draft --base {branch_default} --title "<제목>" --body-file <설명파일> '
                      "--reviewer <u1>,<u2>",
            "view": "gh pr view <번호> --json reviewDecision,reviews,statusCheckRollup,mergeable",
            "approvals": "gh pr view <번호> --json reviews,reviewDecision",
            "settings": "Settings → Branches/Rules (기본 브랜치: Require a pull request, Require approvals N, "
                        "Require status checks, Require conversation resolution, Block force pushes); "
                        "Settings → General (Allow squash merging only, Automatically delete head branches); "
                        "특정인 필수 승인: CODEOWNERS + Require review from Code Owners",
        }
    else:
        info |= {"term": "리뷰 요청", "cli": "", "template": "", "new_url": "", "create": "", "view": "",
                 "approvals": "", "settings": "workspace.toml 에 host = \"github\" 또는 \"gitlab\" 을 적으세요"}
    from .work import TEMPLATE_PATHS as BY_WORK

    info["templates"] = BY_WORK.get(kind, {})  # 업무 종류별(code·design·doc) 템플릿 위치
    info["cli_ready"] = _cli_ready(info["cli"], host) if (check_cli and info["cli"]) else False
    return info


def run(ws, names: list[str], as_json: bool, data: dict) -> int:
    ws_host = data.get("workspace", {}).get("host", "")
    mods = data.get("modules", {})
    targets = []
    if (ws.root / ".git").exists() and (not names or "workspace" in names):
        targets.append(("(workspace)", ws.root, "main", ws_host))
    for m in ws.modules:
        if (m.path / ".git").exists() and (not names or m.name in names):
            targets.append((m.name, m.path, m.branch, mods.get(m.name, {}).get("host", ws_host)))
    result = {name: describe(path, default, override) for name, path, default, override in targets}
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    for name, i in result.items():
        cli = f"{i['cli']} {'준비됨' if i['cli_ready'] else '없음/로그인 필요'}" if i["cli"] else "-"
        print(f"{name:<14} {i['kind']:<7} {i['term']:<4} {i['web'] or '(원격 없음)'}  CLI: {cli}")
    return 0
