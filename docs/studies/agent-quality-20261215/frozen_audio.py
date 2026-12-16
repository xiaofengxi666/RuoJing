"""Run the two audio plans using the archived implementation and unedited game files."""
import asyncio
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
snapshot = HERE.parents[2] / ".validation/rq02/mind/source"
sys.path[:0] = [str(snapshot / "core"), str(HERE)]
from ruojing import playtesting
from ruojing.web_quality_benchmark import source_hash
from probe import audio, read


def main():
    assert Path(playtesting.__file__).resolve() == snapshot / "core/ruojing/playtesting.py"
    expected = json.loads((HERE / "evidence.json").read_bytes())["protocol"]["mind"]
    assert source_hash(snapshot) == expected
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=False)
    asyncio.run(audio(out))
    assert source_hash(snapshot) == expected
    results = read(out / "audio.json")
    for row in results["rows"]:
        assert row["passed"] == (row["variant"] == "extra_input") and row["main_checks"] == 14
    print("Same contrast with frozen source", expected)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    main()
