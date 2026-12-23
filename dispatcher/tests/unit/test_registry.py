"""Registry: loading, discovery and POLICY errors, catalog golden file, registry hash
(contract/docs/contract.md, skills/docs/skills.md, tests/docs/testing.md)."""

from __future__ import annotations

from pathlib import Path

import pytest

from contract.policy import SkillPolicy
from dispatcher.models import RegistryError
from dispatcher.planning.plan import MAX_WATCH_CLASSES
from dispatcher.planning.schema import plan_tool_schema
from dispatcher.prompts import system_text
from dispatcher.registry import Registry, registry_hash
from dispatcher.tests.helpers import BUILTIN_SKILLS_DIR
from tests.helpers import REPO_ROOT

SKILLS_DIR = BUILTIN_SKILLS_DIR
GOLDEN_CATALOG = REPO_ROOT / "dispatcher" / "tests" / "golden" / "catalog.txt"
SKILL_MODULES = "dispatcher.tests.helpers.skill_modules"
GOOD_ENTRY = f"{SKILL_MODULES}.good"

GOOD_PARAMS = """[params.speed]
type = "number"
min = 1
max = 5
default = 2
unit = "m/s"
description = "How fast."
"""

GOOD_BODY = "## Use when\nNever.\n\n## Requires\nNone.\n\n## Effect\nNone.\n\n## Limits\nNone.\n"


def write_skill(
    root: Path,
    folder: str,
    meta: str,
    *,
    name: str | None = None,
    entrypoint: str = GOOD_ENTRY,
    body: str = GOOD_BODY,
) -> Path:
    """Write ``root/folder/SKILL.md`` (name, description, ``body``) and ``root/folder/skill.toml`` (entrypoint, then
    ``meta``); return the skill.toml path."""
    d = root / folder
    d.mkdir(parents=True, exist_ok=True)
    doc = f"---\nname: {name if name is not None else folder}\ndescription: A demo skill.\n---\n\n{body}"
    (d / "SKILL.md").write_text(doc, encoding="utf-8")
    path = d / "skill.toml"
    path.write_text(f'entrypoint = "{entrypoint}"\n{meta}', encoding="utf-8")
    return path


def assert_registry_error(root: Path, path: Path, match: str | None = None) -> None:
    with pytest.raises(RegistryError) as ei:
        Registry.load(root)
    assert str(path) in str(ei.value)
    if match:
        assert match in str(ei.value)


# --- the real skill set ------------------------------------------------------------


def test_loads_real_skills_sorted():
    reg = Registry.load(SKILLS_DIR)
    assert reg.names() == ["detect_object", "sit", "stand", "stretch", "turn", "wait", "walk"]
    walk = reg.get("walk")
    assert walk is not None and walk.entrypoint == "skills.walk"
    assert isinstance(walk.policy, SkillPolicy) and walk.policy.name == "walk"
    assert list(walk.params) == ["direction", "distance_m"]
    assert walk.params["direction"].required
    assert not walk.params["distance_m"].required and walk.params["distance_m"].default == 0.9
    sit = reg.get("sit")
    assert sit is not None and sit.params == {}
    assert reg.get("nope") is None


def test_catalog_matches_golden(update_golden):
    text = Registry.load(SKILLS_DIR).catalog_text()
    if update_golden:
        GOLDEN_CATALOG.write_text(text, encoding="utf-8")
    assert text == GOLDEN_CATALOG.read_text(encoding="utf-8")


def test_registry_hash_stable_and_horizon_sensitive():
    reg = Registry.load(SKILLS_DIR)
    cat = reg.catalog_text()
    skills = {"watched": reg.watched(), "wakeable": reg.wakeable()}

    def text(horizon):
        return system_text(horizon, MAX_WATCH_CLASSES, **skills)

    def schema(horizon):
        return plan_tool_schema(horizon, **skills)

    def h(horizon, sys=None):
        return registry_hash(sys or text(horizon), cat, schema(horizon))

    h1 = h(5)
    assert h1 == h(5)
    assert len(h1) == 16 and all(c in "0123456789abcdef" for c in h1)
    assert h1 != h(3)
    # the schema alone (maxItems) changes the hash
    assert h1 != registry_hash(text(5), cat, schema(3))
    assert h1 != h(5, sys="other")


# --- catalog rendering: every type phrase, then the body sections ----------------------


def test_catalog_rendering(tmp_path):
    write_skill(
        tmp_path,
        "demo",
        """[params.a]
type = "number"
min = 1
unit = "steps"
description = "A."

[params.b]
type = "number"
max = 2.5
description = "B."

[params.c]
type = "number"
description = "C."

[params.d]
type = "string"
default = "hi"
description = "D."

[params.e]
type = "enum"
values = ["x", "y"]
default = "y"
description = "E."

[params.f]
type = "number"
min = 0
max = 10
default = 3
description = "F."
""",
        body="## Use when\nAlways.\n\n## Requires\nStanding.\nNot sitting.\n\n## Effect\nNone.\n\n## Limits\nNone.\n",
    )
    assert Registry.load(tmp_path).catalog_text() == (
        "demo: A demo skill.\n"
        "  - a (required): number, at least 1 steps. A.\n"
        "  - b (required): number, at most 2.5. B.\n"
        "  - c (required): number. C.\n"
        "  - d (optional, default hi): text. D.\n"
        "  - e (optional, default y): one of x, y. E.\n"
        "  - f (optional, default 3): number from 0 to 10. F.\n"
        "  Use when: Always.\n"
        "  Requires: Standing.\n"
        "    Not sitting.\n"
        "  Effect: None.\n"
        "  Limits: None."
    )


