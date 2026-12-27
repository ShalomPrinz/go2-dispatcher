"""The OpenClaw catalog generator: generate into a temporary folder and check the catalog
(skills/openclaw/docs/openclaw.md)."""

from __future__ import annotations

import ast
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

from contract.schema import ErrorCode as ContractErrorCode
from skills.openclaw.generate import LAUNCHER, RESULT_POSE, SDK_DIR, SKILLS_DIR, GenerateError, generate
from skills.openclaw.runtime import ErrorCode, values

SKILL_NAMES = sorted(p.parent.name for p in SKILLS_DIR.glob("*/SKILL.md"))
CATALOG_IMPORTS = {"unitree_sdk2py", "cyclonedds", "torch", "ultralytics", "cv2", "numpy"}  # the SDK and detector stack
ENV_NAMES = {"environ", "getenv", "putenv", "environb", "unsetenv"}


@pytest.fixture(scope="module")
def catalog(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("openclaw")
    config = root / "config.toml"
    config.write_text('[robot]\nnetwork_interface = "eth9"\nyolo_weights = "models/w.pt"\n')
    return generate(config, root / "out")


def _modules(catalog: Path) -> list[tuple[Path, ast.Module]]:
    return [(p, ast.parse(p.read_text())) for p in sorted(catalog.parent.rglob("*.py"))]


def test_each_skill_has_a_clean_skill_md_and_its_skill_py_unchanged(catalog: Path) -> None:
    assert sorted(p.parent.name for p in catalog.glob("*/SKILL.md")) == SKILL_NAMES
    for name in SKILL_NAMES:
        text = (catalog / name / "SKILL.md").read_text()
        _, frontmatter, body = text.split("---\n", 2)
        assert [line.split(":", 1)[0] for line in frontmatter.splitlines()] == ["name", "description"]
        assert "## Parameters\n" in body and f"\n`{LAUNCHER} {name} '" in body
        assert body.endswith(f"with the result.\n{RESULT_POSE}\n")
        assert (catalog / name / "skill.py").read_bytes() == (SKILLS_DIR / name / "skill.py").read_bytes()
    walk = (catalog / "walk" / "SKILL.md").read_text()
    assert "- distance_m: number, 0.1 to 3.0 metres." in walk and "default" not in walk.split("---")[1]
    source = (SKILLS_DIR / "walk" / "SKILL.md").read_text().split("---\n", 2)[2]
    assert source.strip() in walk  # the same texts as this system's model reads


def test_the_sdk_package_is_copied_unchanged_and_nothing_else_of_services(catalog: Path) -> None:
    services = catalog.parent / "services"
    copied = {p.relative_to(services) for p in services.rglob("*") if p.is_file()}
    assert copied == {Path("__init__.py")} | {Path("sdk", p.name) for p in SDK_DIR.glob("*.py")}
    for path in SDK_DIR.glob("*.py"):
        assert (services / "sdk" / path.name).read_bytes() == path.read_bytes(), path


def test_values_are_written_in(catalog: Path) -> None:
    ns = runpy.run_path(str(catalog / "runtime" / "values.py"))
    assert {k for k in ns if k.isupper()} == {k for k in vars(values) if k.isupper()}
    assert ns["NETWORK_INTERFACE"] == "eth9"
    assert ns["YOLO_WEIGHTS"] == str(catalog.parent.parent / "models" / "w.pt")
    assert ns["MOVE_LIMITS"] == {"walk": {"distance_m": 3.0}, "turn": {"angle_deg": 180.0}}


def test_no_generated_module_reads_the_environment(catalog: Path) -> None:
    for path, tree in _modules(catalog):
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        assert not names & ENV_NAMES, path


def test_catalog_imports_only_stdlib_sdk_detector_and_its_own_modules(catalog: Path) -> None:
    for path, tree in _modules(catalog):
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                modules = [node.module]
            else:
                continue
            for module in modules:
                top = module.split(".")[0]
                if top in ("skills", "services"):
                    rel = Path(*module.split("."))
                    own = (catalog.parent / rel).is_dir() or (catalog.parent / rel).with_suffix(".py").is_file()
                    assert own, (path, module)
                else:
                    assert top in sys.stdlib_module_names or top in CATALOG_IMPORTS, (path, module)


@pytest.mark.integration
def test_catalog_skill_modules_import_on_the_catalog_runtime(catalog: Path) -> None:
    code = "; ".join(f"import skills.{name}.skill" for name in SKILL_NAMES)
    code += "; import skills.runtime as r, services.sdk as s"
    code += f"; assert all(m.__file__.startswith({str(catalog.parent)!r}) for m in (r, s))"
    subprocess.run([sys.executable, "-c", code], cwd=catalog.parent, check=True, timeout=30)


def test_launcher_rejects_an_unknown_skill(catalog: Path) -> None:
    proc = subprocess.run(
        [str(catalog.parent / LAUNCHER), "fly", "{}"], cwd=catalog.parent.parent, capture_output=True, text=True
    )
    assert proc.returncode == 1 and not proc.stdout and "skills: " + ", ".join(SKILL_NAMES) in proc.stderr


def test_runtime_error_codes_are_contract_codes() -> None:
    assert {c.value for c in ErrorCode} <= {c.value for c in ContractErrorCode}


def test_refuses_to_replace_a_folder_that_is_not_a_catalog(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text('[robot]\nnetwork_interface = "eth9"\nyolo_weights = "/w.pt"\n')
    (tmp_path / "other").mkdir()
    with pytest.raises(GenerateError, match="not a generated catalog"):
        generate(config, tmp_path / "other")
