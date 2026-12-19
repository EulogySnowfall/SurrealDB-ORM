"""#725: every SurrealDB image the repository starts follows the pin in ``.surrealdb-version``.

CI reads the pin file, while local runs, the notebooks and ``make db-up`` start the images named in
``devops/docker-compose.yml``. A pin moved without the compose file (or the other way round) tests one
server in CI and another locally, with no error on either side. The version monitor rewrites both files
in the same commit, so this check holds for its pin PRs too.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PIN_FILE = ROOT / ".surrealdb-version"
COMPOSE_FILE = ROOT / "devops" / "docker-compose.yml"

#: An ``image:`` line naming the official SurrealDB image, with its tag.
_IMAGE_RE = re.compile(r"^\s*image:\s*surrealdb/surrealdb:(?P<tag>\S+)\s*$", re.MULTILINE)


def _pin() -> str:
    return PIN_FILE.read_text(encoding="utf-8").strip()


class TestI725ComposeFollowsThePin:
    """The compose services run the pinned server, all of them."""

    def test_pin_is_a_plain_version(self) -> None:
        assert re.fullmatch(r"\d+\.\d+\.\d+", _pin()), _pin()

    def test_compose_names_surrealdb_images(self) -> None:
        # Main instance plus the three cluster nodes.
        assert len(_IMAGE_RE.findall(COMPOSE_FILE.read_text(encoding="utf-8"))) == 4

    def test_every_compose_image_is_the_pin(self) -> None:
        tags = [m.group("tag") for m in _IMAGE_RE.finditer(COMPOSE_FILE.read_text(encoding="utf-8"))]
        assert [t for t in tags if t != f"v{_pin()}"] == [], (tags, _pin())
