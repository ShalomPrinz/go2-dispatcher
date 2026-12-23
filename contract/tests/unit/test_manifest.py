"""Skill manifest parser: SKILL.md and skill.toml keys, every schema error and the body template
(contract/docs/contract.md). Discovery, entrypoint and POLICY checks are the dispatcher registry's tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from contract.manifest import (
    BODY_MAX_CHARS,
    METADATA_FILE,
    SECTION_HEADINGS,
    SKILL_FILE,
    Expectation,
    PositionDelta,
    SkillFileError,
    YawDelta,
    parse_skill,
)

DOC_HEAD = "name: demo\ndescription: A demo skill.\n"
META_HEAD = 'entrypoint = "skills.demo"\n'
BODY = "## Use when\nAlways.\n\n## Requires\nNone.\n\n## Effect\nDoes it\nin two lines.\n\n## Limits\nNone.\n"


def write(
    tmp_path: Path,
    meta: str = "",
    *,
    frontmatter: str = "",
    body: str = BODY,
    doc: str | None = None,
    raw_meta: bool = False,
) -> Path:
    """Write ``tmp_path/SKILL.md`` (``doc`` verbatim, else name/description plus ``frontmatter`` and ``body``) and
    ``tmp_path/skill.toml`` (``meta``, after the entrypoint unless ``raw_meta``); return the folder."""
    text = doc if doc is not None else f"---\n{DOC_HEAD}{frontmatter}---\n\n{body}"
    (tmp_path / SKILL_FILE).write_text(text, encoding="utf-8")
    (tmp_path / METADATA_FILE).write_text(meta if raw_meta else META_HEAD + meta, encoding="utf-8")
    return tmp_path


def assert_error(folder: Path, match: str | None = None, *, file: str = METADATA_FILE) -> None:
    with pytest.raises(SkillFileError) as ei:
        parse_skill(folder)
    assert str(ei.value).startswith(str(folder / file))
    if match:
        assert match in str(ei.value)


ANGLE = (
    '[params.a]\ntype = "number"\nunit = "degrees"\ndescription = "A."\n\n'
    '[params.d]\ntype = "enum"\nvalues = ["left", "right"]\ndescription = "D."\n\n'
)
METRES = '[params.m]\ntype = "number"\nunit = "metres"\ndescription = "M."\n\n'
YAW = 'yaw_delta = { param = "a", direction_param = "d", tolerance_deg = 10 }\n'


def test_both_files_parse(tmp_path):
    meta = 'moves = true\n\n[params.x]\ntype = "number"\nmax = 3.0\ndescription = "X."\n'
    sf = parse_skill(write(tmp_path, meta))
    assert (sf.name, sf.description, sf.entrypoint, sf.moves) == ("demo", "A demo skill.", "skills.demo", True)
    assert sf.params["x"].max == 3.0 and sf.params["x"].required


def test_expect_and_requires_parse(tmp_path):
    meta = (
        ANGLE + '[expect]\nposture = "standing"\nmode = 0\n' + YAW + '\n[requires]\nposture = ["standing", "unknown"]\n'
    )
    f = parse_skill(write(tmp_path, meta))
    assert f.expect == Expectation(
        posture="standing", mode=0, yaw_delta=YawDelta(param="a", direction_param="d", tolerance_deg=10)
    )
    assert f.requires is not None and f.requires.posture == ("standing", "unknown")
    assert parse_skill(write(tmp_path, "[expect]\nself_reported = true\n")).expect == Expectation(self_reported=True)
    bare = parse_skill(write(tmp_path))
    assert bare.expect is None and bare.requires is None  # absent: unverified, no precondition


def test_position_delta_parses(tmp_path):
    meta = METRES + '[expect]\nposition_delta = { param = "m", tolerance_m = 0.15 }\n'
    assert parse_skill(write(tmp_path, meta)).expect == Expectation(
        position_delta=PositionDelta(param="m", tolerance_m=0.15)
    )


def test_capability_declarations(tmp_path):
    bare = parse_skill(write(tmp_path))
    assert not (bare.uses_vision or bare.moves or bare.watched or bare.wakeable)  # absent: false
    every = parse_skill(write(tmp_path, "uses_vision = true\nmoves = true\nwatched = true\nwakeable = true\n"))
    assert every.uses_vision and every.moves and every.watched and every.wakeable


@pytest.mark.parametrize("key", ["uses_vision", "moves", "watched", "wakeable"])
def test_capability_declaration_rejects_false(tmp_path, key):
    assert_error(write(tmp_path, f"{key} = false\n"), key)


def test_wakeable_needs_uses_vision(tmp_path):
    assert_error(write(tmp_path, "wakeable = true\n"), "wakeable needs uses_vision")


@pytest.mark.parametrize(
    ("meta", "match"),
    [
        ("[expect]\n", "at least one"),
        ('[expect]\nposture = "unknown"\n', "expect.posture"),  # not a goal
        ("[expect]\nmode = true\n", "expect.mode"),  # strict: a bool is not a mode
        ("[expect]\nbody_height = 0.2\n", "unknown key"),
        ("[expect]\nself_reported = true\nmode = 0\n", "self_reported must be the only key"),
        ("[expect]\nself_reported = false\n", "expect.self_reported"),
        (ANGLE + "[expect]\n" + YAW.replace("10", "0"), "tolerance_deg"),
        (ANGLE + "[expect]\n" + YAW.replace('"a"', '"b"'), "'b' is not a number"),
        (ANGLE + "[expect]\n" + YAW.replace('direction_param = "d", ', ""), "direction_param"),
        (ANGLE + "[expect]\n" + YAW.replace('"d"', '"a"'), "'a' is not an enum"),
        (ANGLE.replace("right", "up") + "[expect]\n" + YAW, "'d' is not an enum"),
        (METRES + '[expect]\nposition_delta = { param = "m", tolerance_m = 0 }\n', "tolerance_m"),
        (
            METRES + '[expect]\nposition_delta = { param = "m", tolerance_m = 0.1, direction = "x" }\n',
            "unknown key",
        ),
        (METRES + '[expect]\nposition_delta = { param = "m" }\n', "tolerance_m"),
        (
            ANGLE + '[expect]\nposition_delta = { param = "a", tolerance_m = 0.1 }\n',
            "'a' is not a number param with unit metres",
        ),
        (METRES + '[expect]\nposition_delta = { param = "x", tolerance_m = 0.1 }\n', "'x' is not a number"),
        ("[requires]\nposture = []\n", "non-empty"),
        ('[requires]\nposture = ["standing", "standing"]\n', "unique"),
        ('[requires]\nposture = [["standing"]]\n', "must be strings"),
        ('[requires]\nposture = ["lying"]\n', "requires.posture"),
    ],
)
def test_invalid_expect_or_requires(tmp_path, meta, match):
    assert_error(write(tmp_path, meta), match)


@pytest.mark.parametrize(
    "text",
    [
        "# no frontmatter\n",
        "",
        "---\nname: demo\n",  # not closed
        "---\nname: [unclosed\n---\n",  # invalid YAML
        "---\n- a\n- b\n---\n",  # not a mapping
        "---\n---\n",  # empty
    ],
)
def test_missing_or_invalid_frontmatter(tmp_path, text):
    assert_error(write(tmp_path, doc=text), file=SKILL_FILE)


@pytest.mark.parametrize("text", [None, "entrypoint = \n"])
def test_missing_or_invalid_metadata(tmp_path, text):
    folder = write(tmp_path)
    if text is None:
        (folder / METADATA_FILE).unlink()
    else:
        (folder / METADATA_FILE).write_text(text)
    assert_error(folder, "cannot read" if text is None else "invalid TOML")


@pytest.mark.parametrize("missing", ["name", "description"])
def test_missing_frontmatter_key(tmp_path, missing):
    lines = [line for line in DOC_HEAD.splitlines() if not line.startswith(missing + ":")]
    assert_error(write(tmp_path, doc="---\n" + "\n".join(lines) + "\n---\n\n" + BODY), missing, file=SKILL_FILE)


def test_missing_entrypoint(tmp_path):
    assert_error(write(tmp_path, "moves = true\n", raw_meta=True), "entrypoint")


def test_name_bad_pattern(tmp_path):
    doc = "---\n" + DOC_HEAD.replace("demo", "Demo", 1) + "---\n\n" + BODY
    assert_error(write(tmp_path, doc=doc), "name", file=SKILL_FILE)


@pytest.mark.parametrize("key", ["sections: []", "entrypoint: skills.demo", "moves: true", "params: {}"])
def test_system_key_in_frontmatter_rejected(tmp_path, key):
    # SKILL.md is model-facing: everything the system reads belongs in skill.toml
    assert_error(write(tmp_path, frontmatter=key + "\n"), "unknown key", file=SKILL_FILE)


@pytest.mark.parametrize("key", ['name = "demo"', 'description = "A demo skill."', "sections = []"])
def test_model_facing_key_in_metadata_rejected(tmp_path, key):
    assert_error(write(tmp_path, key + "\n"), "unknown key")


@pytest.mark.parametrize(
    ("params", "match"),
    [
        ('[params.x]\ntype = "float"\ndescription = "X."\n', "params.x.type"),  # bad type
        ('[params.x]\ntype = "number"\ndescription = "X."\ncolor = "red"\n', "color: unknown key"),
        ('[params.x]\ntype = "enum"\ndescription = "X."\n', "values"),  # enum without values
        ('[params.x]\ntype = "enum"\nvalues = "a"\ndescription = "X."\n', "params.x.values"),  # not a list
        ('[params.x]\ntype = "string"\nmin = 1\ndescription = "X."\n', "min"),  # min on string
        ('[params.x]\ntype = "number"\nmin = 5\nmax = 1\ndescription = "X."\n', "min must be <= max"),
        ('[params.Bad-Name]\ntype = "number"\ndescription = "X."\n', "Bad-Name"),
    ],
)
def test_invalid_param_spec(tmp_path, params, match):
    assert_error(write(tmp_path, params), match)


@pytest.mark.parametrize(
    "spec",
    [
        'type = "number"\nmin = 1\nmax = 5\ndefault = 9',  # above max
        'type = "number"\ndefault = true',  # bool is not a number
        'type = "enum"\nvalues = ["a", "b"]\ndefault = "c"',  # not a value
    ],
)
def test_default_failing_its_own_checks(tmp_path, spec):
    assert_error(write(tmp_path, f'[params.x]\n{spec}\ndescription = "X."\n'), "default")


# --- body template ------------------------------------------------------------------


def test_body_sections_in_template_order(tmp_path):
    sf = parse_skill(write(tmp_path))
    assert [s.heading for s in sf.sections] == list(SECTION_HEADINGS)
    assert sf.sections[2].text == "Does it\nin two lines."


@pytest.mark.parametrize(
    ("body", "match"),
    [
        (BODY.replace("## Requires\nNone.\n\n", ""), "body: missing section '## Requires'"),
        (BODY.replace("## Limits\nNone.\n", ""), "body: missing section '## Limits'"),
        (BODY.replace("## Limits", "## Notes"), "body: unknown heading '## Notes'"),
        (BODY.replace("## Limits", "### Limits"), "body: unknown heading '### Limits'"),
        ("# demo\n" + BODY, "body: unknown heading '# demo'"),
        ("Intro.\n" + BODY, "body: text outside a section: 'Intro.'"),
        (BODY + "## Effect\nAgain.\n", "heading '## Effect' is repeated or out of order"),
        (BODY.replace("## Limits\nNone.", "## Limits\n"), "section '## Limits' is empty; write 'None.'"),
        (BODY + "x" * BODY_MAX_CHARS, f"over the cap of {BODY_MAX_CHARS}"),
    ],
)
def test_body_template_errors(tmp_path, body, match):
    assert_error(write(tmp_path, body=body), match, file=SKILL_FILE)
