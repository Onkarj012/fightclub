from __future__ import annotations

import argparse
import json
from collections import defaultdict
from itertools import combinations
from pathlib import Path

from fightclub.engine import Game

ROOT = Path(__file__).resolve().parents[1]
NAMES = ("opus", "sol", "grok", "neon", "haiku")
MATCHES_PER_PAIR = 20


def run_round(round_number: int) -> dict:
    replays = ROOT / "results" / "replays" / f"round-{round_number}"
    replays.mkdir(parents=True, exist_ok=True)
    matches = []
    failures = []
    score = defaultdict(lambda: {"wins": 0, "draws": 0, "losses": 0, "points": 0, "territory": 0, "against": 0})
    for pair_index, (left, right) in enumerate(combinations(NAMES, 2)):
        for index in range(MATCHES_PER_PAIR):
            if index % 2:
                first, second = right, left
            else:
                first, second = left, right
            seed = pair_index * MATCHES_PER_PAIR + index
            replay_file = replays / f"{left}-vs-{right}-{index + 1:02d}.json"
            result = Game.new(seed).play(ROOT / "bots" / first / f"r{round_number}.py", ROOT / "bots" / second / f"r{round_number}.py", replay_file)
            row = {"round": round_number, "match": replay_file.stem, "players": [first, second], **result}
            matches.append(row)
            failures.extend({**failure, "match": replay_file.name} for failure in result["failures"])
            for player, value, other in ((first, result["scores"][0], result["scores"][1]), (second, result["scores"][1], result["scores"][0])):
                score[player]["territory"] += value
                score[player]["against"] += other
                if result["winner"] is None:
                    score[player]["draws"] += 1
                    score[player]["points"] += 1
                elif (result["winner"] == 0) == (player == first):
                    score[player]["wins"] += 1
                    score[player]["points"] += 3
                else:
                    score[player]["losses"] += 1
            if len(matches) % 10 == 0:
                print(f"round {round_number}: {len(matches)}/200 matches", flush=True)
    standings = []
    for name in NAMES:
        row = score[name]
        total = row["wins"] + row["draws"] + row["losses"]
        standings.append({"name": name, **row, "win_rate": round((row["wins"] + row["draws"] / 2) / total, 4), "territory_diff": row["territory"] - row["against"]})
    standings.sort(key=lambda row: (-row["points"], -row["territory_diff"], -row["territory"], row["name"]))
    payload = {"round": round_number, "matches": matches, "standings": standings, "failures": failures}
    (ROOT / "results" / f"round-{round_number}.json").write_text(json.dumps(payload, indent=2))
    print(json.dumps({"round": round_number, "standings": standings, "failures": len(failures)}, indent=2), flush=True)
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one complete Fightclub round robin")
    parser.add_argument("round", type=int, choices=range(11))
    args = parser.parse_args()
    run_round(args.round)


if __name__ == "__main__":
    main()
