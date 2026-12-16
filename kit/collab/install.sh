#!/bin/sh
# 각자 로컬 Claude Code 에 collab 플러그인을 설치한다 (사용자 범위: 어느 폴더에서든 켜짐).
#   sh install.sh <마켓플레이스 위치>
#   위치: GitLab/GitHub 저장소 URL, GitHub 줄임(owner/repo), 또는 로컬 경로
# 예) sh kit/collab/install.sh https://gitlab.example.com/group/workspace.git
#     sh kit/collab/install.sh https://github.com/org/workspace
#     sh kit/collab/install.sh org/workspace
#     sh kit/collab/install.sh "$PWD"
set -eu
src="${1:?마켓플레이스 위치(저장소 URL, owner/repo, 또는 경로)를 주세요}"
command -v claude >/dev/null || { echo "claude CLI 가 없습니다: https://code.claude.com 에서 설치"; exit 1; }
command -v python3 >/dev/null || { echo "python3(3.11+) 가 필요합니다"; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || { echo "python3 3.11 이상이 필요합니다"; exit 1; }
case "$src" in
  https://github.com/*|https://gitlab.com/*|git@*|ssh://*) ;;
  http*://*)
    # 자체 호스팅(사내 GitLab, GitHub Enterprise)은 .git 으로 끝나야 git 저장소로 인식된다
    case "$src" in *.git|*.git#*) ;; *) src="$src.git"; echo "자체 호스팅 주소에 .git 을 붙였습니다: $src";; esac;;
esac
claude plugin marketplace add "$src" --scope user || echo "(이미 등록돼 있으면 무시)"
claude plugin install collab@workspace-kit --scope user
echo "완료. 새 Claude Code 세션에서 /collab:sync, /collab:start, /collab:mr 을 쓸 수 있습니다."
echo "리뷰 요청을 Claude 가 만들게 하려면 호스트 CLI 로그인: GitLab 은 glab auth login, GitHub 는 gh auth login"
