from __future__ import annotations

import argparse
from pathlib import Path

from fightclub.engine import Game


def main() -> None:
    parser = argparse.ArgumentParser(description="Play one Fightclub match")
    parser.add_argument("bot0", type=Path)
    parser.add_argument("bot1", type=Path)
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    result = Game.new().play(args.bot0, args.bot1, args.replay)
    print(f"Result: {result['scores'][0]}-{result['scores'][1]} (winner={result['winner']}, failures={len(result['failures'])})")


if __name__ == "__main__":
    main()
