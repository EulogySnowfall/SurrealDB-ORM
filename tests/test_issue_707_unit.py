"""No workflow on ``main`` acts on the ended ``v2`` line (#707).

The ``v2`` line (0.21.x, SurrealDB 2.x) ended at 0.21.62. #703 / #704 stopped
the Dependabot updates and security syncs aimed at it, but the SurrealDB 2.X
version monitor (``surrealdb-v2-security.yml``) still ran every day from
``main``: on a new 2.x release it opened a pin PR on ``v2`` and armed
auto-merge, and on a security release it also committed a ``chore(release):
bump version to 0.21.x`` that ``tag-release.yml`` publishes. It is removed.

The guard below reads every workflow under ``.github/workflows/`` and refuses
anything that would let a workflow work on ``v2`` again: a ``v2`` ref anywhere
in the YAML (``ref:`` of a checkout, ``base:`` of a PR action, a matrix entry,
a branch filter), and in the scripts a PR, dispatch or git command aimed at
``v2``. What legitimately stays is untouched: the CI branch guard that
*refuses* ``v2`` branches as a head into ``main``, and comments explaining the
line's history.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

yaml = pytest.importorskip("yaml", reason="pyyaml required for workflow lint tests")

WORKFLOW_DIR = Path(__file__).resolve().parent.parent / ".github" / "workflows"

# A `v2` that is a whole token: not `v2-...`, `v2/...`, `v2.7.0`, `surrealdb-v2`.
_V2 = r"(?<![\w./-])v2(?![\w./-])"

# A YAML scalar that names the v2 branch on its own.
_V2_REF_VALUES = {"v2", "refs/heads/v2", "origin/v2"}

# Commands in a `run:` script that would read or write the v2 branch.
_V2_COMMANDS = [
    re.compile(rf"--base[=\s]+[\"']?{_V2}"),  # gh pr create / gh pr list --base v2
    re.compile(rf"--ref[=\s]+[\"']?{_V2}"),  # gh workflow run --ref v2
    re.compile(rf"--branch[=\s]+[\"']?{_V2}"),  # git clone --branch v2
    re.compile(rf"\bgit\s+(?:checkout|switch|fetch|pull|push|worktree)\b[^\n]*{_V2}"),
    re.compile(r"(?<![\w./-])(?:origin|refs/heads)/v2(?![\w./-])"),
]


def _workflow_files() -> list[Path]:
    return sorted(WORKFLOW_DIR.glob("*.yml")) + sorted(WORKFLOW_DIR.glob("*.yaml"))


def _scalars(node: Any, path: str = "") -> list[tuple[str, str]]:
    """Every string scalar of a parsed workflow, with its key path."""
    if isinstance(node, dict):
        return [item for key, value in node.items() for item in _scalars(value, f"{path}/{key}")]
    if isinstance(node, list):
        return [item for index, value in enumerate(node) for item in _scalars(value, f"{path}/{index}")]
    if isinstance(node, str):
        return [(path, node)]
    return []


def _code_lines(script: str) -> list[str]:
    """The lines of a shell script that are not comments."""
    return [line for line in script.splitlines() if not line.lstrip().startswith("#")]


def _v2_targets(text: str) -> list[str]:
    """Return every place a workflow's text would act on the `v2` branch."""
    data: Any = yaml.safe_load(text) or {}
    offenders: list[str] = []
    for path, value in _scalars(data):
        if value.strip().strip("'\"") in _V2_REF_VALUES:
            offenders.append(f"{path}: {value!r}")
        if not path.endswith("/run"):
            continue
        for line in _code_lines(value):
            if any(pattern.search(line) for pattern in _V2_COMMANDS):
                offenders.append(f"{path}: {line.strip()!r}")
    return offenders


