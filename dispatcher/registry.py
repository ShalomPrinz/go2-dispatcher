"""Skill registry: discovery, entrypoint, POLICY and declaration checks, catalog rendering, registry hash
(contract/docs/contract.md, skills/docs/skills.md).

Parsing and validation of a skill's SKILL.md (frontmatter, body sections) and skill.toml live in
contract/manifest.py.
"""

from __future__ import annotations

import hashlib
import importlib
import inspect
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from contract.manifest import (
    METADATA_FILE,
    SKILL_FILE,
    Expectation,
    ParamSpec,
    Precondition,
    SkillFileError,
    SkillSection,
    parse_skill,
)
from contract.policy import SETTINGS_MODULE, MotionCost, SkillPolicy
from services.vision import client as vision_client

from .models import RegistryError

REGISTRY_HASH_LEN = 16


@dataclass(frozen=True)
class SkillDescriptor:
    name: str
    entrypoint: str
    description: str
    params: dict[str, ParamSpec]  # skill.toml order
    sections: tuple[SkillSection, ...]  # SKILL.md body, template order
    policy: SkillPolicy
    expect: Expectation | None = None  # goal verification; None: unverified (dispatcher/docs/loop-and-context.md)
    requires: Precondition | None = None  # checked before dispatch; None: no precondition
    uses_vision: bool = False  # a vision service client: the executor starts vision first
    moves: bool = False  # commands robot motion
    watched: bool = False  # the watch runs after its steps, which take stop_on
    wakeable: bool = False  # its steps take wake_on


# --- loading ---------------------------------------------------------------------


def _holds_vision(name: str, seen: set[str]) -> bool:
    """True iff module ``name`` holds the vision client module, or a function of a module that does, as a global."""
    module = sys.modules.get(name)
    if module is None or name in seen:
        return False
    seen.add(name)
    values = list(vars(module).values())
    return any(v is vision_client for v in values) or any(
        inspect.isfunction(v) and _holds_vision(v.__module__, seen) for v in values
    )


def _is_vision_call(value: object) -> bool:
    """True iff ``value`` is defined in a module that holds the vision client, directly or through a function."""
    return _holds_vision(getattr(value, "__module__", None) or "", set())


def _calls_vision(entrypoint: str) -> bool:
    """True iff the entry module or a loaded submodule of it holds a vision call, such as skills.runtime.detect."""
    prefix = entrypoint + "."
    mods = [m for n, m in list(sys.modules.items()) if n == entrypoint or n.startswith(prefix)]
    return any(_is_vision_call(v) for m in mods for v in vars(m).values())


def _load_skill(folder: Path) -> SkillDescriptor:
    try:
        fm = parse_skill(folder)
    except SkillFileError as e:  # same message; transports handle only RegistryError
        raise RegistryError(str(e)) from None
    name, entrypoint = fm.name, fm.entrypoint
    if name != folder.name:
        raise RegistryError(f"{folder / SKILL_FILE}: name '{name}' does not match folder name '{folder.name}'")
    path = folder / METADATA_FILE  # the checks below are of skill.toml's declarations

    try:
        importlib.import_module(entrypoint)
    except Exception as e:  # any import failure makes the skill unusable
        raise RegistryError(f"{path}: entrypoint '{entrypoint}' is not importable: {type(e).__name__}: {e}") from None
    settings = f"{entrypoint}.{SETTINGS_MODULE}"
    try:
        module = importlib.import_module(settings)
    except Exception as e:
        raise RegistryError(
            f"{path}: settings module '{settings}' is not importable: {type(e).__name__}: {e}"
        ) from None
    policy = getattr(module, "POLICY", None)
    if policy is None:
        raise RegistryError(f"{path}: module '{settings}' has no POLICY")
    if not isinstance(policy, SkillPolicy):
        raise RegistryError(f"{path}: {settings}.POLICY is not a SkillPolicy")
    if policy.name != name:
        raise RegistryError(f"{folder / SKILL_FILE}: POLICY.name '{policy.name}' does not match name '{name}'")

    uses_vision, moves = bool(fm.uses_vision), bool(fm.moves)
    calls_vision = _calls_vision(entrypoint)
    if uses_vision != calls_vision:
        found = "calls" if calls_vision else "does not call"
        raise RegistryError(
            f"{path}: uses_vision is {str(uses_vision).lower()} but '{entrypoint}' {found} {vision_client.__name__}"
        )
    if policy.cost != MotionCost() and not moves:  # a callable cost counts as motion
        raise RegistryError(f"{path}: {settings}.POLICY has a motion cost but the skill does not declare moves = true")

    return SkillDescriptor(
        name=name,
        entrypoint=entrypoint,
        description=fm.description.strip(),
        params=dict(fm.params),
        sections=fm.sections,
        policy=policy,
        expect=fm.expect,
        requires=fm.requires,
        uses_vision=uses_vision,
        moves=moves,
        watched=bool(fm.watched),
        wakeable=bool(fm.wakeable),
    )


