import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text())
BASE_DEPENDENCIES = {
    "playwright",
    "jupyter",
    "ipywidgets",
    "pydantic",
    "pyyaml",
    "langgraph-checkpoint-sqlite",
    "mem0ai",
    "ollama",
}
DEV_DEPENDENCIES = {"pytest", "ruff", "import-linter"}
LAYERS = [
    "job_helper.composition",
    "job_helper.presentation",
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
    assert "pyyaml==6.0.4" in PYPROJECT["project"]["dependencies"]
    assert "langgraph-checkpoint-sqlite==3.1.3" in PYPROJECT["project"]["dependencies"]
    assert "mem0ai==2.2.1" in PYPROJECT["project"]["dependencies"]
    assert "ollama==0.6.5" in PYPROJECT["project"]["dependencies"]
    dev = names(PYPROJECT["dependency-groups"]["dev"])
    assert DEV_DEPENDENCIES <= dev
    assert "pyyaml" not in dev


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


def test_session_folders_are_ignored():
    paths = [".job-helper/", "data/"]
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


def test_pyyaml_only_in_storage_contract():
    config = PYPROJECT["tool"]["importlinter"]
    assert config["include_external_packages"] is True
    contracts = [
        c for c in config["contracts"] if c["name"] == "Sin PyYAML fuera de storage"
    ]
    assert len(contracts) == 1
    contract = contracts[0]
    assert contract["type"] == "forbidden"
    assert contract["forbidden_modules"] == ["yaml"]
    assert contract["allow_indirect_imports"] is True


def test_pyyaml_contract_allows_only_storage_submodules(tmp_path):
    package = tmp_path / "src" / "job_helper"
    shutil.copytree(
        ROOT / "src" / "job_helper",
        package,
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    storage = package / "infrastructure" / "storage"
    (storage / "nested").mkdir()
    (storage / "nested" / "__init__.py").touch()
    sources = {
        storage / "__init__.py": "import yaml\n",
        storage / "other_file.py": "import yaml\n",
        storage / "nested" / "deep.py": "import yaml\n",
        package / "infrastructure" / "settings_file.py": "import yaml\n",
        package / "application" / "reader.py": "import yaml\n",
        package / "composition.py": (
            "from job_helper.infrastructure.storage.criteria_file import "
            "load_criteria\n"
        ),
    }
    for path, source in sources.items():
        with path.open("a", encoding="utf-8") as file:
            file.write(source)
    shutil.copy(ROOT / "pyproject.toml", tmp_path / "pyproject.toml")

    result = subprocess.run(
        [
            Path(sys.executable).with_name("lint-imports"),
            "--config",
            "pyproject.toml",
            "--no-cache",
        ],
        check=False,
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(tmp_path / "src")},
        capture_output=True,
        text=True,
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "Capas KEPT" in result.stdout
    assert "Sin PyYAML fuera de storage BROKEN" in result.stdout
    broken = set(re.findall(r"^-\s+(\S+) -> yaml\b", result.stdout, re.MULTILINE))
    assert broken == {
        "job_helper.infrastructure.storage",
        "job_helper.infrastructure.settings_file",
        "job_helper.application.reader",
    }


def test_playwright_only_in_browser_contract():
    config = PYPROJECT["tool"]["importlinter"]
    contracts = [
        c for c in config["contracts"] if c["name"] == "Sin Playwright fuera de browser"
    ]
    assert len(contracts) == 1
    contract = contracts[0]
    assert contract["type"] == "forbidden"
    assert contract["source_modules"] == ["job_helper"]
    assert contract["forbidden_modules"] == ["playwright"]
    assert contract["ignore_imports"] == [
        "job_helper.infrastructure.browser.** -> playwright"
    ]
    assert contract["allow_indirect_imports"] is True


def test_playwright_contract_allows_only_browser_submodules(tmp_path):
    package = tmp_path / "src" / "job_helper"
    shutil.copytree(
        ROOT / "src" / "job_helper",
        package,
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    browser = package / "infrastructure" / "browser"
    (browser / "nested").mkdir()
    (browser / "nested" / "__init__.py").touch()
    sources = {
        browser / "__init__.py": "import playwright\n",
        browser / "other_file.py": "import playwright\n",
        browser / "nested" / "deep.py": "import playwright\n",
        package / "infrastructure" / "settings_file.py": "import playwright\n",
        package / "application" / "reader.py": "import playwright\n",
        package / "composition.py": (
            "from job_helper.infrastructure.browser.chrome_session import "
            "ChromeSession\n"
        ),
    }
    for path, source in sources.items():
        with path.open("a", encoding="utf-8") as file:
            file.write(source)
    shutil.copy(ROOT / "pyproject.toml", tmp_path / "pyproject.toml")

    result = subprocess.run(
        [
            Path(sys.executable).with_name("lint-imports"),
            "--config",
            "pyproject.toml",
            "--no-cache",
        ],
        check=False,
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(tmp_path / "src")},
        capture_output=True,
        text=True,
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "Capas KEPT" in result.stdout
    assert "Sin Playwright fuera de browser BROKEN" in result.stdout
    broken = set(re.findall(r"^-\s+(\S+) -> playwright\b", result.stdout, re.MULTILINE))
    assert broken == {
        "job_helper.infrastructure.browser",
        "job_helper.infrastructure.settings_file",
        "job_helper.application.reader",
    }


def test_langgraph_only_in_infrastructure_contract():
    config = PYPROJECT["tool"]["importlinter"]
    contracts = [
        c
        for c in config["contracts"]
        if c["name"] == "Sin LangGraph fuera de infrastructure"
    ]
    assert len(contracts) == 1
    contract = contracts[0]
    assert contract["type"] == "forbidden"
    assert contract["source_modules"] == ["job_helper"]
    assert contract["forbidden_modules"] == ["langgraph"]
    assert contract["ignore_imports"] == ["job_helper.infrastructure.** -> langgraph"]
    assert contract["allow_indirect_imports"] is True


def test_langgraph_contract_allows_only_infrastructure_submodules(tmp_path):
    package = tmp_path / "src" / "job_helper"
    shutil.copytree(
        ROOT / "src" / "job_helper",
        package,
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    infrastructure = package / "infrastructure"
    (infrastructure / "nested").mkdir()
    (infrastructure / "nested" / "__init__.py").touch()
    sources = {
        infrastructure / "other_file.py": "import langgraph\n",
        infrastructure / "nested" / "deep.py": "import langgraph\n",
        infrastructure / "__init__.py": "import langgraph\n",
        package / "domain" / "reader.py": "import langgraph\n",
        package / "application" / "reader.py": "import langgraph\n",
        package / "composition.py": (
            "from job_helper.infrastructure.storage.offer_state_store import "
            "SqliteOfferStateStore\n"
        ),
    }
    for path, source in sources.items():
        with path.open("a", encoding="utf-8") as file:
            file.write(source)
    shutil.copy(ROOT / "pyproject.toml", tmp_path / "pyproject.toml")

    result = subprocess.run(
        [
            Path(sys.executable).with_name("lint-imports"),
            "--config",
            "pyproject.toml",
            "--no-cache",
        ],
        check=False,
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(tmp_path / "src")},
        capture_output=True,
        text=True,
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "Capas KEPT" in result.stdout
    assert "Sin LangGraph fuera de infrastructure BROKEN" in result.stdout
    broken = set(re.findall(r"^-\s+(\S+) -> langgraph\b", result.stdout, re.MULTILINE))
    assert broken == {
        "job_helper.infrastructure",
        "job_helper.domain.reader",
        "job_helper.application.reader",
    }


def test_agent_guides_are_not_ignored():
    paths = ["AGENTS.md", "CLAUDE.md", "docs/CONSTITUTION.md", "apm.lock.yaml"]
    assert git_ignored(*paths) == set()


def test_mem0_and_ollama_only_in_ai_contract():
    config = PYPROJECT["tool"]["importlinter"]
    contracts = [
        c for c in config["contracts"] if c["name"] == "Sin Mem0 ni Ollama fuera de ai"
    ]
    assert len(contracts) == 1
    contract = contracts[0]
    assert contract["type"] == "forbidden"
    assert contract["source_modules"] == ["job_helper"]
    assert contract["forbidden_modules"] == ["mem0", "ollama"]
    assert contract["ignore_imports"] == [
        "job_helper.infrastructure.ai.** -> mem0",
        "job_helper.infrastructure.ai.** -> ollama",
    ]
    assert contract["allow_indirect_imports"] is True


def test_mem0_contract_allows_only_ai_submodules(tmp_path):
    package = tmp_path / "src" / "job_helper"
    shutil.copytree(
        ROOT / "src" / "job_helper",
        package,
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    ai = package / "infrastructure" / "ai"
    (ai / "nested").mkdir()
    (ai / "nested" / "__init__.py").touch()
    sources = {
        ai / "allowed.py": "import mem0\nimport ollama\n",
        ai / "nested" / "deep.py": "import mem0\n",
        ai / "__init__.py": "import mem0\n",
        package / "infrastructure" / "browser" / "reader.py": "import ollama\n",
        package / "domain" / "reader.py": "import mem0\n",
        package / "application" / "reader.py": "import ollama\n",
        package / "composition.py": "import mem0\n",
    }
    for path, source in sources.items():
        with path.open("a", encoding="utf-8") as file:
            file.write(source)
    shutil.copy(ROOT / "pyproject.toml", tmp_path / "pyproject.toml")

    result = subprocess.run(
        [
            Path(sys.executable).with_name("lint-imports"),
            "--config",
            "pyproject.toml",
            "--no-cache",
        ],
        check=False,
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(tmp_path / "src")},
        capture_output=True,
        text=True,
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "Sin Mem0 ni Ollama fuera de ai BROKEN" in result.stdout
    broken = set(
        re.findall(r"^-\s+(\S+) -> (?:mem0|ollama)\b", result.stdout, re.MULTILINE)
    )
    assert broken == {
        "job_helper.infrastructure.ai",
        "job_helper.infrastructure.browser.reader",
        "job_helper.domain.reader",
        "job_helper.application.reader",
        "job_helper.composition",
    }


def test_memory_files_are_ignored():
    paths = ["data/mem0-qdrant/x", "data/mem0_history.db", "data/mem0/config.json"]
    assert git_ignored(*paths) == set(paths)
