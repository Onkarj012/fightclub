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
    trade: bool = False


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
TRAVEL_COST = tuple((steps + 1) ** 0.83 for steps in BOARD)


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


def enemy_pressure(
    enemy: set[int], occupied: set[int], owners: list[int], player: int
) -> tuple[list[float], list[float]]:
    exposure = [0.0] * len(BOARD)
    collision = [0.0] * len(BOARD)
    rival = 1 - player
    weights = {player: 2.0, rival: 0.65, NEUTRAL: 1.0, HIDDEN: 1.0}
    for cell in enemy:
        moves = [step for step in ADJACENT[cell] if step not in occupied]
        stay = (0.22 if owners[cell] == rival else 0.74) if moves else 1.0
        for step in ADJACENT[cell]:
            exposure[step] += stay
        if moves:
            scale = (1 - stay) / sum(weights[owners[step]] for step in moves)
            for step in moves:
                chance = scale * weights[owners[step]]
                collision[step] += chance
                for neighbor in ADJACENT[step]:
                    exposure[neighbor] += chance
    return exposure, collision


def routes(
    start: int, blocked: set[int], move_risk: list[float], limit: int
) -> Iterator[tuple[int, int, int]]:
    first_steps = sorted(
        (step for step in ADJACENT[start] if step not in blocked),
        key=move_risk.__getitem__,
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
    targets: set[int],
    values: list[float],
    forward: list[float],
    exposure: list[float],
    owners: list[int],
    rival: int,
    turns_left: int,
) -> int | None:
    candidates = {step for cell in support for step in ADJACENT[cell]} - unavailable
    claim_gain = {rival: 2, NEUTRAL: 1}
    best_cell = None
    best_value = 0.0
    for cell in sorted(candidates):
        free = [step for step in ADJACENT[cell] if step not in unavailable]
        nearby = sorted((values[step] for step in free), reverse=True)
        if turns_left <= 10:
            initial = claim_gain.get(owners[cell], 0) if cell not in targets else 0
            follow_ups = sorted(
                (claim_gain.get(owners[step], 0) for step in free if step not in targets),
                reverse=True,
            )
            # After the first neighbor, each local claim requires a return trip.
            reachable = (turns_left - int(initial > 0)) // 3
            if initial + sum(follow_ups[:reachable]) <= 2:
                continue
        spacing = min(distance(cell, other) for other in destinations)
        value = (
            values[cell] + 0.58 * sum(nearby[:2]) + 0.17 * min(spacing, 5)
            + 2 * forward[cell] - 1.7 * exposure[cell]
        )
        if cell in targets:
            value -= 0.85 * values[cell]
        if nearby and value > best_value:
            best_cell, best_value = cell, value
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
    visible_rival = owners.count(rival)
    scores = state["scores"]
    if isinstance(scores, dict):
        score = scores.get(str(player), len(owned))
        rival_score = scores.get(str(rival), visible_rival)
    else:
        score, rival_score = scores[player], scores[rival]

    # Capturing a rival cell both adds a point and takes one away.
    capture = 2.0 if turns_left <= 5 else 3.05
    fog_count = max(1, owners.count(HIDDEN))
    hidden_own = max(0, score - len(owned)) / fog_count
    hidden_rival = max(0, rival_score - visible_rival) / fog_count
    fog_value = min(1.32, max(0.20, 0.82 - hidden_own + 1.05 * hidden_rival))
    value_by_owner = {player: 0.0, rival: capture, NEUTRAL: 1.0, HIDDEN: fog_value}
    values = [value_by_owner[owner] for owner in owners]

    raid_value = {
        cell: 1.8 * (cell in owned) + 0.6 * sum(step in owned for step in ADJACENT[cell])
        for cell in enemy
    }
    attack_value = raid_value
    if turns_left == 1:
        attack_value = {
            cell: 2.0 if cell in owned else 1.0
            for cell in enemy
            if owners[cell] != rival
        }
    attacks = match_attacks(friendly, attack_value)
    occupied = set(friendly) | set(enemy)
    threatened = {step for cell in enemy for step in ADJACENT[cell]}
    surviving_enemy = enemy.keys() - attacks.values()
    danger = {step for cell in surviving_enemy for step in ADJACENT[cell]}
    blocked = occupied | danger
    exposure, collision = enemy_pressure(surviving_enemy, occupied, owners, player)
    risk_weight = 0.95 if turns_left > 10 or score >= rival_score else 0.55
    move_risk = [
        risk_weight * min(1.0, exposure[cell]) + 0.35 * min(1.0, collision[cell])
        for cell in BOARD
    ]

    opening = max(0, 32 - turn) / 32
    forward = []
    for cell in BOARD:
        x, y = coordinates(cell)
        progress = x + y if player == 0 else 2 * (SIZE - 1) - x - y
        interior = min(x, y, SIZE - 1 - x, SIZE - 1 - y)
        forward.append(opening * (0.037 * progress + 0.045 * interior))

    opportunity = [value * (1 + bias) for value, bias in zip(values, forward)]
    if turns_left >= 4:
        for cell in BOARD:
            follow_ups = sorted(
                (values[step] for step in ADJACENT[cell] if step not in blocked),
                reverse=True,
            )
            if follow_ups:
                opportunity[cell] += 0.22 * follow_ups[0] + 0.16 * sum(follow_ups[:2])

    claims: set[int] = set()
    options: dict[int, list[Move]] = {}
    destinations = set(friendly)
    for cell, unit in friendly.items():
        if cell in attacks:
            actions.append({"unit": unit, "type": "attack", "target": enemy[attacks[cell]]})
            continue
        if turns_left == 1 or (cell not in threatened and exposure[cell] <= 0.18):
            if cell not in owned:
                actions.append({"unit": unit, "type": "claim"})
                if cell not in threatened:
                    claims.add(cell)
                continue
            if turns_left == 1:
                continue

        moves = []
        if cell not in owned:
            claim_value = opportunity[cell] - 1.45 * min(1.0, exposure[cell])
            if cell in threatened:
                claim_value *= 0.18
            moves.append(Move(max(0.01, claim_value), cell, cell))
        for target, steps, first in routes(cell, blocked, move_risk, turns_left - 1):
            if values[target]:
                value = opportunity[target] / TRAVEL_COST[steps] - move_risk[first]
                if value > 0:
                    moves.append(Move(value, target, first))

        # A trade is worthwhile when it interrupts a productive raid.
        if turns_left >= 12 and len(friendly) >= 3 and score >= 4:
            for step in ADJACENT[cell]:
                if step in occupied or step not in danger:
                    continue
                nearby = surviving_enemy.intersection(ADJACENT[step])
                if len(nearby) == 1:
                    raider = next(iter(nearby))
                    if raid_value[raider] >= 2.4:
                        value = 0.14 + 0.15 * raid_value[raider] - 0.25 * collision[step]
                        moves.append(Move(value, step, step, True))
        if cell in threatened or exposure[cell] > 0.18:
            for step in ADJACENT[cell]:
                if step not in blocked and exposure[step] < exposure[cell]:
                    value = 0.34 * (min(1.0, exposure[cell]) - exposure[step])
                    moves.append(Move(value, step, step))
        options[cell] = moves

    targets = set(claims)
    near_targets = {step for cell in claims for step in ADJACENT[cell]}
    reserved: set[int] = set()
    traded = False
    while options:
        best_value = 0.0
        best_cell = None
        best_move = None
        for cell, moves in options.items():
            for move in moves:
                if move.first in reserved or move.target in targets or (traded and move.trade):
                    continue
                value = move.value
                if move.target in near_targets and move.first != cell:
                    value *= 0.78
                if value > best_value:
                    best_value, best_cell, best_move = value, cell, move
        if best_cell is None or best_move is None:
            break
        del options[best_cell]
        targets.add(best_move.target)
        near_targets.update(ADJACENT[best_move.target])
        unit = friendly[best_cell]
        if best_move.first == best_cell:
            actions.append({"unit": unit, "type": "claim"})
            if best_cell not in threatened:
                claims.add(best_cell)
        else:
            reserved.add(best_move.first)
            traded |= best_move.trade
            destinations.remove(best_cell)
            destinations.add(best_move.first)
            actions.append({"unit": unit, "type": "move", "to": coordinates(best_move.first)})

    if len(friendly) < UNIT_LIMIT and turns_left >= 4:
        contested = owned & surviving_enemy
        if score + len(claims) - len(contested) >= 2:
            support = (owned - contested) | claims
            unavailable = occupied | destinations | danger
            unavailable.update(cell for cell in BOARD if owners[cell] == HIDDEN)
            spawn = choose_spawn(
                support, unavailable, destinations, targets, values,
                forward, exposure, owners, rival, turns_left,
            )
            if spawn is not None:
                result["spawn"] = coordinates(spawn)

    return result


if __name__ == "__main__":
    json.dump(choose_orders(json.load(sys.stdin)), sys.stdout)
