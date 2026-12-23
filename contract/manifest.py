"""Skill manifest schema and parser: SKILL.md (name, description, the body's section template) and skill.toml
(everything the system reads) (contract/docs/contract.md).

Imported only by the dispatcher process; skill entry points must not import it (it pulls in pydantic and yaml,
the one contract module that is not standard library only).
"""

from __future__ import annotations

import math
import re
import sys
from pathlib import Path
from typing import Annotated, Any, Literal, TypeVar

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

from contract.constants import YAW_SIGN
from contract.schema import Posture

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - exercised only on 3.10
    import tomli as tomllib

SKILL_FILE = "SKILL.md"
METADATA_FILE = "skill.toml"
FRONTMATTER_DELIMITER = "---"
NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
SECTION_PREFIX = "## "
SECTION_HEADINGS = ("Use when", "Requires", "Effect", "Limits")  # every one required, in this order
BODY_MAX_CHARS = 800  # (tunable)
_HEADING_RE = re.compile(r"^#{1,6}(\s|$)")

Name = Annotated[str, StringConstraints(pattern=NAME_RE.pattern)]
NonEmptyStr = Annotated[str, StringConstraints(pattern=r"\S")]
_M = TypeVar("_M", bound=BaseModel)


class SkillFileError(ValueError):
    """A SKILL.md or skill.toml that cannot be read or fails the schema; the message starts with the file path."""


class _Strict(BaseModel):
    # strict: no coercion; extra keys are rejected (contract/docs/contract.md)
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


class ParamSpec(_Strict):
    """One ``[params.<name>]`` table. ``required`` is true when the file gives no ``default``."""

    type: Literal["number", "string", "enum"]
    description: NonEmptyStr
    values: tuple[str, ...] | None = Field(default=None, strict=False)  # TOML gives a list
    min: float | None = Field(default=None, allow_inf_nan=False)
    max: float | None = Field(default=None, allow_inf_nan=False)
    default: Any = None
    unit: NonEmptyStr | None = None

    @property
    def required(self) -> bool:
        return "default" not in self.model_fields_set

    @model_validator(mode="after")
    def _check(self) -> ParamSpec:
        if self.type == "enum":
            vals = self.values
            if vals is None:
                raise ValueError("enum requires 'values'")
            if not vals or not all(v and v == v.strip().lower() for v in vals):
                raise ValueError("values must be a non-empty list of lowercase strings")
            if len(set(vals)) != len(vals):
                raise ValueError("values must be unique")
        elif self.values is not None:
            raise ValueError("'values' is only allowed for type enum")
        if self.type != "number":
            for key in ("min", "max", "unit"):
                if getattr(self, key) is not None:
                    raise ValueError(f"'{key}' is only allowed for type number")
        lo, hi = self.min, self.max
        if lo is not None and hi is not None and lo > hi:
            raise ValueError("min must be <= max")
        if not self.required:
            self._check_default(lo, hi)
        return self

    def _check_default(self, lo: float | None, hi: float | None) -> None:
        d = self.default
        if self.type == "number":
            ok = _is_number(d)
            if ok and ((lo is not None and d < lo) or (hi is not None and d > hi)):
                raise ValueError(f"default {d!r} is outside its min/max")
        elif self.type == "string":
            ok = _is_nonempty_str(d)
        else:  # enum
            ok = isinstance(d, str) and d in (self.values or ())
        if not ok:
            raise ValueError(f"default {d!r} is not a valid {self.type}")


class YawDelta(_Strict):
    """The signed yaw change over the step (CCW +) matches ``YAW_SIGN[direction_param] * param`` in degrees,
    within ``tolerance_deg``."""

    param: Name
    direction_param: Name
    tolerance_deg: float = Field(gt=0, allow_inf_nan=False)


class PositionDelta(_Strict):
    """The planar (x, y) distance between the step's before and after position is within ``tolerance_m`` of
    ``param`` in metres; direction is not checked."""

    param: Name
    tolerance_m: float = Field(gt=0, allow_inf_nan=False)


