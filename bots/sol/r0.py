import json
import sys
from collections import deque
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
SCOUT_LINES = (0, 3, 6, 9, 12, 14)
SCOUT_POINTS = tuple(
    y * SIZE + x
    for row, y in enumerate(SCOUT_LINES)
    for x in (SCOUT_LINES if row % 2 == 0 else reversed(SCOUT_LINES))
)


def distance(first: int, second: int) -> int:
    x, y = coordinates(first)
    other_x, other_y = coordinates(second)
    return abs(x - other_x) + abs(y - other_y)


def match_attacks(friendly: dict[int, int], enemy: dict[int, int]) -> dict[int, int]:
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

    for cell in sorted(friendly, key=lambda cell: len(adjacent_enemies[cell])):
        assign(cell, set())
    return {cell: enemy[target] for target, cell in attackers.items()}


def routes(start: int, blocked: set[int], reserved: set[int]) -> list[tuple[int, int, int]]:
    queue = deque([(start, 0, start)])
    visited = blocked | {start}
    found = []
    while queue:
        cell, steps, first = queue.popleft()
        found.append((cell, steps, first))
        for step in ADJACENT[cell]:
            if step in visited or (steps == 0 and step in reserved):
                continue
            visited.add(step)
            queue.append((step, steps + 1, step if steps == 0 else first))
    return found


def spawn_cell(
    owned: set[int],
    occupied: set[int],
    danger: set[int],
    pressure: set[int],
    friendly: set[int],
    value: list[float],
    growth: list[float],
) -> int | None:
    candidates = {step for cell in owned for step in ADJACENT[cell]} - occupied - danger
    if not candidates:
        return None

    def rank(cell: int) -> float:
        support = sum(step in owned for step in ADJACENT[cell])
        spacing = min((distance(cell, other) for other in friendly), default=4)
        return (
            value[cell] + 0.3 * growth[cell] + 0.15 * min(spacing, 5)
            + 0.18 * min(support, 3) - 0.55 * (cell in pressure)
        )

    return max(sorted(candidates), key=rank)


def choose_orders(state: State) -> Orders:
    player = state["player"]
    turn = state["turn"]
    turns_left = max(1, 200 - turn)
    friendly = {unit_cell(unit): unit["id"] for unit in state["units"]}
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
    result: Orders = {"actions": []}
    if not friendly:
        if score >= 2 and turns_left >= 5:
            # With no scouts alive, try fresh spawn sites across successive rounds.
            cell = (turn * 47) % AREA
            result["spawn"] = coordinates(cell if player == 0 else AREA - 1 - cell)
        return result

    hidden_count = owners.count(HIDDEN)
    hidden_own_share = max(0, score - len(owned)) / max(1, hidden_count)
    fog_value = max(0.12, 0.68 - 0.55 * hidden_own_share)
    value = [
        0.0 if owner == player else fog_value if owner == HIDDEN else 1.0 if owner == NEUTRAL else 1.9
        for owner in owners
    ]
    growth = [sum(value[step] for step in NEARBY[cell]) for cell in BOARD]
    occupied = set(friendly) | set(enemy)
    danger = {step for cell in enemy for step in ADJACENT[cell]}
    pressure = {step for cell in enemy for step in NEARBY[cell]}
    attacks = match_attacks(friendly, enemy)
    blocked = occupied | danger
    reserved = set()
    targets = set()
    claims = set()
    destinations = set(friendly)
    actions = result["actions"]
    scout_slots = {unit: slot for slot, unit in enumerate(sorted(friendly.values()))}

    def target_value(cell: int, steps: int, first: int) -> float:
        x, y = coordinates(cell)
        advance = (x + y) / (2 * (SIZE - 1))
        if player == 1:
            advance = 1 - advance
        spread = min((distance(cell, other) for other in targets), default=5)
        return (
            (value[cell] * (0.9 + 0.2 * advance) + 0.065 * growth[cell]) / (1.5 + steps)
            - 0.035 * max(0, 4 - spread) - 0.035 * (first in pressure)
        )

    for cell in sorted(friendly, key=lambda cell: (-value[cell], cell)):
        unit = friendly[cell]
        if cell in attacks:
            actions.append({"unit": unit, "type": "attack", "target": attacks[cell]})
            continue

        reachable = routes(cell, blocked, reserved)
        candidates = (
            route for route in reachable
            if route[0] not in danger and route[0] not in targets
            and value[route[0]] > 0 and route[1] < turns_left
        )
        best = max(candidates, key=lambda route: target_value(*route), default=None)
        if best is None:
            continue
        if owners[best[0]] == HIDDEN and hidden_own_share >= 0.6 and turns_left >= 7:
            # Keep a heading across turns when nearby fog mostly hides our own claims.
            slot = (turn // 8 + 5 * scout_slots[unit]) % len(SCOUT_POINTS)
            waypoint = SCOUT_POINTS[slot]
            best = min(
                (route for route in reachable if route[0] not in danger),
                key=lambda route: (distance(route[0], waypoint), route[1]),
            )
        target, steps, first = best
        if steps == 0 and value[cell] == 0:
            continue
        targets.add(target)
        if steps == 0:
            actions.append({"unit": unit, "type": "claim"})
            claims.add(cell)
        else:
            actions.append({"unit": unit, "type": "move", "to": coordinates(first)})
            reserved.add(first)
            destinations.remove(cell)
            destinations.add(first)

    if len(friendly) < 6 and score + len(claims) >= 2 and turns_left >= 12:
        spawn = spawn_cell(owned | claims, occupied | reserved, danger, pressure, destinations, value, growth)
        if spawn is not None and (turns_left >= 25 or growth[spawn] >= 4):
            result["spawn"] = coordinates(spawn)
    return result


if __name__ == "__main__":
    json.dump(choose_orders(json.load(sys.stdin)), sys.stdout)
