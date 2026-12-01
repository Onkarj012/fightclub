import json
import sys
from collections import deque
from collections.abc import Iterator
from typing import Literal, NamedTuple, TypedDict


SIZE = 15
BOARD = range(SIZE * SIZE)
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


class Move(NamedTuple):
    value: float
    target: int
    first: int
    raider: int | None = None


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
    friendly: dict[int, int], raid_value: dict[int, float]
) -> dict[int, int]:
    targets = {
        cell: sorted(
            (step for step in ADJACENT[cell] if step in raid_value),
            key=raid_value.__getitem__,
            reverse=True,
        )
        for cell in friendly
    }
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

    for cell in sorted(friendly, key=lambda cell: len(targets[cell])):
        assign(cell, set())
    return {cell: target for target, cell in attackers.items()}


def routes(
    start: int, blocked: set[int], pressure: set[int], limit: int
) -> Iterator[tuple[int, int, int]]:
    first_steps = sorted(
        (step for step in ADJACENT[start] if step not in blocked),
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
    raids: dict[int, float],
    values: list[float],
    forward: list[float],
    turns_left: int,
) -> int | None:
    candidates = {step for cell in support for step in ADJACENT[cell]} - unavailable
    best_cell = None
    best_score = 0.0
    for cell in sorted(candidates):
        nearby = sum(values[step] for step in ADJACENT[cell] if step not in unavailable)
        if turns_left <= 10 and values[cell] + nearby < 3.0:
            continue
        spacing = min(distance(cell, other) for other in destinations)
        interception = 0.0
        for raider, damage in raids.items():
            separation = distance(cell, raider)
            if separation == 2:
                interception = max(interception, 0.42 * damage - 0.30)
            elif separation == 3:
                interception = max(interception, 0.16 * damage)
        score = (
            values[cell] + 0.55 * nearby + 0.20 * min(spacing, 5)
            + 2 * forward[cell] + interception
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
    fog_value = max(0.14, min(1.30, 0.82 * (1 - hidden_own + hidden_rival)))
    value_by_owner = {player: 0.0, rival: 2.0, NEUTRAL: 1.0, HIDDEN: fog_value}
    values = [value_by_owner[owner] for owner in owners]

    raid_value = {
        cell: 1.35 * (cell in owned) + 0.65 * sum(step in owned for step in ADJACENT[cell])
        for cell in enemy
    }
    attacks = match_attacks(friendly, raid_value)
    occupied = set(friendly) | set(enemy)
    threatened = {step for cell in enemy for step in ADJACENT[cell]}
    surviving_enemy = enemy.keys() - attacks.values()
    danger = {step for cell in surviving_enemy for step in ADJACENT[cell]}
    enemy_moves = danger - occupied
    pressure = {step for cell in enemy_moves for step in ADJACENT[cell]} - danger
    blocked = occupied | danger

    opening = max(0, 36 - turn) / 36
    forward = []
    for cell in BOARD:
        x, y = coordinates(cell)
        progress = x + y if player == 0 else 2 * (SIZE - 1) - x - y
        interior = min(x, y, SIZE - 1 - x, SIZE - 1 - y)
        forward.append(opening * (0.034 * progress + 0.045 * interior))

    # A claim with nearby follow-up claims saves travel on subsequent turns.
    opportunity = [value * (1 + bias) for value, bias in zip(values, forward)]
    if turns_left >= 4:
        for cell in BOARD:
            follow_ups = sorted(
                (values[step] for step in ADJACENT[cell] if step not in blocked),
                reverse=True,
            )
            opportunity[cell] += 0.20 * sum(follow_ups[:2])

    claims: set[int] = set()
    options: dict[int, list[Move]] = {}
    destinations = set(friendly)
    pressure_discount = 0.72 if turns_left <= 4 else 0.93

    for cell, unit in friendly.items():
        if cell in attacks:
            actions.append({"unit": unit, "type": "attack", "target": enemy[attacks[cell]]})
        elif cell not in owned and cell not in threatened:
            actions.append({"unit": unit, "type": "claim"})
            claims.add(cell)
        elif turns_left == 1:
            if cell not in owned:
                actions.append({"unit": unit, "type": "claim"})
        else:
            moves = []
            for target, steps, first in routes(cell, blocked, pressure, turns_left - 1):
                if not values[target]:
                    continue
                value = opportunity[target] / (steps + 1)
                if target in pressure:
                    value *= pressure_discount
                if first in pressure and first != target:
                    value *= 0.95
                moves.append(Move(value, target, first))

            if turns_left >= 6 and len(friendly) >= 3 and score >= 4:
                for step in ADJACENT[cell]:
                    if step in occupied or step not in danger:
                        continue
                    adjacent_enemy = [spot for spot in ADJACENT[step] if spot in surviving_enemy]
                    if len(adjacent_enemy) != 1:
                        continue
                    raider = adjacent_enemy[0]
                    if raid_value[raider] < 1.3:
                        continue
                    value = 0.22 + 0.26 * raid_value[raider] + 0.08 * values[step]
                    if score < rival_score:
                        value += 0.08
                    if cell in threatened:
                        value *= 0.7
                    moves.append(Move(value, step, step, raider))
            options[cell] = moves

    targets = set(claims)
    near_targets = {step for cell in claims for step in ADJACENT[cell]}
    reserved: set[int] = set()
    challenged: set[int] = set()
    while options:
        best_value = 0.0
        best_cell = None
        best_move = None
        for cell, moves in options.items():
            for move in moves:
                if move.first in reserved or move.target in targets or move.raider in challenged:
                    continue
                value = move.value
                if move.raider is None and move.target in near_targets:
                    value *= 0.84
                if value > best_value:
                    best_value, best_cell, best_move = value, cell, move
        if best_cell is None or best_move is None:
            break
        del options[best_cell]
        targets.add(best_move.target)
        near_targets.update(ADJACENT[best_move.target])
        reserved.add(best_move.first)
        if best_move.raider is not None:
            challenged.add(best_move.raider)
        destinations.remove(best_cell)
        destinations.add(best_move.first)
        actions.append({
            "unit": friendly[best_cell], "type": "move", "to": coordinates(best_move.first)
        })

    for cell in options:
        if cell not in owned:
            actions.append({"unit": friendly[cell], "type": "claim"})

    if len(friendly) < UNIT_LIMIT and turns_left >= 8:
        contested = owned & surviving_enemy
        if score + len(claims) - len(contested) >= 2:
            support = (owned - contested) | claims
            unavailable = occupied | destinations | danger
            unavailable.update(cell for cell in BOARD if owners[cell] == HIDDEN)
            raids = {
                cell: raid_value[cell] for cell in surviving_enemy
                if raid_value[cell] >= 1.3 and cell not in challenged
            }
            spawn = choose_spawn(support, unavailable, destinations, raids,
                                 values, forward, turns_left)
            if spawn is not None:
                result["spawn"] = coordinates(spawn)

    return result


if __name__ == "__main__":
    json.dump(choose_orders(json.load(sys.stdin)), sys.stdout)