class Expectation(_Strict):
    """Goal expectation for a step; every key given must hold (contract/docs/contract.md).

    ``self_reported`` stands alone: the skill's own response is the outcome, no state is checked."""

    posture: Literal["standing", "sitting"] | None = None
    mode: int | None = Field(default=None, ge=0)
    yaw_delta: YawDelta | None = None
    position_delta: PositionDelta | None = None
    self_reported: Literal[True] | None = None

    @model_validator(mode="after")
    def _check(self) -> Expectation:
        keys = self.model_fields_set
        if not keys:
            raise ValueError("expect needs at least one of posture, mode, yaw_delta, position_delta, self_reported")
        if self.self_reported and len(keys) > 1:
            raise ValueError("self_reported must be the only key")
        return self


class Precondition(_Strict):
    """Checked before dispatch: the current posture must be one of ``posture`` (contract/docs/contract.md)."""

    posture: tuple[Posture, ...] = Field(strict=False)  # TOML gives a list

    @field_validator("posture", mode="before")
    @classmethod
    def _list(cls, v: Any) -> Any:
        if not isinstance(v, (list, tuple)) or not v:
            raise ValueError("posture must be a non-empty list")
        if not all(isinstance(p, str) for p in v):
            raise ValueError("posture values must be strings")
        if len(set(v)) != len(v):
            raise ValueError("posture values must be unique")
        return v


class SkillFrontmatter(_Strict):
    """SKILL.md frontmatter: the two keys the model reads besides the body."""

    name: Name
    description: NonEmptyStr

    @field_validator("description")
    @classmethod
    def _single_line(cls, v: str) -> str:
        if "\n" in v.strip():
            raise ValueError("description must be a single line")
        return v


class SkillMetadata(_Strict):
    """skill.toml: everything the system reads about a skill; params are also rendered into the catalog."""

    entrypoint: NonEmptyStr
    params: dict[Name, ParamSpec] = {}  # file order
    expect: Expectation | None = None  # absent: the step is unverified; not in the catalog
    requires: Precondition | None = None  # absent: no precondition; not in the catalog
    uses_vision: Literal[True] | None = None  # absent: not a vision client; not in the catalog
    moves: Literal[True] | None = None  # absent: commands no robot motion; not in the catalog
    watched: Literal[True] | None = None  # absent: no watch after a step, no stop_on
    wakeable: Literal[True] | None = None  # absent: a step takes no wake_on

    @model_validator(mode="after")
    def _wakeable_uses_vision(self) -> SkillMetadata:
        if self.wakeable and not self.uses_vision:  # the skill checks its wake_on through the vision service
            raise ValueError("wakeable needs uses_vision = true")
        return self

    @model_validator(mode="after")
    def _yaw_params(self) -> SkillMetadata:
        # the yaw delta names a number param in degrees and an enum param covered by YAW_SIGN
        if self.expect is None or self.expect.yaw_delta is None:
            return self
        yd = self.expect.yaw_delta
        spec = self.params.get(yd.param)
        if spec is None or spec.type != "number" or spec.unit != "degrees":
            raise ValueError(f"expect.yaw_delta.param '{yd.param}' is not a number param with unit degrees")
        spec = self.params.get(yd.direction_param)
        if spec is None or spec.type != "enum" or not set(spec.values or ()) <= YAW_SIGN.keys():
            signs = ", ".join(YAW_SIGN)
            raise ValueError(
                f"expect.yaw_delta.direction_param '{yd.direction_param}' is not an enum param with values in {signs}"
            )
        return self

    @model_validator(mode="after")
    def _position_params(self) -> SkillMetadata:
        # the position delta names a number param in metres
        if self.expect is None or self.expect.position_delta is None:
            return self
        pd = self.expect.position_delta
        spec = self.params.get(pd.param)
        if spec is None or spec.type != "number" or spec.unit != "metres":
            raise ValueError(f"expect.position_delta.param '{pd.param}' is not a number param with unit metres")
        return self


class SkillSection(_Strict):
    """One body section: ``heading`` without the ``## `` prefix, ``text`` stripped and otherwise verbatim."""

    heading: str
    text: str


class SkillManifest(SkillMetadata, SkillFrontmatter):
    """A parsed skill folder: the SKILL.md frontmatter and body ``sections`` (template order) plus skill.toml."""

    sections: tuple[SkillSection, ...]


