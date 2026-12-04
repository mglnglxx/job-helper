import ast
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
DOMAIN = SRC / "job_helper" / "domain"
ALLOWED_PACKAGES = ("job_helper.domain", "job_helper.shared")


def module_name(path):
    parts = list(path.relative_to(SRC).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def package_name(path):
    name = module_name(path)
    return name if path.name == "__init__.py" else name.rpartition(".")[0]


def is_allowed(module):
    if module.partition(".")[0] in sys.stdlib_module_names:
        return True
    return any(
        module == package or module.startswith(f"{package}.")
        for package in ALLOWED_PACKAGES
    )


def disallowed_imports(source, package):
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if not is_allowed(a.name)]
        elif isinstance(node, ast.ImportFrom):
            relative = "." * node.level + (node.module or "")
            module = importlib.util.resolve_name(relative, package)
            if node.module is None:
                # `from .. import shared` importa el submódulo `job_helper.shared`.
                targets = [f"{module}.{a.name}" for a in node.names]
            else:
                targets = [module]
            found += [target for target in targets if not is_allowed(target)]
    return found


def test_domain_imports_only_stdlib():
    files = sorted(DOMAIN.rglob("*.py"))
    assert files

    offenders = {
        module_name(path): imports
        for path in files
        if (imports := disallowed_imports(path.read_text(), package_name(path)))
    }

    assert offenders == {}

    checker_flags = disallowed_imports(
        "import pydantic\nfrom yaml import safe_load\nfrom .. import composition\n"
        "from .. import shared\nfrom collections.abc import Set\n",
        "job_helper.domain",
    )
    assert checker_flags == ["pydantic", "yaml", "job_helper.composition"]
