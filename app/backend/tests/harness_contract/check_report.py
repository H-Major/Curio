"""Fail the offline CI job if a registered ID or a backend HP group vanished."""

import re
import sys
from pathlib import Path
from xml.etree import ElementTree


def verify(report, ids):
    cases = report.findall(".//testcase")
    if not cases or any(
        case.find(tag) is not None
        for case in cases
        for tag in ("skipped", "failure", "error")
    ):
        raise ValueError("Contract result missing, skipped or failed")
    expected = set(ids)
    groups = {n: set() for n in (1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12)}
    rows = {}
    for case in cases:
        if "harness_contract." not in case.get("classname", ""):
            continue
        match = re.fullmatch(
            r"(test_hp\d+\w*)\[plugin=([^\]]+)\]", case.get("name", "")
        )
        if not match:
            continue
        test, plugin = match.groups()
        plugins = rows.setdefault(test, set())
        if plugin in plugins:
            raise ValueError(f"Repeated contract {test}[{plugin}]")
        plugins.add(plugin)
        for group in re.findall(r"_hp(\d+)", test):
            groups[int(group)].add(plugin)
    for name, found in {**rows, **groups}.items():
        if found != expected:
            raise ValueError(f"Contract {name} ID mismatch {sorted(expected ^ found)}")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
    from conftest import EXTENDED

    verify(ElementTree.parse(sys.argv[1]), EXTENDED.ids)
