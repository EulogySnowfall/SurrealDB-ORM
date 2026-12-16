"""Guards for the supported Python range (#235).

The unit-test matrix of ``.github/workflows/ci.yml`` is the one place that says
which CPython minors the project is tested on. These tests keep every other
statement of that range in step with it, and check that the lock file can
actually be installed on each of those Pythons:

* the ``Programming Language :: Python :: 3.X`` classifiers of both
  ``pyproject.toml`` files (the package and the bundled SDK) list exactly the
  tested minors;
* ``uv.lock`` provides a wheel for every package ``uv sync --frozen`` installs.
  A package locked before its maintainers published wheels for a new CPython
  minor is built from source there: a Rust toolchain for ``pydantic-core`` and
  ``cbor2``, a C compiler for ``librt``. The CI job then fails, or tests a
  locally compiled build that no user installs. The fix is a targeted
  ``uv lock --upgrade-package``, never a blanket upgrade;
* the lint targets (ruff ``target-version``, mypy ``python_version``) and the
  oldest tested Python follow the ``requires-python`` floor, not the newest
  release;
* the ``make test-all-python`` helper runs every tested minor;
* the ``**Requirements:**`` line of ``README.md`` states the same tested range
  ("tested on 3.X \u2013 3.Y") as the matrix.
"""

from __future__ import annotations

import re
import tomllib
from collections import defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pytest
from packaging.markers import Marker
from packaging.tags import Tag, compatible_tags, cpython_tags
from packaging.utils import parse_wheel_filename

yaml = pytest.importorskip("yaml", reason="pyyaml required to read the CI workflow")

ROOT = Path(__file__).resolve().parent.parent
CI_WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
LOCK_FILE = ROOT / "uv.lock"
MAKEFILE = ROOT / "Makefile"
README = ROOT / "README.md"
PYPROJECTS = (ROOT / "pyproject.toml", ROOT / "src" / "surreal_sdk" / "pyproject.toml")

# Packages allowed to build from source on a tested Python. PyYAML (dev group,
# used to read the workflows in tests) publishes no wheel for every new CPython
# minor; its sdist falls back to the pure-Python implementation when the
# libyaml extension cannot be built, so no toolchain is required.
SOURCE_BUILD_ALLOWED = frozenset({"pyyaml"})

# Linux x86_64. The manylinux check is deliberately capped at glibc 2.35
# (Ubuntu 22.04), older than the ubuntu-latest runners, so a wheel that only
# newer distributions can install does not count: users on 22.04-era systems
# would build that package from source. Do not raise it to match the runners.
_GLIBC_MAX_MINOR = 35
LINUX_PLATFORMS = [
    *(f"manylinux_2_{minor}_x86_64" for minor in range(_GLIBC_MAX_MINOR, 4, -1)),
    "manylinux2014_x86_64",
    "manylinux2010_x86_64",
    "manylinux1_x86_64",
    "linux_x86_64",
]

# Packages the walk below must reach, or it is not reading the lock correctly.
_EXPECTED_INSTALLED = frozenset({"aiohttp", "cbor2", "httpx", "pydantic", "pydantic-core", "mypy", "pytest"})


def _ci_unit_matrix() -> list[Any]:
    """The ``python-version`` entries of the ``test-unit`` job, as YAML parsed them."""
    workflow: dict[str, Any] = yaml.safe_load(CI_WORKFLOW.read_text(encoding="utf-8"))
    return list(workflow["jobs"]["test-unit"]["strategy"]["matrix"]["python-version"])


def _minor(version: str) -> int:
    major, minor = version.split(".")
    assert major == "3", f"unexpected Python version {version!r}"
    return int(minor)


TESTED_PYTHONS = [str(v) for v in _ci_unit_matrix()]


def _ci_tested_range() -> tuple[str, str]:
    """Oldest and newest Python of the CI unit matrix."""
    return min(TESTED_PYTHONS, key=_minor), max(TESTED_PYTHONS, key=_minor)


# "tested on 3.12 \u2013 3.15", with an en dash (as written today) or a hyphen.
_README_TESTED_RANGE = re.compile(r"\btested on (3\.\d+)\s*[\u2013-]\s*(3\.\d+)\b")


def _readme_tested_range(text: str) -> tuple[str, str]:
    """The tested range stated by the single ``**Requirements:**`` line of *text*."""
    lines = [line for line in text.splitlines() if line.startswith("**Requirements:**")]
    assert len(lines) == 1, f"expected one '**Requirements:**' line in README.md, found {len(lines)}"
    match = _README_TESTED_RANGE.search(lines[0])
    assert match, f"no 'tested on 3.X \u2013 3.Y' range in the README Requirements line: {lines[0]!r}"
    return match.group(1), match.group(2)


