import ast
import json
from pathlib import Path

import pytest

NOTEBOOKS = Path(__file__).parent.parent / "notebooks"


@pytest.mark.parametrize(
    ("name", "interface"),
    (
        ("daily_shortlist", "show_daily_shortlist_interface"),
        ("applications", "show_applications_interface"),
        ("prepare_application", "show_prepare_application_interface"),
    ),
)
def test_notebooks_have_three_clean_cells_and_only_import_composition(name, interface):
    source = (NOTEBOOKS / f"{name}.ipynb").read_text(encoding="utf-8")
    notebook = json.loads(source)

    assert notebook["nbformat"] == 4
    assert "widgets" not in notebook["metadata"]
    assert "application/vnd.jupyter.widget-state+json" not in source
    assert len(notebook["cells"]) == 3

    for cell in notebook["cells"]:
        assert cell["cell_type"] == "code"
        assert cell["outputs"] == []
        assert cell["execution_count"] is None
        assert "widgets" not in cell["metadata"]

    imports, requirements, display = (
        ast.parse("".join(cell["source"])) for cell in notebook["cells"]
    )
    assert imports.body
    assert all(
        isinstance(node, ast.ImportFrom)
        and node.level == 0
        and node.module == "job_helper.composition"
        for node in imports.body
    )
    assert {alias.name for node in imports.body for alias in node.names} == {
        "check_requirements",
        interface,
    }
    assert len(requirements.body) == len(display.body) == 1
    assert isinstance(requirements.body[0], ast.Expr)
    assert isinstance(display.body[0], ast.Expr)
    assert _call_names(requirements) in (
        ["check_requirements"],
        ["print", "check_requirements"],
    )
    assert _call_names(display) == [interface]

    if name == "prepare_application":
        (check,) = (
            node
            for node in ast.walk(requirements)
            if isinstance(node, ast.Call) and node.func.id == "check_requirements"
        )
        assert any(
            keyword.arg == "include_cv"
            and isinstance(keyword.value, ast.Constant)
            and keyword.value.value is True
            for keyword in check.keywords
        )


def _call_names(tree):
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    assert all(isinstance(call.func, ast.Name) for call in calls)
    return [call.func.id for call in calls]
