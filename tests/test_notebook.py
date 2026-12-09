import ast
import json
from pathlib import Path

import pytest

NOTEBOOK = Path(__file__).parent.parent / "notebooks" / "daily_shortlist.ipynb"
FORBIDDEN_NAMES = {
    "chrome_session",
    "build_daily_shortlist",
    "run_daily_shortlist",
    "first_login",
}


@pytest.fixture(scope="module")
def notebook() -> dict:
    return json.loads(NOTEBOOK.read_text(encoding="utf-8"))


def _code_sources(notebook: dict) -> list[str]:
    return [
        "".join(cell["source"])
        for cell in notebook["cells"]
        if cell["cell_type"] == "code"
    ]


def _parse(source: str) -> ast.Module:
    return compile(
        source,
        "<cell>",
        "exec",
        ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT,
    )


def _names_in(tree: ast.AST) -> set[str]:
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.alias):
            names.add(node.name)
    return names


def test_notebook_is_saved_without_outputs(notebook):
    assert notebook["nbformat"] == 4
    code_cells = [c for c in notebook["cells"] if c["cell_type"] == "code"]
    assert code_cells
    for cell in code_cells:
        assert cell["outputs"] == []
        assert cell["execution_count"] is None


def test_notebook_imports_only_composition(notebook):
    imported = set()
    for source in _code_sources(notebook):
        for node in ast.walk(_parse(source)):
            if isinstance(node, ast.Import):
                imported.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
    job_helper = {m for m in imported if m.split(".")[0] == "job_helper"}
    assert job_helper == {"job_helper.composition"}


def test_only_the_run_cell_lists_the_daily_shortlist(notebook):
    sources = _code_sources(notebook)
    trees = [_parse(s) for s in sources]

    assert all(isinstance(n, (ast.Import, ast.ImportFrom)) for n in trees[0].body)

    calls = [
        sum(
            1
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "list_daily_shortlist"
        )
        for tree in trees
    ]
    assert sum(calls) == 1

    for tree in trees:
        assert not (_names_in(tree) & FORBIDDEN_NAMES)


def test_notebook_calls_new_cells_once(notebook):
    def count(name: str) -> int:
        return sum(
            1
            for source in _code_sources(notebook)
            for node in ast.walk(_parse(source))
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == name
        )

    assert count("update_application_from_message") == 1
    assert count("show_application_board") == 1
    index = "".join(notebook["cells"][0]["source"])
    assert "7. Actualizar" in index
    assert "8. Mostrar" in index


def test_brief_cell_calls_show_application_brief_once(notebook):
    sources = _code_sources(notebook)
    assert len(sources) == 9
    assert sources[-2] == "show_application_board()"
    assert sources[-1] == 'linkedin_id = ""\nshow_application_brief(linkedin_id)'
    assert "show_application_brief" in _names_in(_parse(sources[0]))
    calls = [
        node
        for source in sources
        for node in ast.walk(_parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "show_application_brief"
    ]
    assert len(calls) == 1
    assert "9. Ver la hoja de preparación" in "".join(notebook["cells"][0]["source"])
    assert "".join(notebook["cells"][4]["source"]).startswith("Las seis celdas")
