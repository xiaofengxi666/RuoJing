"""按 protocol.md 复算《云邮局》首步代价。只用标准库，结果写到标准输出。"""
import json
from collections import Counter, defaultdict
from itertools import product

DELIVER, REFUEL = 0, 1


def legal(actions):
    fuel = 1
    for action in actions:
        if action == DELIVER:
            if fuel == 0:
                return False
            fuel -= 1
        else:
            fuel = min(2, fuel + 1)
    return True


ROUTES = [path for path in product((DELIVER, REFUEL), repeat=5) if legal(path)]


def totals(load):
    """分别固定首投、首补，后四步取所有合法走法的最高总数。"""
    best = [0, 0]
    for path in ROUTES:
        score = sum(n for n, action in zip(load, path) if action == DELIVER)
        best[path[0]] = max(best[path[0]], score)
    return tuple(best)


def check_explanation(old, test, policy):
    """用枚举结果核实事后推导。只读取已冻结的预告策略。"""
    for samples in (old, test):
        for (a, b, c, d, e), pair in samples.items():
            common = max(c, d) + e
            assert pair == (a + common, max(b + common, c + d))
            assert pair[0] - pair[1] == a - max(b, min(c, d) - e)
    misses = Counter()
    for load, pair in test.items():
        loss = max(pair) - pair[policy[signal(load)]]
        if loss:
            a, _, c, d, e = load
            misses[a, min(c, d) - e, loss] += 1
    assert misses == {(4, 5, 1): 12, (4, 6, 2): 4, (5, 6, 1): 5}


def baseline(load):
    return load[:2]


def signal(load):
    a, b, c, d, e = load
    return a, b, min(c, d) - e >= 3


def fit(train, observe):
    costs = defaultdict(lambda: [0, 0])
    for load, pair in train.items():
        group = costs[observe(load)]
        for action in (DELIVER, REFUEL):
            group[action] += max(pair) - pair[action]
    return {key: DELIVER if t <= b else REFUEL for key, (t, b) in costs.items()}


def evaluate(samples, policies):
    report = {"count": len(samples)}
    losses = {}
    for observe, table in policies.items():
        fallback = 0
        arm = {}
        for load, pair in samples.items():
            key = observe(load)
            if key in table:
                action = table[key]
            else:
                fallback += 1
                action = DELIVER if load[0] >= load[1] else REFUEL
            arm[load] = max(pair) - pair[action]
        losses[observe] = arm
        loss = sum(arm.values())
        report[observe.__name__] = dict(mean_loss=loss / len(samples), loss=loss,
                                        wrong=sum(x > 0 for x in arm.values()), worst=max(arm.values()),
                                        fallback=fallback)
    delta = [losses[baseline][load] - losses[signal][load] for load in samples]
    report.update(mean_saved=sum(delta) / len(samples), better=sum(x > 0 for x in delta),
                  equal=delta.count(0), worse=sum(x < 0 for x in delta))
    return report


def main():
    assert len(ROUTES) == 19
    original = (1, 5, 2, 4, 1)
    assert totals(original) == (6, 10)
    assert totals((2, 1, 2, 4, 1)) == (7, 6)
    assert totals((2, 1, 4, 4, 1)) == (7, 8)
    old = {x: totals(x) for x in product(range(1, 7), repeat=5)}
    train = {x: pair for x, pair in old.items() if max(x) <= 5}
    legacy = {x: pair for x, pair in old.items() if max(x) == 6}
    policies = {observe: fit(train, observe) for observe in (baseline, signal)}
    assert len(policies[baseline]) == 25 and len(policies[signal]) == 50
    assert all(table[observe(original)] == REFUEL for observe, table in policies.items())

    test = {ab + cde: totals(ab + cde)
            for ab in product(range(1, 6), repeat=2)
            for cde in product(range(1, 8), repeat=3) if 7 in cde}
    assert (len(train), len(legacy), len(test)) == (3125, 4651, 3175)
    assert test.keys().isdisjoint(old)
    # 同一条预告仍可能对应相反的最优首步。
    x, y = (4, 1, 7, 4, 1), (4, 1, 7, 7, 1)
    assert signal(x) == signal(y) and test[x] == (12, 11) and test[y] == (12, 14)

    sets = dict(train=train, legacy=legacy, test=test)
    results = {name: evaluate(data, policies) for name, data in sets.items()}
    check_explanation(old, test, policies[signal])
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
