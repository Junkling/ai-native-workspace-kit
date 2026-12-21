"""패키지 버전과 플러그인 버전이 같아야 한다.

플러그인 버전(plugin.json)을 올리지 않으면 `claude plugin update` 가 새 스킬을 받지 않는다.
"""

import json
from pathlib import Path

from collab_ws import __version__

ROOT = Path(__file__).resolve().parents[1]


def test_plugin_version_matches_package():
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert plugin["version"] == __version__
