#!/usr/bin/env python3
"""Fightclub bot. Flood-fill the nearest free cell, and hit anyone who steps in."""
import json
import sys
from collections import deque

SIZE = 15
DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))


def main():
    data = json.loads(sys.stdin.read())
    json.dump(decide(data), sys.stdout)
    sys.stdout.write("\n")


def decide(data):
    player = int(data["player"])
    turn = int(data.get("turn") or 0)
    cells = data["cells"]
    owner = [None] * SIZE
    visible = [None] * SIZE
    for y in range(SIZE):
        row = cells[y]
        owner[y] = [row[x].get("owner") for x in range(SIZE)]
        visible[y] = [bool(row[x].get("visible")) for x in range(SIZE)]

    mine, foes = parse_units(data, player)
    threat = threat_grid([(x, y) for _eid, x, y in foes])
    occupied = {(x, y) for _uid, x, y in mine}
    for _eid, x, y in foes:
        occupied.add((x, y))
    ours, opp = read_scores(data, player)
    # A lead dies in respawn taxes. Back off once we are not clearly behind.
    defend = ours >= opp + 10 or (turn >= 80 and ours + 15 >= opp)

    actions = []
    busy = set()
    reserved = set(occupied)
    for uid, eid in assign_attacks(mine, foes).items():
        actions.append({"unit": uid, "type": "attack", "target": eid})
        busy.add(uid)

    for uid, x, y in mine:
        if uid in busy or threat[y][x] <= 1:
            continue
        if defend and threat[y][x] <= 2:
            continue
        if owner[y][x] != player:
            actions.append({"unit": uid, "type": "claim"})
            busy.add(uid)

    for uid, x, y, step in plan_steps(
        mine, busy, player, owner, visible, occupied, threat, defend
    ):
        if step is None or step in reserved or threat[step[1]][step[0]] <= 1:
            continue
        actions.append({"unit": uid, "type": "move", "to": [step[0], step[1]]})
        reserved.add(step)

    spawn = None
    if not (defend and ours >= opp + 20 and len(mine) >= 4):
        spawn = choose_spawn(player, turn, ours, mine, owner, visible, reserved, threat)
    out = {"actions": actions}
    if spawn is not None:
        out["spawn"] = [spawn[0], spawn[1]]
    return out


def parse_units(data, player):
    seen = {}
    for key in ("units", "visible_units"):
        for unit in data.get(key) or []:
            if not isinstance(unit, dict) or "id" not in unit or "position" not in unit:
                continue
            seen[unit["id"]] = unit
    mine = []
    foes = []
    for unit in seen.values():
        pos = unit["position"]
        rec = (unit["id"], int(pos[0]), int(pos[1]))
        if unit.get("owner", player) == player:
            mine.append(rec)
        else:
            foes.append(rec)
    return mine, foes


def read_scores(data, player):
    scores = data.get("scores")
    try:
        return int(scores[player]), int(scores[1 - player])
    except (TypeError, ValueError, IndexError, KeyError):
        return 0, 0


def id_key(uid):
    return (0, uid) if isinstance(uid, int) else (1, str(uid))


def threat_grid(foe_xy):
    grid = [[99] * SIZE for _ in range(SIZE)]
    if not foe_xy:
        return grid
    for y in range(SIZE):
        row = grid[y]
        for x in range(SIZE):
            best = 99
            for fx, fy in foe_xy:
                d = abs(x - fx) + abs(y - fy)
                if d < best:
                    best = d
            row[x] = best
    return grid


def assign_attacks(mine, foes):
    # Already adjacent: their swing lands even if we step away. Swing back.
    attacker = {}
    ranked = []
    for eid, ex, ey in foes:
        cands = []
        for uid, x, y in mine:
            if abs(x - ex) + abs(y - ey) == 1:
                cands.append((id_key(uid), uid))
        if cands:
            cands.sort()
            ranked.append((-len(cands), id_key(eid), eid, cands))
    ranked.sort()
    for _n, _ek, eid, cands in ranked:
        for _k, uid in cands:
            if uid in attacker:
                continue
            attacker[uid] = eid
            break
    return attacker


