import json
import sys
from collections import deque
from collections.abc import Iterator
from typing import Literal, TypedDict


SIZE = 15
AREA = SIZE * SIZE
BOARD = range(AREA)
HIDDEN = -2
NEUTRAL = -1
UNIT_LIMIT = 6


class Unit(TypedDict, total=False):
    id: int
    owner: int
    position: list[int]
    pos: list[int]
    x: int
    y: int


class Cell(TypedDict):
    owner: int | None
    visible: bool


class State(TypedDict):
    player: int
    turn: int
    units: list[Unit]
    visible_units: list[Unit]
    cells: list[list[Cell]]
    scores: list[int] | dict[str, int]


class Action(TypedDict, total=False):
    unit: int
    type: Literal["attack", "claim", "move"]
    target: int
    to: tuple[int, int]


class Orders(TypedDict, total=False):
    actions: list[Action]
    spawn: tuple[int, int]


def coordinates(cell: int) -> tuple[int, int]:
    return cell % SIZE, cell // SIZE


def unit_cell(unit: Unit) -> int:
    position = unit.get("position", unit.get("pos"))
    if position is None:
        return unit["y"] * SIZE + unit["x"]
    x, y = position
    return y * SIZE + x


def neighbors(cell: int) -> tuple[int, ...]:
    x, y = coordinates(cell)
    return tuple(
        ny * SIZE + nx
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1))
        if 0 <= nx < SIZE and 0 <= ny < SIZE
    )


ADJACENT = tuple(neighbors(cell) for cell in BOARD)


def distance(first: int, second: int) -> int:
    x, y = coordinates(first)
    other_x, other_y = coordinates(second)
    return abs(x - other_x) + abs(y - other_y)


def match_attacks(
    friendly: dict[int, int], enemy: dict[int, int], owned: set[int]
) -> dict[int, int]:
    targets = {cell: [step for step in ADJACENT[cell] if step in enemy] for cell in friendly}
    attackers: dict[int, int] = {}

    def assign(cell: int, seen: set[int]) -> bool:
        for target in targets[cell]:
            if target in seen:
                continue
            seen.add(target)
            if target not in attackers or assign(attackers[target], seen):
                attackers[target] = cell
                return True
        return False

    for cell in sorted(friendly, key=lambda cell: (len(targets[cell]), cell not in owned)):
        assign(cell, set())
    return {cell: target for target, cell in attackers.items()}


def routes(
    start: int, blocked: set[int], reserved: set[int], pressure: set[int], limit: int
) -> Iterator[tuple[int, int, int]]:
    if limit < 1:
        return

    first_steps = sorted(
        (step for step in ADJACENT[start] if step not in blocked and step not in reserved),
        key=pressure.__contains__,
    )
    queue = deque((step, 1, step) for step in first_steps)
    visited = blocked | {start} | set(first_steps)
    while queue:
        cell, steps, first = queue.popleft()
        yield cell, steps, first
        if steps < limit:
            for step in ADJACENT[cell]:
                if step not in visited:
                    visited.add(step)
                    queue.append((step, steps + 1, first))


def choose_spawn(
    support: set[int],
    unavailable: set[int],
    destinations: set[int],
    pressure: set[int],
    values: list[float],
    forward: list[float],
    turns_left: int,
) -> int | None:
    candidates = {step for cell in support for step in ADJACENT[cell]} - unavailable
    best_cell = None
    best_score = 0.0
    for cell in sorted(candidates):
        adjacent = [step for step in ADJACENT[cell] if step not in unavailable]
        adjacent_value = sum(values[step] for step in adjacent)
        if turns_left < 16 and values[cell] + adjacent_value < 3:
            continue
        spacing = min(distance(cell, other) for other in destinations)
        score = (
            values[cell] + 0.55 * adjacent_value + 0.14 * min(spacing, 5)
            + forward[cell] - 0.9 * (cell in pressure)
        )
        if score > best_score:
            best_cell, best_score = cell, score
    return best_cell