def _check_readme_range(text: str) -> None:
    """Fail unless the ``**Requirements:**`` line of *text* states the CI unit matrix range."""
    stated = _readme_tested_range(text)
    assert stated == _ci_tested_range(), (
        f"README.md says 'tested on {stated[0]} \u2013 {stated[1]}' but the ci.yml test-unit matrix "
        f"runs {TESTED_PYTHONS}; update the **Requirements:** line"
    )


def _pyproject(path: Path) -> dict[str, Any]:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _requires_python_floor() -> str:
    spec = _pyproject(PYPROJECTS[0])["project"]["requires-python"]
    match = re.fullmatch(r">=\s*(3\.\d+)", spec)
    assert match, f"requires-python {spec!r} is not a plain '>=3.X' floor"
    return match.group(1)


# --------------------------------------------------------------------------- uv.lock walk


def _marker_environment(version: str) -> dict[str, str]:
    """PEP 508 environment of CPython *version* on Linux x86_64."""
    return {
        "implementation_name": "cpython",
        "implementation_version": f"{version}.0",
        "os_name": "posix",
        "platform_machine": "x86_64",
        "platform_python_implementation": "CPython",
        "platform_release": "",
        "platform_system": "Linux",
        "platform_version": "",
        "python_full_version": f"{version}.0",
        "python_version": version,
        "sys_platform": "linux",
        "extra": "",
    }


def _applies(marker: str | None, env: dict[str, str]) -> bool:
    return marker is None or Marker(marker).evaluate(env)


def _installed_by_sync(version: str) -> list[dict[str, Any]]:
    """The locked packages ``uv sync --frozen`` installs on CPython *version*.

    That is the project's dependencies plus the default ``dev`` group, followed
    transitively, with every marker evaluated for Linux x86_64. The project
    itself (an editable source) is not included.
    """
    env = _marker_environment(version)
    packages: list[dict[str, Any]] = tomllib.loads(LOCK_FILE.read_text(encoding="utf-8"))["package"]
    by_name: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for package in packages:
        by_name[package["name"]].append(package)
    root = next(p for p in packages if p.get("source", {}).get("editable") == ".")

    def resolve(dep: dict[str, Any]) -> dict[str, Any]:
        candidates = by_name[dep["name"]]
        if "version" in dep:
            candidates = [p for p in candidates if p["version"] == dep["version"]]
        if len(candidates) > 1:
            candidates = [p for p in candidates if any(_applies(m, env) for m in p.get("resolution-markers", []))]
        assert len(candidates) == 1, f"cannot pick one locked {dep['name']!r} for Python {version}: {candidates}"
        return candidates[0]

    found: dict[tuple[str, str], dict[str, Any]] = {}
    extras_seen: set[tuple[str, str, str]] = set()
    pending: list[dict[str, Any]] = [*root.get("dependencies", []), *root.get("dev-dependencies", {}).get("dev", [])]
    while pending:
        dep = pending.pop()
        if not _applies(dep.get("marker"), env):
            continue
        package = resolve(dep)
        key = (package["name"], package["version"])
        if key not in found:
            found[key] = package
            pending.extend(package.get("dependencies", []))
        for extra in dep.get("extra", []):
            if (*key, extra) not in extras_seen:
                extras_seen.add((*key, extra))
                pending.extend(package.get("optional-dependencies", {}).get(extra, []))
    return list(found.values())


def _supported_tags(version: str) -> set[Tag]:
    """Wheel tags CPython *version* accepts on Linux x86_64 (including abi3 and pure wheels)."""
    python_version = (3, _minor(version))
    interpreter = f"cp3{python_version[1]}"
    return {
        *cpython_tags(python_version, abis=[interpreter], platforms=LINUX_PLATFORMS),
        *compatible_tags(python_version, interpreter, LINUX_PLATFORMS),
    }


def _has_wheel_for(package: dict[str, Any], supported: set[Tag]) -> bool:
    for wheel in package.get("wheels", []):
        filename = wheel.get("filename") or unquote(wheel["url"].rsplit("/", 1)[-1])
        if parse_wheel_filename(filename)[3] & supported:
            return True
    return False


# --------------------------------------------------------------------------- tests


class TestCIUnitMatrix:
    """The matrix itself: well-formed, starting at the floor, no gap."""

    def test_entries_are_quoted_strings(self) -> None:
        # Unquoted, YAML reads 3.20 as the float 3.2 and setup-python installs the wrong Python.
        entries = _ci_unit_matrix()
        assert all(isinstance(v, str) for v in entries), f"quote every python-version entry: {entries!r}"

    def test_starts_at_requires_python_floor(self) -> None:
        assert min(TESTED_PYTHONS, key=_minor) == _requires_python_floor()

    def test_has_no_gap(self) -> None:
        minors = sorted(_minor(v) for v in TESTED_PYTHONS)
        assert minors == list(range(minors[0], minors[-1] + 1)), f"untested minor inside {TESTED_PYTHONS}"


