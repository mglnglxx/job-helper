import importlib

import pytest

MODULES = [
    "job_helper",
    "job_helper.domain",
    "job_helper.application",
    "job_helper.infrastructure",
    "job_helper.infrastructure.browser",
    "job_helper.infrastructure.ai",
    "job_helper.infrastructure.ai.mem0_memory",
    "job_helper.infrastructure.storage",
    "job_helper.shared",
    "job_helper.composition",
]


@pytest.mark.parametrize("module", MODULES)
def test_module_imports(module):
    assert importlib.import_module(module)
