from types import SimpleNamespace

import pytest

from scripts import ci_shard


def select(shard, names):
    items = [SimpleNamespace(nodeid=name) for name in names]
    omitted = []
    config = SimpleNamespace(getoption=lambda _: shard, hook=SimpleNamespace(
        pytest_deselected=lambda items: omitted.extend(items)))
    ci_shard.pytest_collection_modifyitems(config, items)
    assert sorted(item.nodeid for item in items + omitted) == sorted(names)
    return [item.nodeid for item in items]


def test_ci_shards_partition_files_without_reordering_or_splitting_parameters():
    names = ["c.py::test_one", "b.py::test_x[1]", "b.py::test_x[2]", "a.py::test_one"]
    assert select(None, names) == names
    first = select("1/2", names)
    second = select("2/2", names)
    assert first == [names[0], names[3]]
    assert second == names[1:3]
    assert select("2/2", names[::-1]) == second[::-1]
    assert sorted(first + second) == sorted(names)


@pytest.mark.parametrize("shard", ["0/6", "7/6", "1/0", "2", "1/2/3", "a/b"])
def test_ci_rejects_invalid_shard(shard):
    with pytest.raises(pytest.UsageError, match="--ci-shard"):
        select(shard, [])
