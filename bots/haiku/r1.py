"""Fightclub round 1 bot.

Each unit attacks an adjacent enemy unit, claims its cell when it does not own it,
and otherwise walks toward the nearest cell we do not own. Steps avoid cells next
to visible enemies when a safe path exists. We spawn one unit on our frontier when
we can afford it.
"""

from __future__ import annotations

import json
import sys
from collections import deque
from typing import Any

SIZE = 15
MAX_UNITS = 6
SPAWN_COST = 2
# Keep a margin so a spawn never leaves us with zero claims.
SPAWN_MIN_SCORE = SPAWN_COST + 2

Cell = tuple[int, int]


def parse_pos(raw: Any) -> Cell:
    if isinstance(raw, list) and len(raw) == 2 and all(isinstance(v, int) for v in raw):
        return (raw[0], raw[1])
    if isinstance(raw, dict) and isinstance(raw.get("x"), int) and isinstance(raw.get("y"), int):
        return (raw["x"], raw["y"])
    raise ValueError(f"unrecognized position: {raw!r}")


def neighbors(c: Cell) -> list[Cell]:
    x, y = c
    candidates = [(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)]
    return [(nx, ny) for nx, ny in candidates if 0 <= nx < SIZE and 0 <= ny < SIZE]


def first_step(start: Cell, blocked: set[Cell], is_goal: Any) -> Cell | None:
    """Return the first cell on a shortest unblocked path from start to a goal cell."""
    parent: dict[Cell, Cell] = {}
    seen = {start}
    queue = deque([start])
    while queue:
        current = queue.popleft()
        if current != start and is_goal(current):
            step = current
            while parent[step] != start:
                step = parent[step]
            return step
        for nxt in neighbors(current):
            if nxt not in seen and nxt not in blocked:
                seen.add(nxt)
                parent[nxt] = current
                queue.append(nxt)
    return None


def decide(state: dict[str, Any]) -> dict[str, Any]:
    me = int(state["player"])
    cells: list[list[dict[str, Any]]] = state["cells"]
    my_units = [(int(u["id"]), parse_pos(u["position"])) for u in state["units"]]
    enemy_ids: dict[Cell, int] = {
        parse_pos(u["position"]): int(u["id"]) for u in state["visible_units"] if u["owner"] != me
    }
    enemies = set(enemy_ids)
    occupied = enemies | {pos for _, pos in my_units}
    # An enemy hits any of our units that starts next to it, so stepping there is risky.
    danger = {n for e in enemies for n in neighbors(e)}

    def is_mine(c: Cell) -> bool:
        x, y = c
        return cells[y][x]["owner"] == me

    def unclaimed(c: Cell) -> bool:
        return not is_mine(c)

    actions: list[dict[str, Any]] = []
    # Destinations chosen this round count as occupied, so two of our units never pick one cell.
    blocked = set(occupied)
    # One attack kills a unit, so a second unit next to the same enemy does something else.
    attacked: set[Cell] = set()
    for uid, pos in my_units:
        targets = [n for n in neighbors(pos) if n in enemy_ids and n not in attacked]
        if targets:
            attacked.add(targets[0])
            actions.append({"unit": uid, "type": "attack", "target": enemy_ids[targets[0]]})
        elif unclaimed(pos):
            actions.append({"unit": uid, "type": "claim"})
        else:
            step = first_step(pos, blocked | danger, unclaimed) or first_step(pos, blocked, unclaimed)
            if step is not None:
                blocked.add(step)
                actions.append({"unit": uid, "type": "move", "to": list(step)})

    result: dict[str, Any] = {"actions": actions}

    scores: list[int] = state["scores"]
    if len(my_units) < MAX_UNITS and scores[me] >= SPAWN_MIN_SCORE:
        my_cells = [(x, y) for y in range(SIZE) for x in range(SIZE) if is_mine((x, y))]
        frontier = sorted(
            {n for c in my_cells for n in neighbors(c) if n not in blocked and not is_mine(n)},
            key=lambda n: (n in danger, n),
        )
        if frontier:
            result["spawn"] = list(frontier[0])

    return result


def main() -> None:
    try:
        result = decide(json.load(sys.stdin))
    except (ValueError, KeyError, TypeError, IndexError):
        result = {"actions": []}
    sys.stdout.write(json.dumps(result))


if __name__ == "__main__":
    main()