def test_ignores_other_folders_and_files(tmp_path):
    write_skill(tmp_path, "demo", GOOD_PARAMS)
    (tmp_path / "notes").mkdir()
    (tmp_path / "README.md").write_text("x")
    (tmp_path / "SKILL.md").write_text("not a skill")
    assert Registry.load(tmp_path).names() == ["demo"]


# --- RegistryError cases -----------------------------------------------------------------


def test_zero_skills(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(RegistryError):
        Registry.load(tmp_path)


def test_missing_skills_dir(tmp_path):
    with pytest.raises(RegistryError):
        Registry.load(tmp_path / "absent")


def test_unknown_key(tmp_path):
    path = write_skill(tmp_path, "demo", 'color = "red"\n')
    assert_registry_error(tmp_path, path, "color")


def test_name_not_folder_name(tmp_path):
    path = write_skill(tmp_path, "demo", "", name="other")
    assert_registry_error(tmp_path, path.parent / "SKILL.md", "folder")


def test_entrypoint_not_importable(tmp_path):
    path = write_skill(tmp_path, "demo", "", entrypoint=f"{SKILL_MODULES}.does_not_exist")
    assert_registry_error(tmp_path, path, "importable")


def test_settings_module_not_importable(tmp_path):
    path = write_skill(tmp_path, "demo", "", entrypoint=f"{SKILL_MODULES}.no_settings")
    assert_registry_error(tmp_path, path, "settings module")


def test_module_without_policy(tmp_path):
    path = write_skill(tmp_path, "demo", "", entrypoint=f"{SKILL_MODULES}.no_policy")
    assert_registry_error(tmp_path, path, "POLICY")


def test_policy_not_a_skill_policy(tmp_path):
    path = write_skill(tmp_path, "demo", "", entrypoint=f"{SKILL_MODULES}.not_a_policy")
    assert_registry_error(tmp_path, path, "POLICY")


def test_policy_name_mismatch(tmp_path):
    path = write_skill(tmp_path, "demo", "", entrypoint=f"{SKILL_MODULES}.wrong_name")
    assert_registry_error(tmp_path, path.parent / "SKILL.md", "POLICY.name")


# --- capability declarations (contract/docs/contract.md) ------------------


def test_real_skills_declarations():
    reg = Registry.load(SKILLS_DIR)
    assert [n for n in reg.names() if reg[n].uses_vision] == ["detect_object", "wait"]
    assert [n for n in reg.names() if reg[n].moves] == ["sit", "stand", "stretch", "turn", "walk"]
    assert (reg.watched(), reg.wakeable()) == (["turn", "walk"], ["wait"])


def test_declarations_match_the_module(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    write_skill(a, "demo", "uses_vision = true\n", entrypoint=f"{SKILL_MODULES}.vision")
    write_skill(b, "demo", "moves = true\n" + GOOD_PARAMS, entrypoint=f"{SKILL_MODULES}.moving")
    looks, walks = Registry.load(a)["demo"], Registry.load(b)["demo"]
    assert (looks.uses_vision, looks.moves) == (True, False)
    assert (walks.uses_vision, walks.moves) == (False, True)


def test_vision_call_in_a_submodule_of_the_entry_package(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    write_skill(a, "demo", "uses_vision = true\n", entrypoint=f"{SKILL_MODULES}.vision_pkg")
    path = write_skill(b, "demo", "", entrypoint=f"{SKILL_MODULES}.vision_pkg")
    assert Registry.load(a)["demo"].uses_vision
    assert_registry_error(b, path, "uses_vision is false")


def test_vision_call_through_a_function_of_another_module(tmp_path):
    path = write_skill(tmp_path, "demo", "", entrypoint=f"{SKILL_MODULES}.vision_via")
    assert_registry_error(tmp_path, path, "uses_vision is false")


def test_uses_vision_without_vision_call(tmp_path):
    path = write_skill(tmp_path, "demo", "uses_vision = true\n")
    assert_registry_error(tmp_path, path, "does not call services.vision.client")


def test_vision_call_without_uses_vision(tmp_path):
    path = write_skill(tmp_path, "demo", "", entrypoint=f"{SKILL_MODULES}.vision")
    assert_registry_error(tmp_path, path, "uses_vision is false")


def test_motion_cost_without_moves(tmp_path):
    path = write_skill(tmp_path, "demo", GOOD_PARAMS, entrypoint=f"{SKILL_MODULES}.moving")
    assert_registry_error(tmp_path, path, "moves = true")
