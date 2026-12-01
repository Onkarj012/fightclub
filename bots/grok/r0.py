#!/usr/bin/env python3
"""Fightclub bot. Each unit keeps one vertical stripe and lawnmows it."""
import json
import sys

SIZE = 15
DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))
# Widths 3,2,3,2,3,2.
EDGES = (0, 3, 5, 8, 10, 13, 15)


def stripes():
    return [(EDGES[i], EDGES[i + 1] - 1) for i in range(6)]


def inb(x, y):
    return 0 <= x < SIZE and 0 <= y < SIZE


def fwd_of(y, player):
    return y if player == 0 else SIZE - 1 - y


def id_key(uid):
    return (0, uid) if isinstance(uid, int) else (1, str(uid))


def main():
    data = json.loads(sys.stdin.read())
    player = int(data["player"])
    turn = int(data.get("turn", 0))
    raw = data["cells"]
    grid = []
    for y in range(SIZE):
        row = []
        for x in range(SIZE):
            cell = raw[y][x]
            row.append((cell.get("owner"), bool(cell.get("visible"))))
        grid.append(row)

    def at(x, y):
        return grid[y][x]

    score = read_score(data.get("scores"), player, grid)
    my_units, enemies = parse_units(data, player)
    occupied = {(x, y) for _uid, x, y in my_units}
    occupied.update((x, y) for _uid, x, y in enemies)

    actions = []
    busy = set()
    if len(my_units) == 1 and enemies:
        uid, x, y = my_units[0]
        if min(abs(x - ex) + abs(y - ey) for _eid, ex, ey in enemies) <= 1:
            step = flee(x, y, enemies, occupied)
            if step is not None:
                actions.append({"unit": uid, "type": "move", "to": [step[0], step[1]]})
            busy.add(uid)
    elif len(my_units) >= 2:
        assign_attacks(actions, busy, my_units, enemies, at, player)

    for uid, x, y in my_units:
        if uid in busy:
            continue
        owner, _vis = at(x, y)
        if owner != player:
            actions.append({"unit": uid, "type": "claim"})
            busy.add(uid)

    band = assign_stripes(my_units, player)
    movers = [u for u in my_units if u[0] not in busy]
    goals = {}
    for uid, x, y in movers:
        goals[uid] = pick_target(x, y, band[uid], player, at, occupied)

    reserved = set()
    order = sorted(
        movers,
        key=lambda u: (
            abs(u[1] - goals[u[0]][0]) + abs(u[2] - goals[u[0]][1]),
            id_key(u[0]),
        ),
    )
    for uid, x, y in order:
        step = step_toward(x, y, goals[uid], occupied, reserved, band[uid], at, player)
        if step is None:
            continue
        actions.append({"unit": uid, "type": "move", "to": [step[0], step[1]]})
        reserved.add(step)

    spawn = choose_spawn(player, turn, score, my_units, enemies, at, occupied, reserved)
    out = {"actions": actions}
    if spawn is not None:
        out["spawn"] = [spawn[0], spawn[1]]
    json.dump(out, sys.stdout)
    sys.stdout.write("\n")


def parse_units(data, player):
    by_id = {}
    for key in ("units", "visible_units"):
        for unit in data.get(key) or []:
            if isinstance(unit, dict) and "id" in unit and "position" in unit:
                by_id[unit["id"]] = unit
    mine = []
    foes = []
    for unit in by_id.values():
        pos = unit["position"]
        rec = (unit["id"], int(pos[0]), int(pos[1]))
        if unit.get("owner", player) == player:
            mine.append(rec)
        else:
            foes.append(rec)
    mine.sort(key=lambda u: (u[1], u[2], id_key(u[0])))
    return mine, foes


def read_score(scores, player, grid):
    val = None
    if isinstance(scores, list) and len(scores) > player:
        val = scores[player]
    elif isinstance(scores, dict):
        val = scores.get(player, scores.get(str(player)))
    if isinstance(val, dict):
        for key in ("claimed", "score", "cells"):
            if key in val:
                val = val[key]
                break
    try:
        return int(val)
    except (TypeError, ValueError):
        return sum(
            1
            for y in range(SIZE)
            for x in range(SIZE)
            if grid[y][x][1] and grid[y][x][0] == player
        )


def flee(x, y, enemies, occupied):
    best = None
    best_key = None
    for dx, dy in DIRS:
        nx, ny = x + dx, y + dy
        if not inb(nx, ny) or (nx, ny) in occupied:
            continue
        dist = min(abs(nx - ex) + abs(ny - ey) for _eid, ex, ey in enemies)
        key = (dist, ny, nx)
        if best_key is None or key > best_key:
            best_key = key
            best = (nx, ny)
    return best


