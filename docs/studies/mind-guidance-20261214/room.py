"""Build an offline A/B playable gallery with its own ballots and arm labels."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from generate import ARMS, DATA
from report import validate
from gallery import main


if __name__ == "__main__":
    main(root=DATA, book=HERE, arms=ARMS, validate=validate, study="mind-guidance-20261214")