def choose_orders(state: State) -> Orders:
    player = state["player"]
    rival = 1 - player
    turn = state["turn"]
    turns_left = max(1, 200 - turn)
    friendly = {unit_cell(unit): unit["id"] for unit in state["units"]}
    actions: list[Action] = []
    result: Orders = {"actions": actions}
    if not friendly:
        return result

    enemy = {
        unit_cell(unit): unit["id"]
        for unit in state["visible_units"]
        if unit["owner"] == rival
    }
    owners = [
        HIDDEN if not cell["visible"] else NEUTRAL if cell["owner"] is None else cell["owner"]
        for row in state["cells"]
        for cell in row
    ]
    owned = {cell for cell in BOARD if owners[cell] == player}
    scores = state["scores"]
    if isinstance(scores, dict):
        score = scores.get(str(player), len(owned))
        rival_score = scores.get(str(rival), owners.count(rival))
    else:
        score, rival_score = scores[player], scores[rival]

    fog_count = max(1, owners.count(HIDDEN))
    hidden_own = max(0, score - len(owned)) / fog_count
    hidden_rival = max(0, rival_score - owners.count(rival)) / fog_count
    fog_value = max(0.10, min(0.85, 0.65 * (1 - hidden_own) + 0.35 * hidden_rival))
    value_by_owner = {player: 0.0, rival: 2.1, NEUTRAL: 1.0, HIDDEN: fog_value}
    values = [value_by_owner[owner] for owner in owners]

    attacks = match_attacks(friendly, enemy, owned)
    occupied = set(friendly) | set(enemy)
    threatened = {step for cell in enemy for step in ADJACENT[cell]}
    surviving_enemy = enemy.keys() - attacks.values()
    danger = {step for cell in surviving_enemy for step in ADJACENT[cell]}
    enemy_moves = danger - occupied
    pressure = {step for cell in enemy_moves for step in ADJACENT[cell]} - danger
    blocked = occupied | danger

    opening = max(0, 40 - turn) / 40
    forward = []
    for cell in BOARD:
        x, y = coordinates(cell)
        progress = (x + y) if player == 0 else (2 * (SIZE - 1) - x - y)
        interior = min(x, y, SIZE - 1 - x, SIZE - 1 - y)
        forward.append(opening * (0.025 * progress + 0.055 * interior))

    opportunity = [
        values[cell] * (1 + forward[cell])
        + 0.11 * sum(values[step] for step in ADJACENT[cell] if step not in blocked)
        for cell in BOARD
    ]

    targets: set[int] = set()
    near_targets: set[int] = set()
    claims: set[int] = set()
    reserved: set[int] = set()
    challenged: set[int] = set()
    destinations = set(friendly)

    def mark_target(cell: int) -> None:
        targets.add(cell)
        near_targets.update(ADJACENT[cell])

    movers = []
    for cell, unit in friendly.items():
        if cell in attacks:
            actions.append({"unit": unit, "type": "attack", "target": enemy[attacks[cell]]})
        elif cell not in owned and cell not in threatened:
            # An enemy two steps away has to move before it can kill a claimant.
            actions.append({"unit": unit, "type": "claim"})
            claims.add(cell)
            mark_target(cell)
        else:
            movers.append(cell)

    for cell in sorted(movers, key=lambda spot: (spot not in threatened, spot not in pressure)):
        best_score = 0.0
        best_move: tuple[int, int] | None = None
        challenge: int | None = None
        for target, steps, first in routes(cell, blocked, reserved, pressure, turns_left - 1):
            if target in targets or not values[target]:
                continue
            candidate = opportunity[target] / (steps + 1)
            if target in near_targets:
                candidate *= 0.80
            if target in pressure:
                candidate *= 0.90
            if first in pressure:
                candidate *= 0.95
            if candidate > best_score:
                best_score = candidate
                best_move = target, first

        # A trade on our own ground can stop an isolated raider and leave room to respawn.
        if turns_left >= 8 and len(friendly) >= 3 and score >= 4:
            for step in ADJACENT[cell]:
                if step not in owned or step not in danger or step in occupied or step in reserved:
                    continue
                adjacent_enemy = [spot for spot in ADJACENT[step] if spot in surviving_enemy]
                if len(adjacent_enemy) != 1:
                    continue
                intruder = adjacent_enemy[0]
                if intruder not in owned or intruder in challenged:
                    continue
                nearby_territory = sum(spot in owned for spot in ADJACENT[intruder])
                candidate = 0.15 + 0.08 * nearby_territory
                if score < rival_score:
                    candidate += 0.13
                if candidate > best_score:
                    best_score = candidate
                    best_move = step, step
                    challenge = intruder

        if best_move is None:
            if cell not in owned:
                actions.append({"unit": friendly[cell], "type": "claim"})
            continue

        target, first = best_move
        if challenge is not None:
            challenged.add(challenge)
        mark_target(target)
        reserved.add(first)
        destinations.remove(cell)
        destinations.add(first)
        actions.append({"unit": friendly[cell], "type": "move", "to": coordinates(first)})

    if len(friendly) < UNIT_LIMIT and turns_left >= 8:
        contested = owned & enemy.keys()
        if score + len(claims) - len(contested) >= 2:
            support = (owned - contested) | claims
            unavailable = occupied | destinations | danger
            unavailable.update(cell for cell in BOARD if owners[cell] == HIDDEN)
            spawn = choose_spawn(support, unavailable, destinations,
                                 pressure, values, forward, turns_left)
            if spawn is not None:
                result["spawn"] = coordinates(spawn)

    return result


if __name__ == "__main__":
    json.dump(choose_orders(json.load(sys.stdin)), sys.stdout)
