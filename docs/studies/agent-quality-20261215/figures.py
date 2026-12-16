"""Create a compact mobile filmstrip. Preserve the full viewport in each image."""
import argparse
import sys
from pathlib import Path
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parent))
from probe import ARCHIVE, read, sha


def build(work, path):
    frames = read(work / "frames.json")
    pairs = []
    for case in ("tram1", "cloud2", "snow1", "pond1"):
        pair = []
        for arm in ("mind", "codex"):
            trial = ARCHIVE / arm / case / "proof/390-0"
            entry = read(trial / "checks.json")
            frame = entry["attempts"][entry["measured"]]["frames"]["play-0-0"]
            file = trial / str(entry["measured"]) / frame["file"]
            assert sha(file) == frame["sha256"]
            pair.append(file)
        pairs.append(pair)
    for choice in ("2", "1"):
        for stage in ("early", "late"):
            pair = []
            for arm in ("mind", "codex"):
                row, = [row for row in frames if row["action"] == choice and row["width"] == 390
                        and row["arm"] == arm]
                frame = row["frames"][stage]
                file = work / frame["file"]
                assert sha(file) == frame["sha256"]
                pair.append(file)
            pairs.append(pair)
    result = Image.new("RGB", (390 * 2 * len(pairs), 844))
    for i, pair in enumerate(pairs):
        for j, file in enumerate(pair):
            with Image.open(file) as picture:
                assert picture.size == (390, 844)
                result.paste(picture, ((2*i+j)*390, 0))
    with path.open("xb") as stream:
        result.save(stream, format="WEBP", quality=86, method=5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.directory, args.output)
