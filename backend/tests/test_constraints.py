"""backend/constraints.txt pins what CI and the PC install. A dependency added to pyproject.toml without a pin would drift."""
import tomllib
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[1]


def test_every_dependency_is_pinned_inside_its_own_range():
    p = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    pins = {canonicalize_name(r.name): r for line in (ROOT / "constraints.txt").read_text(encoding="utf-8").splitlines()
            if line[:1].isalnum() for r in [Requirement(line)]}
    assert all(len(list(r.specifier)) == 1 and next(iter(r.specifier)).operator == "==" for r in pins.values())
    for text in [*p["dependencies"], *(x for extra in ("dev", "tws") for x in p["optional-dependencies"][extra])]:
        want = Requirement(text)
        pin = pins.get(canonicalize_name(want.name))
        assert pin, f"{want.name} has no pin: run the command at the top of constraints.txt"
        assert want.specifier.contains(next(iter(pin.specifier)).version), text


def test_ci_installs_the_pinned_versions():
    ci = (ROOT.parent / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "-c constraints.txt" in ci
