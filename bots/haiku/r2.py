"""Fightclub round 2 bot.

Units walk toward the cell that gains the most score per step. Taking a cell from
the enemy swings the score twice, so enemy-owned cells are worth more than neutral
ones. Cells we cannot see are worth less, since we may already own them. Each unit
attacks an adjacent visible enemy first, claims the cell under it when that cell is
not ours, and otherwise walks toward its best goal while staying out of cells next
to visible enemies when a safe path exists. We spawn one unit on our frontier while
enough turns remain for it to pay back its cost.
"""

from __future__ import annotations

import json
import sys
from collections import deque
from dataclasses import dataclass
from typing import Any

SIZE = 15
ROUNDS = 200
MAX_UNITS = 6
SPAWN_COST = 2
# A new unit needs a few turns to claim enough cells to repay the two claims it costs.
SPAWN_MIN_TURNS_LEFT = 10
# Keep at least one claim after paying the spawn cost.
SPAWN_MIN_SCORE = SPAWN_COST + 1

VALUE_UNSEEN = 0.5
VALUE_NEUTRAL = 1.0
VALUE_ENEMY = 2.0

Cell = tuple[int, int]


@dataclass(frozen=True)
class View:
    owner: int | None
    visible: bool


def parse_pos(raw: Any) -> Cell:
    if isinstance(raw, list) and len(raw) == 2 and all(isinstance(v, int) for v in raw):
        return (raw[0], raw[1])
    if isinstance(raw, dict) and isinstance(raw.get("x"), int) and isinstance(raw.get("y"), int):
        return (raw["x"], raw["y"])
    raise ValueError(f"unrecognized position: {raw!r}")


def parse_board(raw: Any) -> dict[Cell, View]:
    if not isinstance(raw, list) or len(raw) != SIZE:
        raise ValueError("cells must have 15 rows")
    board: dict[Cell, View] = {}
    for y, row in enumerate(raw):
        if not isinstance(row, list) or len(row) != SIZE:
            raise ValueError("cells must have 15 columns")
        for x, cell in enumerate(row):
            owner = cell["owner"]
            visible = cell["visible"]
            if owner is not None and not isinstance(owner, int):
                raise ValueError(f"bad owner: {owner!r}")
            if not isinstance(visible, bool):
                raise ValueError(f"bad visible flag: {visible!r}")
            board[(x, y)] = View(owner, visible)
    return board


def neighbors(c: Cell) -> list[Cell]:
    x, y = c
    candidates = [(x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)]
    return [(nx, ny) for nx, ny in candidates if 0 <= nx < SIZE and 0 <= ny < SIZE]


def value_of(board: dict[Cell, View], cell: Cell, me: int) -> float:
    view = board[cell]
    if not view.visible:
        return VALUE_UNSEEN
    if view.owner == me:
        return 0.0
    if view.owner is None:
        return VALUE_NEUTRAL
    return VALUE_ENEMY


def best_step(start: Cell, blocked: set[Cell], board: dict[Cell, View], me: int) -> Cell | None:
    """Return the first step toward the cell with the most value per turn of travel."""
    dist: dict[Cell, int] = {start: 0}
    first: dict[Cell, Cell] = {}
    queue = deque([start])
    best_rate = 0.0
    best: Cell | None = None
    while queue:
        current = queue.popleft()
        if current != start:
            rate = value_of(board, current, me) / (dist[current] + 1)
            if rate > best_rate:
                best_rate = rate
                best = first[current]
        for nxt in neighbors(current):
            if nxt in dist or nxt in blocked:
                continue
            dist[nxt] = dist[current] + 1
            first[nxt] = nxt if current == start else first[current]
            queue.append(nxt)
    return best


def plan_step(
    start: Cell, blocked: set[Cell], danger: set[Cell], board: dict[Cell, View], me: int
) -> Cell | None:
    return best_step(start, blocked | danger, board, me) or best_step(start, blocked, board, me)


def pick_spawn(
    board: dict[Cell, View], me: int, occupied: set[Cell], danger: set[Cell]
) -> Cell | None:
    options = {
        nxt
        for cell, view in board.items()
        if view.owner == me
        for nxt in neighbors(cell)
        if nxt not in occupied and value_of(board, nxt, me) > 0
    }
    if not options:
        return None
    return min(options, key=lambda c: (c in danger, -value_of(board, c, me), c))


def decide(state: dict[str, Any]) -> dict[str, Any]:
    me = int(state["player"])
    turn = int(state["turn"])
    scores: list[int] = state["scores"]
    board = parse_board(state["cells"])
    my_units = sorted((int(u["id"]), parse_pos(u["position"])) for u in state["units"])
    enemies: dict[Cell, int] = {
        parse_pos(u["position"]): int(u["id"]) for u in state["visible_units"] if u["owner"] != me
    }
    danger = {n for e in enemies for n in neighbors(e)}
    occupied = set(enemies) | {pos for _, pos in my_units}
    # Start cells and chosen destinations are off limits for everyone else this round.
    blocked = set(occupied)

    actions: list[dict[str, Any]] = []
    result: dict[str, Any] = {"actions": actions}

    can_spawn = (
        len(my_units) < MAX_UNITS
        and scores[me] >= SPAWN_MIN_SCORE
        and ROUNDS - turn >= SPAWN_MIN_TURNS_LEFT
    )
    if can_spawn:
        spawn = pick_spawn(board, me, occupied, danger)
        if spawn is not None:
            blocked.add(spawn)
            result["spawn"] = list(spawn)

    # One attack kills a unit, so a second unit next to the same enemy does something else.
    attacked: set[Cell] = set()
    for uid, pos in my_units:
        target = next((n for n in neighbors(pos) if n in enemies and n not in attacked), None)
        if target is not None:
            attacked.add(target)
            actions.append({"unit": uid, "type": "attack", "target": enemies[target]})
        elif value_of(board, pos, me) > 0:
            actions.append({"unit": uid, "type": "claim"})
        else:
            step = plan_step(pos, blocked, danger, board, me)
            if step is not None:
                blocked.add(step)
                actions.append({"unit": uid, "type": "move", "to": list(step)})

    return result


def main() -> None:
    try:
        result = decide(json.load(sys.stdin))
    except (ValueError, KeyError, TypeError, IndexError):
        result = {"actions": []}
    sys.stdout.write(json.dumps(result))


if __name__ == "__main__":
    main()