class TestClassifiers:
    """PyPI classifiers advertise exactly the Pythons CI tests."""

    @pytest.mark.parametrize("pyproject", PYPROJECTS, ids=lambda p: str(p.relative_to(ROOT)))
    def test_python_classifiers_match_ci_matrix(self, pyproject: Path) -> None:
        classifiers = _pyproject(pyproject)["project"]["classifiers"]
        advertised = {m.group(1) for c in classifiers if (m := re.fullmatch(r"Programming Language :: Python :: (3\.\d+)", c))}
        assert advertised == set(TESTED_PYTHONS)

    @pytest.mark.parametrize("pyproject", PYPROJECTS, ids=lambda p: str(p.relative_to(ROOT)))
    def test_requires_python_is_shared(self, pyproject: Path) -> None:
        assert _pyproject(pyproject)["project"]["requires-python"] == f">={_requires_python_floor()}"


class TestLintTargetsFloor:
    """Lint targets the oldest supported Python, so newer syntax is caught."""

    def test_ruff_target_version(self) -> None:
        target = _pyproject(PYPROJECTS[0])["tool"]["ruff"]["target-version"]
        assert target == "py" + _requires_python_floor().replace(".", "")

    def test_mypy_python_version(self) -> None:
        assert _pyproject(PYPROJECTS[0])["tool"]["mypy"]["python_version"] == _requires_python_floor()


class TestLockInstallsFromWheels:
    """``uv sync --frozen`` on each tested Python needs no compiler."""

    @pytest.mark.parametrize("version", TESTED_PYTHONS)
    def test_walk_reaches_the_dependencies(self, version: str) -> None:
        installed = {p["name"] for p in _installed_by_sync(version)}
        assert installed >= _EXPECTED_INSTALLED, f"missing: {sorted(_EXPECTED_INSTALLED - installed)}"

    @pytest.mark.parametrize("version", TESTED_PYTHONS)
    def test_every_package_has_a_wheel(self, version: str) -> None:
        supported = _supported_tags(version)
        source_builds = sorted(
            f"{p['name']}=={p['version']}"
            for p in _installed_by_sync(version)
            if p["name"] not in SOURCE_BUILD_ALLOWED and not _has_wheel_for(p, supported)
        )
        assert not source_builds, (
            f"uv.lock has no CPython {version} wheel for {source_builds}; refresh just these with "
            "`uv lock --upgrade-package <name>` once upstream publishes wheels. A pure-Python package "
            "shipped only as an sdist (no wheel on any tested Python, no compiler needed) belongs in "
            "SOURCE_BUILD_ALLOWED instead"
        )


class TestReadme:
    """The README Requirements line states the range CI tests."""

    def test_requirements_range_matches_ci_matrix(self) -> None:
        _check_readme_range(README.read_text(encoding="utf-8"))

    @pytest.mark.parametrize("dash", ["\u2013", "-"], ids=["en-dash", "hyphen"])
    def test_parser_accepts_en_dash_and_hyphen(self, dash: str) -> None:
        text = f"# Title\n\n**Requirements:** Python 3.12+ (tested on 3.12 {dash} 3.15) | SurrealDB 3.3.x\n"
        assert _readme_tested_range(text) == ("3.12", "3.15")

    def test_lagging_readme_is_reported(self) -> None:
        oldest, newest = _ci_tested_range()
        lagging = f"**Requirements:** Python {oldest}+ (tested on {oldest} \u2013 3.{_minor(newest) - 1})\n"
        assert _readme_tested_range(lagging) != _ci_tested_range()
        stated = f"tested on {oldest} \u2013 3.{_minor(newest) - 1}"
        with pytest.raises(AssertionError, match=r"update the \*\*Requirements") as excinfo:
            _check_readme_range(lagging)
        message = str(excinfo.value)
        assert stated in message
        assert str(TESTED_PYTHONS) in message

    @pytest.mark.parametrize(
        "text",
        [
            "Python 3.12+ (tested on 3.12 \u2013 3.15)\n",
            "**Requirements:** Python 3.12+\n",
            "**Requirements:** (tested on 3.12 \u2013 3.15)\n**Requirements:** (tested on 3.12 \u2013 3.15)\n",
        ],
        ids=["no-line", "no-range", "two-lines"],
    )
    def test_parser_fails_without_a_single_range(self, text: str) -> None:
        with pytest.raises(AssertionError):
            _readme_tested_range(text)


class TestMakefile:
    """``make test-all-python`` runs the unit suite on every tested Python."""

    def test_test_all_python_covers_ci_matrix(self) -> None:
        text = MAKEFILE.read_text(encoding="utf-8")
        recipe = re.search(r"^test-all-python:.*?\n((?:\t.*\n)+)", text, re.MULTILINE)
        assert recipe, "test-all-python target not found"
        assert set(re.findall(r"--python (3\.\d+)", recipe.group(1))) == set(TESTED_PYTHONS)
