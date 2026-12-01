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
ADVANCE_FROM_CORNER = tuple(sum(coordinates(cell)) / (2 * (SIZE - 1)) for cell in BOARD)
ADVANCE = (ADVANCE_FROM_CORNER, tuple(1 - fraction for fraction in ADVANCE_FROM_CORNER))


def distance(first: int, second: int) -> int:
    x, y = coordinates(first)
    other_x, other_y = coordinates(second)
    return abs(x - other_x) + abs(y - other_y)


def match_attacks(
    friendly: dict[int, int], enemy: dict[int, int], owned: set[int]
) -> dict[int, int]:
    adjacent_enemies = {
        cell: [step for step in ADJACENT[cell] if step in enemy] for cell in friendly
    }
    attackers = {}

    def assign(cell: int, seen: set[int]) -> bool:
        for target in adjacent_enemies[cell]:
            if target in seen:
                continue
            seen.add(target)
            if target not in attackers or assign(attackers[target], seen):
                attackers[target] = cell
                return True
        return False

    for cell in sorted(friendly, key=lambda cell: (len(adjacent_enemies[cell]), cell not in owned)):
        assign(cell, set())
    return {cell: enemy[target] for target, cell in attackers.items()}


def routes(
    start: int, blocked: set[int], reserved: set[int], max_steps: int
) -> Iterator[tuple[int, int, int]]:
    if max_steps < 1:
        return

    unavailable = blocked | reserved
    queue = deque((step, 1, step) for step in ADJACENT[start] if step not in unavailable)
    visited = blocked | {start} | {step for step, _, _ in queue}
    while queue:
        cell, steps, first = queue.popleft()
        yield cell, steps, first
        if steps == max_steps:
            continue
        for step in ADJACENT[cell]:
            if step not in visited:
                visited.add(step)
                queue.append((step, steps + 1, first))


def spawn_cell(
    owned: set[int],
    unavailable: set[int],
    pressure: set[int],
    friendly: set[int],
    value: list[float],
    growth: list[float],
    advance: tuple[float, ...],
) -> int | None:
    candidates = {step for cell in owned for step in ADJACENT[cell]} - unavailable
    if not candidates:
        return None

    def rank(cell: int) -> float:
        support = sum(step in owned for step in ADJACENT[cell])
        spacing = min((distance(cell, other) for other in friendly), default=4)
        return (
            value[cell] + 0.3 * growth[cell] + 0.15 * min(spacing, 5)
            + 0.18 * min(support, 3) - 0.8 * (cell in pressure) + 2 * advance[cell]
        )

    return max(sorted(candidates), key=rank)


def choose_orders(state: State) -> Orders:
    player = state["player"]
    turn = state["turn"]
    turns_left = max(1, 200 - turn)
    friendly = {unit_cell(unit): unit["id"] for unit in state["units"]}
    result: Orders = {"actions": []}
    if not friendly:
        return result

    enemy = {
        unit_cell(unit): unit["id"]
        for unit in state["visible_units"]
        if unit["owner"] != player
    }
    owners = [
        HIDDEN if not cell["visible"] else NEUTRAL if cell["owner"] is None else cell["owner"]
        for row in state["cells"]
        for cell in row
    ]
    owned = {cell for cell in BOARD if owners[cell] == player}
    scores = state["scores"]
    score = scores.get(str(player), len(owned)) if isinstance(scores, dict) else scores[player]
    hidden_count = owners.count(HIDDEN)
    hidden_own_share = max(0, score - len(owned)) / max(1, hidden_count)
    fog_value = max(0.12, 0.68 - 0.55 * hidden_own_share)
    owner_value = {player: 0.0, 1 - player: 3.3, NEUTRAL: 1.0, HIDDEN: fog_value}
    value = [owner_value[owner] for owner in owners]
    advance = ADVANCE[player]
    growth = [sum(value[step] for step in NEARBY[cell]) for cell in BOARD]
    opportunity = [
        value[cell] * (1 + 0.8 * (advance[cell] - 0.5))
        + 0.065 * growth[cell]
        for cell in BOARD
    ]
    occupied = set(friendly) | set(enemy)
    danger = {step for cell in enemy for step in ADJACENT[cell]}
    enemy_moves = danger - occupied
    pressure = {step for cell in enemy_moves for step in ADJACENT[cell]} - danger
    enemy_score = scores.get(str(1 - player), 0) if isinstance(scores, dict) else scores[1 - player]
    caution = 0.1 * (1.5 if score > enemy_score else 0.2)
    attacks = match_attacks(friendly, enemy, owned)
    blocked = occupied | danger
    reserved = set()
    target_distance = [4] * AREA
    claims = set()
    destinations = set(friendly)
    actions = result["actions"]

    def target_value(cell: int, steps: int, first: int) -> float:
        return (
            opportunity[cell] / (1.5 + steps)
            - 0.04 * (4 - target_distance[cell])
            - caution * (first in pressure)
            - caution * 0.4 * (cell in pressure) / steps
        )

    for cell in sorted(friendly, key=lambda cell: (-value[cell], cell)):
        unit = friendly[cell]
        if cell in attacks:
            actions.append({"unit": unit, "type": "attack", "target": attacks[cell]})
            continue
        if cell not in danger and cell not in owned:
            actions.append({"unit": unit, "type": "claim"})
            claims.add(cell)
            continue

        candidates = (
            route for route in routes(cell, blocked, reserved, turns_left - 1)
            if target_distance[route[0]] > 0
            and value[route[0]] > 0
        )
        best = max(candidates, key=lambda route: target_value(*route), default=None)
        if best is None:
            continue
        target, _, first = best
        x, y = coordinates(target)
        for row in range(max(0, y - 3), min(SIZE, y + 4)):
            vertical = abs(row - y)
            radius = 3 - vertical
            for column in range(max(0, x - radius), min(SIZE, x + radius + 1)):
                other = row * SIZE + column
                target_distance[other] = min(target_distance[other], vertical + abs(column - x))
        actions.append({"unit": unit, "type": "move", "to": coordinates(first)})
        reserved.add(first)
        destinations.remove(cell)
        destinations.add(first)

    if len(friendly) < 6 and turns_left >= 8:
        # An enemy can claim its current cell before the spawn resolves.
        support = (owned - enemy.keys()) | claims
        if len(support) >= 2:
            unseen = {cell for cell in BOARD if owners[cell] == HIDDEN}
            unavailable = blocked | reserved | unseen
            spawn = spawn_cell(support, unavailable, pressure, destinations, value, growth, advance)
            if spawn is not None and (turns_left >= 25 or growth[spawn] >= 4):
                result["spawn"] = coordinates(spawn)
    return result


if __name__ == "__main__":
    json.dump(choose_orders(json.load(sys.stdin)), sys.stdout)