# --- catalog ---------------------------------------------------------------------


def _fmt_num(v: float) -> str:
    return f"{v:g}"


def _type_phrase(spec: ParamSpec) -> str:
    if spec.type == "enum":
        return "one of " + ", ".join(spec.values or ())
    if spec.type == "string":
        return "text"
    word = spec.type  # number
    if spec.min is not None and spec.max is not None:
        phrase = f"{word} from {_fmt_num(spec.min)} to {_fmt_num(spec.max)}"
    elif spec.min is not None:
        phrase = f"{word}, at least {_fmt_num(spec.min)}"
    elif spec.max is not None:
        phrase = f"{word}, at most {_fmt_num(spec.max)}"
    else:
        phrase = word
    return f"{phrase} {spec.unit}" if spec.unit else phrase


def _fmt_default(spec: ParamSpec) -> str:
    return _fmt_num(spec.default) if spec.type == "number" else str(spec.default)


def _render_skill(d: SkillDescriptor) -> list[str]:
    lines = [f"{d.name}: {d.description}"]
    if not d.params:
        lines.append("  - no parameters")
    for pname, spec in d.params.items():
        req = "required" if spec.required else f"optional, default {_fmt_default(spec)}"
        lines.append(f"  - {pname} ({req}): {_type_phrase(spec)}. {spec.description}")
    for section in d.sections:  # continuation lines indented under the heading (dispatcher/docs/loop-and-context.md)
        lines.append(f"  {section.heading}: " + section.text.replace("\n", "\n    "))
    return lines


# --- registry --------------------------------------------------------------------


class Registry:
    def __init__(self, skills: dict[str, SkillDescriptor]):
        self._skills = dict(sorted(skills.items()))

    @classmethod
    def load(cls, skills_dir: Path) -> Registry:
        """Load every ``<skills_dir>/<name>/SKILL.md``; raises RegistryError."""
        skills_dir = Path(skills_dir)
        if not skills_dir.is_dir():
            raise RegistryError(f"{skills_dir}: skills directory not found")
        skills: dict[str, SkillDescriptor] = {}
        for folder in sorted(skills_dir.iterdir()):
            if not folder.is_dir() or not (folder / SKILL_FILE).is_file():
                continue
            desc = _load_skill(folder)  # name == folder name, so names are unique
            skills[desc.name] = desc
        if not skills:
            raise RegistryError(f"{skills_dir}: no skills found (no */{SKILL_FILE})")
        return cls(skills)

    def get(self, name: str) -> SkillDescriptor | None:
        return self._skills.get(name)

    def __getitem__(self, name: str) -> SkillDescriptor:
        """For a name already checked against the registry; raises KeyError otherwise."""
        return self._skills[name]

    def names(self) -> list[str]:
        return sorted(self._skills)

    def watched(self) -> list[str]:
        """The skills whose steps are followed by the watch and take ``stop_on``, sorted."""
        return [n for n in self.names() if self._skills[n].watched]

    def wakeable(self) -> list[str]:
        """The skills whose steps take ``wake_on``, sorted."""
        return [n for n in self.names() if self._skills[n].wakeable]

    def catalog_text(self) -> str:
        """Deterministic catalog (skills/docs/skills.md): skills by name, params, body sections; no trailing newline."""
        lines: list[str] = []
        for name in self.names():
            lines.extend(_render_skill(self._skills[name]))
        return "\n".join(lines)


def registry_hash(system_text: str, catalog_text: str, tool_schema: dict) -> str:
    """First 16 hex chars of sha256 over the prompt surface (skills/docs/skills.md)."""
    blob = system_text + "\n" + catalog_text + "\n" + json.dumps(tool_schema, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:REGISTRY_HASH_LEN]