class TestNoWorkflowTargetsV2:
    def test_the_2x_monitor_is_gone(self) -> None:
        assert not (WORKFLOW_DIR / "surrealdb-v2-security.yml").exists()

    @pytest.mark.parametrize("workflow", _workflow_files(), ids=lambda path: path.name)
    def test_no_workflow_works_on_v2(self, workflow: Path) -> None:
        offenders = _v2_targets(workflow.read_text(encoding="utf-8"))
        assert not offenders, f"{workflow.name} still works on the ended v2 line (#707): " + "; ".join(offenders)

    def test_no_workflow_bumps_a_0_21_version(self) -> None:
        # The v2 line's last release is 0.21.62: nothing may compute or tag a 0.21.x.
        for workflow in _workflow_files():
            code = _code_lines(workflow.read_text(encoding="utf-8"))
            offenders = [line.strip() for line in code if "0.21." in line]
            assert not offenders, (workflow.name, offenders)

    def test_the_main_branch_guard_still_refuses_v2_heads(self) -> None:
        """The protection that legitimately names `v2` must stay: it blocks, it does not target."""
        data = yaml.safe_load((WORKFLOW_DIR / "ci.yml").read_text(encoding="utf-8"))
        step = data["jobs"]["branch-guard"]["steps"][0]
        cond = " ".join(str(step["if"]).split())
        assert "github.base_ref == 'main'" in cond
        assert "github.head_ref == 'v2'" in cond
        assert "startsWith(github.head_ref, 'v2/')" in cond
        assert "exit 1" in step["run"]
        assert not _v2_targets((WORKFLOW_DIR / "ci.yml").read_text(encoding="utf-8"))


class TestTheGuardDetectsV2Targets:
    """The detector itself, on the shapes the removed monitor used and on the ones that must pass."""

    @pytest.mark.parametrize(
        "text",
        [
            # The removed 2.X monitor's shapes.
            "jobs:\n  a:\n    steps:\n      - uses: actions/checkout@v7\n        with:\n          ref: v2\n",
            'jobs:\n  a:\n    steps:\n      - run: gh pr create --base v2 --title "x"\n',
            "jobs:\n  a:\n    steps:\n      - run: |\n          git fetch origin v2\n          git checkout -b chore/x origin/v2\n",
            # Other ways to reach it.
            "jobs:\n  a:\n    steps:\n      - uses: some/create-pull-request@v1\n        with:\n          base: 'v2'\n",
            "jobs:\n  a:\n    strategy:\n      matrix:\n        target: [v3, v2]\n",
            "on:\n  push:\n    branches: [main, v2]\n",
            "jobs:\n  a:\n    steps:\n      - run: gh workflow run x.yml --ref=v2\n",
            "jobs:\n  a:\n    steps:\n      - run: git push origin HEAD:refs/heads/v2\n",
        ],
    )
    def test_a_v2_target_is_flagged(self, text: str) -> None:
        assert _v2_targets(text), text

    @pytest.mark.parametrize(
        "text",
        [
            # The branch guard: it compares a head ref to v2 to refuse it.
            "jobs:\n  a:\n    steps:\n      - if: github.head_ref == 'v2' || startsWith(github.head_ref, 'v2/')\n"
            '        run: echo "Cannot merge v2- or v3-related branches into main."\n',
            # History in comments, and names that only contain `v2`.
            "jobs:\n  a:\n    steps:\n      - run: |\n          # a helper would be missing whenever the base is `v2`\n"
            "          gh pr create --base v3\n",
            "jobs:\n  a:\n    steps:\n      - run: gh pr create --base v3 --head chore/surrealdb-v2-x\n",
            "jobs:\n  a:\n    steps:\n      - uses: actions/checkout@v7\n        with:\n          ref: v3\n",
            "jobs:\n  a:\n    steps:\n      - uses: actions/upload-artifact@v2\n",
        ],
    )
    def test_what_legitimately_remains_is_not_flagged(self, text: str) -> None:
        assert not _v2_targets(text), _v2_targets(text)
