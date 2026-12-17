"""ws forge --setup — 저장소가 쓰는 Git 호스트(GitHub / GitLab)에 맞춰 리뷰 요청 도구를 준비한다.

저장소마다 (호스트 종류, 호스트 주소) 를 알아내고 아래를 본다:

1. CLI: GitLab → glab, GitHub → gh. 없으면 설치 방법을 보여 주고, `--install` 이면 공식 릴리스를
   체크섬을 확인한 뒤 ~/.local/bin 에 받는다(패키지 매니저가 없거나 깨졌을 때도 되게).
2. 로그인: 호스트 주소별. 로그인 자체는 사람이 한다(`glab auth login --hostname …` / `gh auth login`).
   키트는 토큰을 받거나 저장하지 않는다.
3. 리뷰 요청 템플릿: 호스트에 맞는 경로에 업무 종류별(code·design·doc) 템플릿이 있는지.
4. 저장소 설정(로그인했을 때만, 읽기만): 기본 브랜치 보호, squash, 합친 뒤 브랜치 삭제,
   파이프라인 성공·스레드 해결(GitLab), 대화 해결·필수 승인(GitHub).
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import platform
import shutil
import subprocess
import tarfile
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import quote

from . import forge

BIN_DIR = Path.home() / ".local" / "bin"

INSTALL_HINT = {
    "glab": {
        "Darwin": "brew install glab",
        "Linux": "https://gitlab.com/gitlab-org/cli#installation (apt/dnf/snap), 또는 `ws forge --setup --install`",
        "Windows": "winget install glab.glab",
    },
    "gh": {
        "Darwin": "brew install gh",
        "Linux": "https://github.com/cli/cli/blob/trunk/docs/install_linux.md, 또는 `ws forge --setup --install`",
        "Windows": "winget install --id GitHub.cli",
    },
}


def _arch() -> str:
    m = platform.machine().lower()
    return "arm64" if m in ("arm64", "aarch64") else "amd64"


def _fetch(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "collab-ws"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # 공식 릴리스 주소만
        return r.read()


def release(cli: str) -> dict:
    """공식 릴리스의 최신 버전과 내려받을 파일."""
    osname = platform.system()
    if cli == "glab":
        meta = json.loads(_fetch("https://gitlab.com/api/v4/projects/gitlab-org%2Fcli/releases/permalink/latest"))
        v = meta["tag_name"].lstrip("v")
        os_ = {"Darwin": "darwin", "Linux": "linux"}[osname]
        asset = f"glab_{v}_{os_}_{_arch()}.tar.gz"
        base = f"https://gitlab.com/gitlab-org/cli/-/releases/v{v}/downloads"
        return {"version": v, "asset": asset, "url": f"{base}/{asset}", "sums": f"{base}/checksums.txt",
                "member": "bin/glab"}
    meta = json.loads(_fetch("https://api.github.com/repos/cli/cli/releases/latest"))
    v = meta["tag_name"].lstrip("v")
    if osname == "Darwin":
        stem, ext = f"gh_{v}_macOS_{_arch()}", "zip"
    else:
        stem, ext = f"gh_{v}_linux_{_arch()}", "tar.gz"
    base = f"https://github.com/cli/cli/releases/download/v{v}"
    return {"version": v, "asset": f"{stem}.{ext}", "url": f"{base}/{stem}.{ext}",
            "sums": f"{base}/gh_{v}_checksums.txt", "member": f"{stem}/bin/gh"}


def install(cli: str) -> Path:
    """공식 릴리스를 받아 체크섬을 맞춰 보고 ~/.local/bin/<cli> 에 둔다."""
    if platform.system() not in ("Darwin", "Linux"):
        raise RuntimeError(f"이 OS 에서는 직접 설치하세요: {INSTALL_HINT[cli].get(platform.system(), '')}")
    rel = release(cli)
    data = _fetch(rel["url"], timeout=300)
    sums = _fetch(rel["sums"]).decode()
    want = next((line.split()[0] for line in sums.splitlines() if line.endswith(rel["asset"])), "")
    got = hashlib.sha256(data).hexdigest()
    if not want or want != got:
        raise RuntimeError(f"체크섬이 맞지 않습니다: {rel['asset']} (기대 {want or '없음'}, 실제 {got})")
    if rel["asset"].endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            body = z.read(rel["member"])
    else:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
            f = t.extractfile(rel["member"])
            if f is None:
                raise RuntimeError(f"압축 안에 {rel['member']} 가 없습니다")
            body = f.read()
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    dest = BIN_DIR / cli
    tmp = dest.with_suffix(".tmp")
    tmp.write_bytes(body)
    tmp.chmod(0o755)
    tmp.replace(dest)
    return dest


def find_cli(cli: str) -> str:
    return shutil.which(cli) or (str(BIN_DIR / cli) if (BIN_DIR / cli).exists() else "")


def login_cmd(cli: str, host: str) -> str:
    if cli == "gh":
        return "gh auth login" if host in ("", "github.com") else f"gh auth login --hostname {host}"
    return "glab auth login" if host in ("", "gitlab.com") else f"glab auth login --hostname {host}"


def logged_in(path: str, host: str) -> bool:
    try:
        return subprocess.run([path, "auth", "status", "--hostname", host], capture_output=True, text=True,
                              timeout=15, check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _api(path: str, kind: str, host: str, endpoint: str) -> tuple[int, dict]:
    args = [path, "api", endpoint]
    if kind == "github" and host not in ("", "github.com"):
        args += ["--hostname", host]
    env = os.environ | ({"GITLAB_HOST": host} if kind == "gitlab" else {})
    p = subprocess.run(args, capture_output=True, text=True, timeout=20, check=False, env=env)
    try:
        return p.returncode, json.loads(p.stdout or "{}")
    except json.JSONDecodeError:
        return p.returncode, {}


def repo_settings(path: str, info: dict) -> list[dict]:
    """저장소 설정을 읽어 권장값과 비교한다. 읽기만 한다."""
    kind, host, web, default = info["kind"], info["host"], info["web"], info["default_branch"]
    slug = web.split(f"{host}/", 1)[-1] if web else ""
    out: list[dict] = []

    def item(name: str, ok: bool | None, now: str = "") -> None:
        out.append({"item": name, "ok": ok, "now": now})

    if kind == "gitlab":
        code, p = _api(path, kind, host, f"projects/{quote(slug, safe='')}")
        if code != 0:
            return [{"item": "저장소 정보 읽기", "ok": None, "now": "권한 없음 또는 실패"}]
        item("파이프라인 성공해야 합침", bool(p.get("only_allow_merge_if_pipeline_succeeds")))
        item("스레드 모두 해결해야 합침", bool(p.get("only_allow_merge_if_all_discussions_are_resolved")))
        item("합친 뒤 소스 브랜치 삭제", bool(p.get("remove_source_branch_after_merge")))
        sq = p.get("squash_option", "")
        item("squash 기본", sq in ("default_on", "always"), sq)
        code, b = _api(path, kind, host, f"projects/{quote(slug, safe='')}/protected_branches/{quote(default)}")
        if code != 0:
            item(f"{default} 보호", False, "보호 안 됨")
        else:
            push = [a.get("access_level") for a in b.get("push_access_levels", [])]
            item(f"{default} 보호 (push 금지)", push == [0] or push == [], f"push 수준 {push}")
    elif kind == "github":
        code, p = _api(path, kind, host, f"repos/{slug}")
        if code != 0:
            return [{"item": "저장소 정보 읽기", "ok": None, "now": "권한 없음 또는 실패"}]
        item("squash 합치기 허용", bool(p.get("allow_squash_merge")))
        item("merge commit 끔 (squash 만)", not p.get("allow_merge_commit", True))
        item("합친 뒤 head 브랜치 자동 삭제", bool(p.get("delete_branch_on_merge")))
        code, b = _api(path, kind, host, f"repos/{slug}/branches/{default}/protection")
        if code != 0:
            item(f"{default} 보호", False, "보호 안 됨 또는 읽을 권한 없음")
        else:
            rv = b.get("required_pull_request_reviews") or {}
            item(f"{default}: PR 필수·승인 수", bool(rv), f"승인 {rv.get('required_approving_review_count', 0)}명")
            item(f"{default}: 대화 해결 필수", bool((b.get("required_conversation_resolution") or {}).get("enabled")))
            item(f"{default}: 상태 검사 필수", bool(b.get("required_status_checks")))
            item(f"{default}: force push 막음", not (b.get("allow_force_pushes") or {}).get("enabled", False))
    return out


TEMPLATE_SOURCE = {"code": "review_request.md", "design": "review_design.md", "doc": "review_doc.md"}


def templates(repo: Path, info: dict, work: str | None) -> list[dict]:
    """워크스페이스 저장소는 세 종류 모두, 모듈은 그 모듈의 업무 종류 하나."""
    by_work = info.get("templates") or {}
    want = by_work.items() if work is None else [(work, by_work.get(work, ""))]
    return [{"path": p, "ok": (repo / p).exists(), "source": TEMPLATE_SOURCE.get(w, "")} for w, p in want if p]


def run(ws, names: list[str], as_json: bool, data: dict, do_install: bool = False) -> int:
    ws_host = data.get("workspace", {}).get("host", "")
    mods = data.get("modules", {})
    targets = []
    if (ws.root / ".git").exists() and (not names or "workspace" in names):
        targets.append(("(workspace)", ws.root, "main", ws_host, None))
    for m in ws.modules:
        if (m.path / ".git").exists() and (not names or m.name in names):
            targets.append((m.name, m.path, m.branch, mods.get(m.name, {}).get("host", ws_host), m.work or "code"))

    result: dict = {"tools": {}, "repos": {}}
    for name, path, default, override, work in targets:
        info = forge.describe(path, default, override, check_cli=False)
        cli, host = info.get("cli", ""), info.get("host", "")
        entry = {"kind": info["kind"], "host": host, "cli": cli, "templates": templates(path, info, work)}
        if cli:
            key = f"{cli}@{host}"
            if key not in result["tools"]:
                tool = {"cli": cli, "host": host, "path": find_cli(cli), "installed_now": False, "error": ""}
                if not tool["path"] and do_install:
                    try:
                        tool["path"] = str(install(cli))
                        tool["installed_now"] = True
                    except Exception as e:  # noqa: BLE001 (설치 실패는 안내로 돌린다)
                        tool["error"] = str(e)
                tool["install_hint"] = INSTALL_HINT[cli].get(platform.system(), "")
                tool["on_path"] = bool(shutil.which(cli))
                tool["logged_in"] = bool(tool["path"]) and logged_in(tool["path"], host)
                tool["login"] = login_cmd(cli, host)
                result["tools"][key] = tool
            tool = result["tools"][key]
            entry["settings"] = repo_settings(tool["path"], info) if tool["logged_in"] else []
        result["repos"][name] = entry

    ready = all(t["path"] and t["logged_in"] for t in result["tools"].values())
    result["ready"] = ready
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if ready else 1

    mark = {True: "✓", False: "✗", None: "?"}
    print("## 리뷰 요청 도구")
    for t in result["tools"].values():
        if not t["path"]:
            print(f"✗ {t['cli']} 없음 ({t['host']}) — 설치: {t['install_hint']}")
            if t["error"]:
                print(f"  설치 실패: {t['error']}")
            continue
        extra = " (방금 설치)" if t["installed_now"] else ""
        print(f"✓ {t['cli']} {t['path']}{extra}")
        if not t["on_path"]:
            print(f"  ! {BIN_DIR} 가 PATH 에 없습니다. 셸 설정에 `export PATH=\"{BIN_DIR}:$PATH\"` 를 넣으세요.")
        if t["logged_in"]:
            print(f"✓ {t['host']} 로그인됨")
        else:
            print(f"✗ {t['host']} 로그인 안 됨 — 직접 실행: {t['login']}")
    for name, e in result["repos"].items():
        print(f"\n## {name}  {e['kind']} · {e['host'] or '(원격 없음)'}")
        for tp in e["templates"]:
            hint = f"  (키트 `$(ws templates)/{tp['source']}` 를 복사해 그 저장소 MR 로)" if not tp["ok"] else ""
            print(f"{mark[tp['ok']]} 템플릿 {tp['path']}{hint}")
        for s in e.get("settings", []):
            now = f" ({s['now']})" if s["now"] else ""
            print(f"{mark[s['ok']]} {s['item']}{now}")
        if e["cli"] and not e.get("settings"):
            print("? 저장소 설정은 로그인 뒤 다시 확인합니다")
    unmet = any(x["ok"] is False for e in result["repos"].values() for x in e["templates"] + e.get("settings", []))
    if not ready:
        print("\n도구 준비가 남았습니다. 위 ✗ 를 처리한 뒤 다시 `ws forge --setup`.")
    elif unmet:
        print("\n도구는 준비됐습니다. 템플릿 ✗ 는 그 저장소 MR 로, 설정 ✗ 는 저장소 관리자가 처리합니다"
              " (`ws forge` 의 settings 안내).")
    else:
        print("\n모두 준비됐습니다.")
    return 0 if ready else 1
