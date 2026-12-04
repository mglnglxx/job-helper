import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text())
BASE_DEPENDENCIES = {"playwright", "jupyter", "pydantic"}
DEV_DEPENDENCIES = {"pytest", "ruff", "import-linter", "pyyaml"}
LAYERS = [
    "job_helper.composition",
    "job_helper.infrastructure",
    "job_helper.application",
    "job_helper.domain",
    "job_helper.shared",
]


def requirements():
    project = PYPROJECT["project"]["dependencies"]
    groups = [r for group in PYPROJECT["dependency-groups"].values() for r in group]
    build = PYPROJECT["build-system"]["requires"]
    return project + groups + build


def names(reqs):
    return {re.split(r"[=<>!~\[ ]", r, maxsplit=1)[0] for r in reqs}


def git_ignored(*paths):
    result = subprocess.run(
        ["git", "check-ignore", *paths],
        check=False,
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    return set(result.stdout.split())


def test_runs_on_python_313():
    assert (ROOT / ".python-version").read_text().strip() == "3.13"
    assert sys.version_info[:2] == (3, 13)


def test_requirements_are_pinned():
    for req in requirements():
        assert re.fullmatch(r"[A-Za-z0-9_.\-]+(\[[^\]]+\])?==[^=<>!~,\s]+", req), req


def test_expected_dependencies_declared():
    assert PYPROJECT["project"]["name"] == "job-helper"
    assert names(PYPROJECT["project"]["dependencies"]) == BASE_DEPENDENCIES
    assert DEV_DEPENDENCIES <= names(PYPROJECT["dependency-groups"]["dev"])


def test_private_files_are_ignored():
    paths = ["profile.md", "criteria.yaml", ".env"]
    assert git_ignored(*paths) == set(paths)


def test_templates_are_not_ignored():
    paths = ["profile.example.md", "criteria.example.yaml"]
    assert all((ROOT / path).is_file() for path in paths)
    assert git_ignored(*paths) == set()


def test_generated_files_are_ignored():
    paths = [
        ".venv/",
        "__pycache__/",
        "x.pyc",
        ".pytest_cache/",
        ".ruff_cache/",
        ".import_linter_cache/",
        ".ipynb_checkpoints/",
        "apm_modules/",
        ".claude/",
        ".mcp.json",
    ]
    assert git_ignored(*paths) == set(paths)


def test_env_example_keys():
    lines = (ROOT / ".env.example").read_text().splitlines()
    keys = [line for line in lines if line.strip() and not line.startswith("#")]
    values = dict(line.split("=", 1) for line in keys)
    assert values == {
        "GITHUB_TOKEN": "",
        "OLLAMA_BASE_URL": "http://localhost:11434",
        "OLLAMA_MODEL": "qwen3:4b-instruct",
    }


def test_env_example_is_not_ignored():
    assert git_ignored(".env.example") == set()


def test_import_linter_layers_contract():
    config = PYPROJECT["tool"]["importlinter"]
    assert config["root_package"] == "job_helper"
    layers = [c for c in config["contracts"] if c["type"] == "layers"]
    assert [c["layers"] for c in layers] == [LAYERS]


def test_agent_guides_are_not_ignored():
    paths = ["AGENTS.md", "CLAUDE.md", "docs/CONSTITUTION.md", "apm.lock.yaml"]
    assert git_ignored(*paths) == set()
