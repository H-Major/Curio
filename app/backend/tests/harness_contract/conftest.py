from dataclasses import replace

import pytest

from harness_plugins.contracts import Component, Program
from harness_plugins.registry import BUILTINS, OPENCODE, Registry

SAMPLE = replace(
    OPENCODE,
    id="sample",
    display_name="Sample",
    program=Program("sample", (Component("sample"),)),
    release=replace(OPENCODE.release, catalog_id="sample", published=False),
)
EXTENDED = Registry((*BUILTINS.all(), SAMPLE))


@pytest.fixture(params=EXTENDED.all(), ids=lambda spec: f"plugin={spec.id}")
def harness_spec(request):
    return request.param
