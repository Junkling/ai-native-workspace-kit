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
from urllib.parse import quote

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
            "update": 'glab mr update <번호> --description "$(cat <설명파일>)"',
            "setup": "ws forge --setup",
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
            "update": "gh pr edit <번호> --body-file <설명파일>",
            "setup": "ws forge --setup",
            "approvals": "gh pr view <번호> --json reviews,reviewDecision",
            "settings": "Settings → Branches/Rules (기본 브랜치: Require a pull request, Require approvals N, "
                        "Require status checks, Require conversation resolution, Block force pushes); "
                        "Settings → General (Allow squash merging only, Automatically delete head branches); "
                        "특정인 필수 승인: CODEOWNERS + Require review from Code Owners",
        }
    else:
        info |= {"term": "리뷰 요청", "cli": "", "template": "", "new_url": "", "create": "", "view": "", "update": "",
                 "approvals": "", "settings": "workspace.toml 에 host = \"github\" 또는 \"gitlab\" 을 적으세요"}
    from .work import TEMPLATE_PATHS as BY_WORK

    info["templates"] = BY_WORK.get(kind, {})  # 업무 종류별(code·design·doc) 템플릿 위치
    info["cli_ready"] = _cli_ready(info["cli"], host) if (check_cli and info["cli"]) else False
    return info


STATUS = {"A": "추가", "M": "수정", "D": "삭제", "R": "이름 변경", "C": "복사", "T": "형식 변경"}


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=False).stdout.rstrip()


def _title(repo: Path, path: str) -> str:
    """마크다운 파일이면 첫 제목을 돌려준다 (개요에서 파일이 무엇인지 보이게)."""
    if not path.endswith(".md"):
        return ""
    try:
        for line in (repo / path).read_text(encoding="utf-8").splitlines()[:40]:
            if line.startswith("# "):
                return line[2:].strip()
    except OSError:
        pass
    return ""


def file_links(repo: Path, info: dict, base: str = "") -> dict:
    """기본 브랜치 대비 바뀐 파일마다 커밋에 고정된 웹 링크. 개요(리뷰 요청 설명)에 붙인다."""
    web, kind = info.get("web", ""), info.get("kind", "")
    base = base or f"origin/{info.get('default_branch', 'main')}"
    sha = _git(repo, "rev-parse", "HEAD")
    base_sha = _git(repo, "merge-base", base, "HEAD")
    pushed = bool(_git(repo, "branch", "-r", "--contains", sha)) if sha else False
    sep = "/-/" if kind == "gitlab" else "/"

    def blob(rev: str, path: str) -> str:
        return f"{web}{sep}blob/{rev}/{quote(path)}" if web and kind in ("gitlab", "github") else ""

    files = []
    for line in _git(repo, "diff", "--name-status", "-M", f"{base_sha}..{sha}").splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        code, path = parts[0][:1], parts[-1]
        entry = {"status": STATUS.get(code, code), "path": path, "title": _title(repo, path)}
        if code == "R" and len(parts) == 3:
            entry["from"] = parts[1]
        entry["url"] = blob(base_sha, path) if code == "D" else blob(sha, path)
        files.append(entry)
    ok = web and kind in ("gitlab", "github")
    return {
        "commit": sha[:12], "base": base, "pushed": pushed, "files": files,
        "commit_url": f"{web}{sep}commit/{sha}" if ok else "",
        "compare_url": f"{web}{sep}compare/{base_sha}...{sha}" if ok else "",
    }


def links_markdown(name: str, links: dict) -> str:
    out = [f"### 바뀐 파일 — {name} (커밋 `{links['commit']}` 기준 고정 링크)", ""]
    for f in links["files"]:
        label = f"[{f['path']}]({f['url']})" if f["url"] else f"`{f['path']}`"
        extra = f" ← `{f['from']}`" if f.get("from") else ""
        title = f" — {f['title']}" if f["title"] else ""
        out.append(f"- {f['status']} {label}{extra}{title}")
    if not links["files"]:
        out.append("- (바뀐 파일 없음)")
    if links["compare_url"]:
        out += ["", f"전체 비교: {links['compare_url']}"]
    return "\n".join(out)


def run(ws, names: list[str], as_json: bool, data: dict, links: bool = False, base: str = "") -> int:
    ws_host = data.get("workspace", {}).get("host", "")
    mods = data.get("modules", {})
    targets = []
    if (ws.root / ".git").exists() and (not names or "workspace" in names):
        targets.append(("(workspace)", ws.root, "main", ws_host))
    for m in ws.modules:
        if (m.path / ".git").exists() and (not names or m.name in names):
            targets.append((m.name, m.path, m.branch, mods.get(m.name, {}).get("host", ws_host)))
    result = {name: describe(path, default, override, check_cli=not links)
              for name, path, default, override in targets}
    if links:
        paths = {name: path for name, path, _, _ in targets}
        for name, info in result.items():
            info["links"] = file_links(paths[name], info, base)
        if not as_json:
            for name, info in result.items():
                lk = info["links"]
                if not lk["files"]:
                    continue
                print(links_markdown(name, lk))
                if not lk["pushed"]:
                    print(f"\n> 주의: 커밋 {lk['commit']} 이 아직 원격에 없습니다. push 해야 링크가 열립니다.")
                print()
            return 0
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    for name, i in result.items():
        cli = f"{i['cli']} {'준비됨' if i['cli_ready'] else '없음/로그인 필요'}" if i["cli"] else "-"
        print(f"{name:<14} {i['kind']:<7} {i['term']:<4} {i['web'] or '(원격 없음)'}  CLI: {cli}")
    return 0
