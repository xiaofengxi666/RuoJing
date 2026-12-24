"""Opt-in pytest plugin for splitting the collected CI suite by source file."""

import pytest


def pytest_addoption(parser):
    parser.addoption("--ci-shard", metavar="INDEX/TOTAL", help="Run one 1-based CI shard")


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    shard = config.getoption("--ci-shard")
    if shard is None:
        return
    try:
        index, total = map(int, shard.split("/"))
        if not 1 <= index <= total:
            raise ValueError
    except ValueError:
        raise pytest.UsageError("--ci-shard expects INDEX/TOTAL with 1 <= INDEX <= TOTAL") from None

    # Keep module fixtures together. Sort relative paths so checkout roots,
    # collection order and parametrized test names cannot affect assignment.
    def module(item):
        return item.nodeid.split("::", 1)[0]

    paths = sorted({module(item) for item in items})
    selected = set(paths[index - 1::total])
    keep, omitted = [], []
    for item in items:
        (keep if module(item) in selected else omitted).append(item)
    items[:] = keep
    config.hook.pytest_deselected(items=omitted)
