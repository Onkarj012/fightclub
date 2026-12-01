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
        position = unit["x"], unit["y"]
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
NEARBY = tuple(
    set(ADJACENT[cell]).union(*(ADJACENT[step] for step in ADJACENT[cell])) - {cell}
    for cell in BOARD
)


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
    start: int, blocked: set[int], reserved: set[int], limit: int
) -> Iterator[tuple[int, int, int]]:
    if limit < 1:
        return

    queue = deque(
        (step, 1, step)
        for step in ADJACENT[start]
        if step not in blocked and step not in reserved
    )
    visited = blocked | {start} | {step for step, _, _ in queue}
    while queue:
        cell, steps, first = queue.popleft()
        yield cell, steps, first
        if steps == limit:
            continue
        for step in ADJACENT[cell]:
            if step not in visited:
                visited.add(step)
                queue.append((step, steps + 1, first))


def choose_spawn(
    support: set[int],
    unavailable: set[int],
    destinations: set[int],
    owners: list[int],
    values: list[float],
    opening_bias: list[float],
    turns_left: int,
) -> int | None:
    candidates = {step for cell in support for step in ADJACENT[cell]} - unavailable
    best_cell = None
    best_score = -1.0
    for cell in sorted(candidates):
        adjacent = set(ADJACENT[cell]) - unavailable
        local = adjacent | {cell}
        if turns_left >= 14:
            local.update(step for neighbor in adjacent for step in ADJACENT[neighbor]
                         if step not in unavailable)

        if turns_left < 24:
            claimable = sum(owners[step] != HIDDEN and values[step] > 0 for step in local)
            if claimable < 3:
                continue

        local_value = sum(values[step] / (1 + distance(cell, step)) for step in local)
        spacing = min(distance(cell, other) for other in destinations)
        score = values[cell] + 0.65 * local_value + 0.16 * min(spacing, 5) + opening_bias[cell]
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
    fog_value = max(0.12, min(1.2, 0.75 * (1 - hidden_own) + 0.65 * hidden_rival))
    cell_value = {player: 0.0, rival: 2.1, NEUTRAL: 1.0, HIDDEN: fog_value}
    values = [cell_value[owner] for owner in owners]
    opening = max(0, 45 - turn) / 45
    forward = [sum(coordinates(cell)) / (2 * (SIZE - 1)) for cell in BOARD]
    opening_bias = [opening * (1 - fraction if player else fraction) for fraction in forward]

    attacks = match_attacks(friendly, enemy, owned)
    occupied = set(friendly) | set(enemy)
    current_danger = {step for cell in enemy for step in ADJACENT[cell]}
    surviving_enemy = enemy.keys() - attacks.values()
    danger = {step for cell in surviving_enemy for step in ADJACENT[cell]}
    enemy_moves = danger - occupied
    pressure = {step for cell in enemy_moves for step in ADJACENT[cell]} - danger
    blocked = occupied | danger | pressure

    local_values = [
        0.0 if cell in danger else values[cell] * 0.35 if cell in pressure else values[cell]
        for cell in BOARD
    ]
    opportunity = [
        values[cell] * (1 + 0.55 * opening_bias[cell])
        + 0.07 * sum(local_values[step] for step in NEARBY[cell])
        for cell in BOARD
    ]

    coverage = [3] * AREA
    reserved: set[int] = set()
    claims: set[int] = set()
    destinations = set(friendly)

    def mark_target(cell: int) -> None:
        coverage[cell] = 0
        for step in NEARBY[cell]:
            coverage[step] = min(coverage[step], 2)
        for step in ADJACENT[cell]:
            coverage[step] = min(coverage[step], 1)

    def claim(cell: int, unit: int) -> None:
        actions.append({"unit": unit, "type": "claim"})
        if cell not in current_danger:
            claims.add(cell)
        mark_target(cell)

    def route_value(cell: int, steps: int) -> float:
        return opportunity[cell] * (0.62 + 0.13 * coverage[cell]) / (steps + 1)

    movers = []
    for cell, unit in friendly.items():
        if cell in attacks:
            actions.append({"unit": unit, "type": "attack", "target": enemy[attacks[cell]]})
        elif cell not in owned and cell not in current_danger and (
            cell not in pressure or owners[cell] == rival or turns_left <= 4
        ):
            claim(cell, unit)
        else:
            movers.append(cell)

    for cell in sorted(movers, key=lambda cell: (cell not in pressure, cell if player == 0 else -cell)):
        unit = friendly[cell]
        best = None
        best_score = 0.0
        for target, steps, first in routes(cell, blocked, reserved, turns_left - 1):
            if coverage[target] and values[target]:
                candidate_score = route_value(target, steps)
                if candidate_score > best_score:
                    best = target, first
                    best_score = candidate_score

        if cell not in owned and cell not in current_danger and best_score < 0.65:
            claim(cell, unit)
            continue

        if turns_left >= 2:
            # A safe move normally beats a chase that can turn into a trade.
            risk_discount = 0.42 if score < rival_score else 0.23
            for step in ADJACENT[cell]:
                if (step in pressure and step not in occupied and step not in reserved
                        and owners[step] != HIDDEN and coverage[step] and values[step]):
                    candidate_score = risk_discount * values[step] / 2
                    if candidate_score > best_score:
                        best = step, step
                        best_score = candidate_score

        if best is None:
            if cell not in owned:
                claim(cell, unit)
            continue

        target, first = best
        mark_target(target)
        reserved.add(first)
        destinations.remove(cell)
        destinations.add(first)
        actions.append({"unit": unit, "type": "move", "to": coordinates(first)})

    if len(friendly) < UNIT_LIMIT and turns_left >= 9:
        support = (owned - enemy.keys()) | claims
        if len(support) >= 2:
            unavailable = blocked | reserved | {cell for cell in BOARD if owners[cell] == HIDDEN}
            spawn = choose_spawn(support, unavailable, destinations, owners, values,
                                 opening_bias, turns_left)
            if spawn is not None:
                result["spawn"] = coordinates(spawn)
    return result


if __name__ == "__main__":
    json.dump(choose_orders(json.load(sys.stdin)), sys.stdout)
