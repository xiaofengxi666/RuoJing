import json

from ruojing.playtest_cli import main


def test_batch_and_solver_use_paired_seeds_and_leave_config_untouched(tmp_path, capsys):
    src = tmp_path / "src"
    src.mkdir()
    (src / "rules.js").write_text("""
export function createState(seed, config) {
  return {seed, capacity: config.capacity, phase: null};
}
export function step(state, action) {
  const phase = state.capacity + action.skill > state.seed % 4 ? 'win' : 'lose';
  return {...state, phase, roll: action.roll};
}
""", encoding="utf-8")
    config = src / "rules.json"
    config.write_text('{"capacity": 1}', encoding="utf-8")
    playtests = tmp_path / "playtests"
    playtests.mkdir()
    (playtests / "bots.js").write_text("""
({
  chooseAction(view, profile, random) {
    view.capacity = 0;
    return {skill: profile === 'skilled' ? 1 : 0, roll: random()};
  },
  outcome(view) { return view.phase; }
})
""", encoding="utf-8")
    plan = dict(seed=4294967293, seeds=1024, max_steps=2, profiles={"novice": [0.60, 0.75], "skilled": [0.90, 1.00]},
                parameters={"capacity": [3, 4]})
    plan_path = playtests / "balance.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")

    def invoke(command):
        assert main([command, "--game", str(tmp_path)]) == 0
        return json.loads(capsys.readouterr().out)

    batch = invoke("batch")
    solved = invoke("solve")
    repeated = invoke("solve")
    assert solved["episodes"] == 6144 and batch["episodes"] == 2048
    assert solved["baseline"] == batch["baseline"]
    assert solved["best"] == repeated["best"] and solved["best"]["targets_met"]
    assert solved["best"]["profiles"]["novice"]["win_rate"] == 0.75
    assert solved["best"]["profiles"]["skilled"]["win_rate"] == 1
    assert solved["diff"] == [dict(file="src/rules.json", key="capacity", before=1, after=3)]
    assert config.read_text(encoding="utf-8") == '{"capacity": 1}'

    plan["seeds"] = 4096
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    assert main(["solve", "--game", str(tmp_path)]) == 2
    assert "8192" in capsys.readouterr().err