def plan_steps(mine, busy, player, owner, visible, occupied, threat, defend):
    maps = []
    planned = []
    for uid, x, y in mine:
        if uid in busy:
            continue
        if threat[y][x] <= 1 or (defend and threat[y][x] <= 2):
            planned.append((0, uid, x, y, retreat(x, y, occupied, threat)))
            continue
        maps.append((uid, x, y, *bfs(x, y, occupied, threat)))

    goals = []
    for y in range(SIZE):
        for x in range(SIZE):
            if (x, y) in occupied or threat[y][x] <= 1:
                continue
            if visible[y][x] and owner[y][x] == player:
                continue
            if visible[y][x] and owner[y][x] not in (None, player):
                kind = 0
            elif visible[y][x]:
                kind = 1
            else:
                kind = 2
            fwd = y if player == 0 else SIZE - 1 - y
            goals.append((x, y, kind, fwd))

    pairs = []
    for index, (_uid, _x, _y, dist, _first) in enumerate(maps):
        for gx, gy, kind, fwd in goals:
            d = dist[gy][gx]
            if d >= 0:
                # Fill a seen hole before wandering into fog.
                pairs.append((0 if kind < 2 else 1, d, kind, -fwd, gx, gy, index))
    pairs.sort()
    used_u = set()
    used_g = set()
    for _seen, d, _kind, _fwd, gx, gy, index in pairs:
        if index in used_u or (gx, gy) in used_g:
            continue
        used_u.add(index)
        used_g.add((gx, gy))
        uid, x, y, _dist, first = maps[index]
        planned.append((d, uid, x, y, first[gy][gx]))
    for index, (uid, x, y, _dist, _first) in enumerate(maps):
        if index not in used_u:
            planned.append((40, uid, x, y, retreat(x, y, occupied, threat)))
    planned.sort()
    return [(uid, x, y, step) for _d, uid, x, y, step in planned]


def bfs(x, y, occupied, threat):
    dist = [[-1] * SIZE for _ in range(SIZE)]
    first = [[None] * SIZE for _ in range(SIZE)]
    dist[y][x] = 0
    queue = deque([(x, y)])
    while queue:
        cx, cy = queue.popleft()
        base = first[cy][cx]
        for dx, dy in DIRS:
            nx, ny = cx + dx, cy + dy
            if not inb(nx, ny) or dist[ny][nx] != -1:
                continue
            if (nx, ny) in occupied or threat[ny][nx] <= 1:
                continue
            dist[ny][nx] = dist[cy][cx] + 1
            first[ny][nx] = (nx, ny) if (cx, cy) == (x, y) else base
            queue.append((nx, ny))
    return dist, first


def retreat(x, y, reserved, threat):
    best = None
    best_key = None
    for dx, dy in DIRS:
        nx, ny = x + dx, y + dy
        if not inb(nx, ny) or (nx, ny) in reserved or threat[ny][nx] <= 1:
            continue
        key = (-threat[ny][nx], abs(nx - 7) + abs(ny - 7))
        if best_key is None or key < best_key:
            best_key = key
            best = (nx, ny)
    return best


def choose_spawn(player, turn, score, mine, owner, visible, reserved, threat):
    if len(mine) >= 6 or score < 2 or turn >= 188:
        return None
    xs = sorted((u[1] for u in mine))
    left_space = xs[0] if xs else 0
    right_space = (SIZE - 1 - xs[-1]) if xs else 0
    best = None
    best_key = None
    seen = set()
    for y in range(SIZE):
        for x in range(SIZE):
            if not visible[y][x] or owner[y][x] != player:
                continue
            for dx, dy in DIRS:
                nx, ny = x + dx, y + dy
                if not inb(nx, ny) or (nx, ny) in seen or (nx, ny) in reserved:
                    continue
                seen.add((nx, ny))
                if not visible[ny][nx] or threat[ny][nx] <= 2:
                    continue
                gap = min(abs(nx - ux) for ux in xs) if xs else 0
                fwd = ny if player == 0 else SIZE - 1 - ny
                if right_space > left_space:
                    side = -nx
                elif left_space > right_space:
                    side = nx
                else:
                    side = 0
                key = (-gap, side, -fwd, nx, ny)
                if best_key is None or key < best_key:
                    best_key = key
                    best = (nx, ny)
    return best


def inb(x, y):
    return 0 <= x < SIZE and 0 <= y < SIZE


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.stdout.write('{"actions":[]}\n')