def assign_attacks(actions, busy, my_units, enemies, at, player):
    # A 1v1 trade deletes a claimer and costs two cells to replace. Attack only
    # with a second unit beside the same enemy, so the kill is not a coin flip.
    for eid, ex, ey in enemies:
        owner, vis = at(ex, ey)
        if owner != player and not (vis and owner is None):
            continue
        cands = []
        for uid, ux, uy in my_units:
            if uid in busy:
                continue
            if abs(ux - ex) + abs(uy - ey) == 1:
                cands.append(uid)
        if len(cands) < 2:
            continue

        def standing_on_ours(uid):
            for i, ux, uy in my_units:
                if i == uid:
                    return at(ux, uy)[0] == player
            return False

        cands.sort(key=lambda uid: (0 if standing_on_ours(uid) else 1, id_key(uid)))
        actions.append({"unit": cands[0], "type": "attack", "target": eid})
        busy.add(cands[0])


def assign_stripes(my_units, player):
    """Id order, not position. Position matching swaps stripes and units pace forever."""
    bands = stripes()
    ordered = sorted(my_units, key=lambda u: id_key(u[0]))
    assigned = {}
    last = len(bands) - 1
    for index, (uid, _x, _y) in enumerate(ordered):
        slot = index if player == 0 else last - index
        slot = max(0, min(last, slot))
        assigned[uid] = bands[slot]
    return assigned


def pick_target(x, y, band, player, at, occupied):
    goal = stripe_target(x, y, band, player, at, occupied, behind_limit=0)
    if goal is not None:
        return goal
    # Nearby holes left by spawns, then anything left on the map.
    goal = stripe_target(x, y, band, player, at, occupied, behind_limit=3)
    if goal is not None:
        return goal
    return raid_target(x, y, player, at, occupied) or (x, y)


def stripe_target(x, y, band, player, at, occupied, behind_limit):
    lo, hi = band
    best = None
    best_key = None
    for ty in range(SIZE):
        for tx in range(lo, hi + 1):
            if (tx, ty) in occupied and (tx, ty) != (x, y):
                continue
            owner, vis = at(tx, ty)
            if vis and owner == player:
                continue
            if player == 0:
                behind = max(0, y - ty)
                row = ty
            else:
                behind = max(0, ty - y)
                row = SIZE - 1 - ty
            if behind > behind_limit:
                continue
            sweep = (tx - lo) if row % 2 == 0 else (hi - tx)
            key = (behind > 0, row, sweep)
            if best_key is None or key < best_key:
                best_key = key
                best = (tx, ty)
    return best


def raid_target(x, y, player, at, occupied):
    best = None
    best_key = None
    for ty in range(SIZE):
        for tx in range(SIZE):
            if (tx, ty) in occupied:
                continue
            owner, vis = at(tx, ty)
            if vis and owner == player:
                continue
            if not vis:
                kind = 2
            elif owner is None:
                kind = 1
            else:
                kind = 0
            dist = abs(tx - x) + abs(ty - y)
            # A nearby neutral beats a far steal. An adjacent steal still wins.
            key = (dist + (0, 3, 8)[kind], -fwd_of(ty, player), tx)
            if best_key is None or key < best_key:
                best_key = key
                best = (tx, ty)
    return best


def step_toward(x, y, goal, occupied, reserved, band, at, player):
    tx, ty = goal
    cur = abs(x - tx) + abs(y - ty)
    if cur == 0:
        return None
    lo, hi = band
    best = None
    best_key = None
    for dx, dy in DIRS:
        nx, ny = x + dx, y + dy
        if not inb(nx, ny) or (nx, ny) in occupied or (nx, ny) in reserved:
            continue
        nd = abs(nx - tx) + abs(ny - ty)
        if nd >= cur:
            continue
        owner, vis = at(nx, ny)
        claimable = 0 if (not vis or owner != player) else 1
        outside = 0 if lo <= nx <= hi else 1
        key = (nd, claimable, outside, -fwd_of(ny, player), nx)
        if best_key is None or key < best_key:
            best_key = key
            best = (nx, ny)
    return best


def choose_spawn(player, turn, score, my_units, enemies, at, occupied, reserved):
    if len(my_units) >= 6 or turn >= 185 or score < 4:
        return None
    bands = stripes()
    # The newborn sorts last when ids increase, so it owns the next open stripe.
    slot = len(my_units) if player == 0 else len(bands) - 1 - len(my_units)
    if not 0 <= slot < len(bands):
        return None
    lo, hi = bands[slot]
    best = None
    best_key = None
    seen = set()
    for y in range(SIZE):
        for x in range(SIZE):
            owner, vis = at(x, y)
            if not vis or owner != player:
                continue
            for dx, dy in DIRS:
                nx, ny = x + dx, y + dy
                if not inb(nx, ny) or (nx, ny) in seen:
                    continue
                if (nx, ny) in occupied or (nx, ny) in reserved:
                    continue
                so, sv = at(nx, ny)
                if not sv:
                    continue
                seen.add((nx, ny))
                in_stripe = 0 if lo <= nx <= hi else 1
                depth = fwd_of(ny, player)
                unowned = 0 if so != player else 1
                near = 9
                if enemies:
                    near = min(abs(nx - ex) + abs(ny - ey) for _eid, ex, ey in enemies)
                danger = 0 if near > 2 else 2 if near <= 1 else 1
                key = (in_stripe, danger, depth, unowned, abs(nx - (lo + hi) // 2), nx)
                if best_key is None or key < best_key:
                    best_key = key
                    best = (nx, ny)
    return best


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.stdout.write('{"actions":[]}\n')