def parse_skill(folder: Path) -> SkillManifest:
    """Read and validate a skill folder's SKILL.md (frontmatter, then body), then its skill.toml; raises
    SkillFileError."""
    doc_path, meta_path = folder / SKILL_FILE, folder / METADATA_FILE
    data, body = _read_skill_file(doc_path)
    doc = _validate(SkillFrontmatter, data, doc_path)  # rejects any key the system reads, like any unknown key
    try:
        sections = _parse_body(body)
    except ValueError as e:
        raise SkillFileError(f"{doc_path}: body: {e}") from None
    meta = _validate(SkillMetadata, _read_metadata(meta_path), meta_path)
    # fields_set keeps a param's missing default (required) and the class defaults
    keys = {k: getattr(m, k) for m in (doc, meta) for k in m.model_fields_set}
    return SkillManifest.model_validate({**keys, "sections": sections})


# --- helpers ---------------------------------------------------------------------


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _is_nonempty_str(v: Any) -> bool:
    return isinstance(v, str) and bool(v.strip())


def _validate(model: type[_M], data: dict[str, Any], path: Path) -> _M:
    try:
        return model.model_validate(data)
    except ValidationError as e:
        raise SkillFileError(f"{path}: {_format_validation_error(e)}") from None


def _format_validation_error(err: ValidationError) -> str:
    parts = []
    for e in err.errors():
        loc = ".".join(str(p) for p in e["loc"])
        msg = "unknown key" if e["type"] == "extra_forbidden" else e["msg"]
        parts.append(f"{loc}: {msg}" if loc else msg)
    return "; ".join(parts)


def _parse_body(lines: list[str]) -> tuple[SkillSection, ...]:
    """Split the body into the template sections; raises ValueError naming the first rule broken."""
    size = len("\n".join(lines).strip())
    if size > BODY_MAX_CHARS:
        raise ValueError(f"{size} characters, over the cap of {BODY_MAX_CHARS}")
    found: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in lines:
        if not _HEADING_RE.match(line):
            if current is not None:
                current.append(line)
            elif line.strip():
                raise ValueError(f"text outside a section: '{line.strip()}'")
            continue
        heading = line[len(SECTION_PREFIX) :].strip() if line.startswith(SECTION_PREFIX) else None
        if heading not in SECTION_HEADINGS:
            allowed = ", ".join(f"'{SECTION_PREFIX}{h}'" for h in SECTION_HEADINGS)
            raise ValueError(f"unknown heading '{line.strip()}'; allowed: {allowed}")
        index = SECTION_HEADINGS.index(heading)
        if index < len(found):
            raise ValueError(f"heading '{SECTION_PREFIX}{heading}' is repeated or out of order")
        if index > len(found):
            raise ValueError(f"missing section '{SECTION_PREFIX}{SECTION_HEADINGS[len(found)]}'")
        current = found[heading] = []
    if len(found) < len(SECTION_HEADINGS):
        raise ValueError(f"missing section '{SECTION_PREFIX}{SECTION_HEADINGS[len(found)]}'")
    sections = tuple(SkillSection(heading=h, text="\n".join(found[h]).strip()) for h in SECTION_HEADINGS)
    for s in sections:
        if not s.text:
            raise ValueError(f"section '{SECTION_PREFIX}{s.heading}' is empty; write 'None.' if nothing applies")
    return sections


def _read_skill_file(path: Path) -> tuple[dict[str, Any], list[str]]:
    """The frontmatter mapping and the body lines after the closing delimiter."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise SkillFileError(f"{path}: cannot read: {e}") from None
    lines = text.splitlines()
    if not lines or lines[0].rstrip() != FRONTMATTER_DELIMITER:
        raise SkillFileError(f"{path}: missing frontmatter (first line must be '---')")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].rstrip() == FRONTMATTER_DELIMITER)
    except StopIteration:
        raise SkillFileError(f"{path}: frontmatter is not closed by a '---' line") from None
    try:
        data = yaml.safe_load("\n".join(lines[1:end]))
    except yaml.YAMLError as e:
        raise SkillFileError(f"{path}: invalid frontmatter YAML: {e}") from None
    if not isinstance(data, dict):
        raise SkillFileError(f"{path}: frontmatter must be a mapping")
    return data, lines[end + 1 :]


def _read_metadata(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as f:
            return tomllib.load(f)
    except OSError as e:
        raise SkillFileError(f"{path}: cannot read: {e}") from None
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise SkillFileError(f"{path}: invalid TOML: {e}") from None
