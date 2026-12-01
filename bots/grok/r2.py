#!/usr/bin/env python3
"""Fightclub bot. Reach six units fast, fan across free land, and take the border."""
import json
import sys
from collections import deque

SIZE = 15
DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))
SPAWN_UNTIL = 192


def main():
    data = json.loads(sys.stdin.read())
    json.dump(decide(data), sys.stdout)
    sys.stdout.write("\n")
    sys.stdout.flush()


def decide(data):
    player = int(data["player"])
    turn = int(data.get("turn") or 0)
    owner, visible = read_board(data)
    mine, foes = parse_units(data, player)
    if not mine:
        return {"actions": []}
    ours, _opp = read_scores(data, player)
    threat = threat_grid(foes)
    occupied = {(x, y) for _uid, x, y in mine}
    for _eid, x, y in foes:
        occupied.add((x, y))
    sx, sy, n = centroid(mine)

    attackers = assign_attacks(mine, foes, owner, player)
    actions = []
    busy = set()
    claim_cells = []
    for uid, eid in attackers.items():
        actions.append({"unit": uid, "type": "attack", "target": eid})
        busy.add(uid)
    for uid, x, y in mine:
        if uid in busy or owner[y][x] == player:
            continue
        actions.append({"unit": uid, "type": "claim"})
        busy.add(uid)
        claim_cells.append((x, y))

    reserved = set(occupied)
    movers = [(uid, x, y) for uid, x, y in mine if uid not in busy]
    assign_hunts(movers, foes, owner, player, threat, reserved, actions, busy)
    movers = [(uid, x, y) for uid, x, y in movers if uid not in busy]
    assign_local(movers, owner, player, threat, reserved, actions, busy, sx, sy, n)
    movers = [(uid, x, y) for uid, x, y in movers if uid not in busy]
    assign_far(movers, owner, visible, player, occupied, threat, reserved, actions, sx, sy, n)

    spawn = choose_spawn(
        player, turn, ours, len(claim_cells), mine, owner, visible,
        reserved, threat, claim_cells, sx, sy, n,
    )
    return sanitize(
        player, mine, foes, owner, visible, occupied, ours, actions, spawn
    )


def read_board(data):
    owner = [[None] * SIZE for _ in range(SIZE)]
    visible = [[False] * SIZE for _ in range(SIZE)]
    cells = data.get("cells") or []
    for y in range(min(SIZE, len(cells))):
        row = cells[y] or []
        for x in range(min(SIZE, len(row))):
            cell = row[x] or {}
            if cell.get("visible"):
                visible[y][x] = True
                owner[y][x] = cell.get("owner")
    return owner, visible


def parse_units(data, player):
    own_ids = set()
    seen = {}
    for unit in data.get("units") or []:
        if isinstance(unit, dict) and "id" in unit and "position" in unit:
            own_ids.add(unit["id"])
            seen[unit["id"]] = unit
    for unit in data.get("visible_units") or []:
        if not isinstance(unit, dict) or "id" not in unit or "position" not in unit:
            continue
        if unit["id"] not in seen:
            seen[unit["id"]] = unit
    mine = []
    foes = []
    for unit in seen.values():
        pos = unit["position"]
        x, y = int(pos[0]), int(pos[1])
        if not inb(x, y):
            continue
        rec = (unit["id"], x, y)
        if unit["id"] in own_ids or unit.get("owner", player) == player:
            mine.append(rec)
        else:
            foes.append(rec)
    mine.sort(key=lambda rec: id_key(rec[0]))
    foes.sort(key=lambda rec: id_key(rec[0]))
    return mine, foes


def read_scores(data, player):
    scores = data.get("scores")
    try:
        return int(scores[player]), int(scores[1 - player])
    except (TypeError, ValueError, IndexError, KeyError):
        return 0, 0


def id_key(uid):
    return (0, uid) if isinstance(uid, int) else (1, str(uid))


def centroid(mine):
    n = len(mine)
    return sum(x for _uid, x, _y in mine), sum(y for _uid, _x, y in mine), n


def forward(y, player):
    return y if player == 0 else SIZE - 1 - y


def threat_grid(foes):
    grid = [[99] * SIZE for _ in range(SIZE)]
    if not foes:
        return grid
    for y in range(SIZE):
        row = grid[y]
        for x in range(SIZE):
            best = 99
            for _eid, fx, fy in foes:
                d = abs(x - fx) + abs(y - fy)
                if d < best:
                    best = d
                    if best == 0:
                        break
            row[x] = best
    return grid


def assign_attacks(mine, foes, owner, player):
    # One swing per enemy. A unit already on our own cell swings, so a unit
    # standing on a fresh cell can claim it.
    ranked = []
    for eid, ex, ey in foes:
        cands = []
        for uid, x, y in mine:
            if abs(x - ex) + abs(y - ey) != 1:
                continue
            on_own = 0 if owner[y][x] == player else 1
            cands.append((on_own, id_key(uid), uid))
        if cands:
            cands.sort()
            on_us = 0 if owner[ey][ex] == player else 1
            ranked.append((len(cands), on_us, id_key(eid), eid, cands))
    ranked.sort()
    attacker = {}
    for _count, _on_us, _ek, eid, cands in ranked:
        for _own, _key, uid in cands:
            if uid in attacker:
                continue
            attacker[uid] = eid
            break
    return attacker


def hunt_range(ex, ey, owner, player):
    if owner[ey][ex] == player:
        return 6
    for dx, dy in DIRS:
        nx, ny = ex + dx, ey + dy
        if inb(nx, ny) and owner[ny][nx] == player:
            return 3
    return 0


def assign_hunts(movers, foes, owner, player, threat, reserved, actions, busy):
    pairs = []
    for eid, ex, ey in foes:
        reach = hunt_range(ex, ey, owner, player)
        if reach <= 0:
            continue
        for uid, x, y in movers:
            if uid in busy:
                continue
            dist = abs(x - ex) + abs(y - ey)
            if 2 <= dist <= reach:
                pairs.append((dist, id_key(uid), uid, x, y, ex, ey))
    pairs.sort()
    used_e = set()
    for _dist, _key, uid, x, y, ex, ey in pairs:
        if uid in busy or (ex, ey) in used_e:
            continue
        step = step_toward(x, y, ex, ey, threat, reserved)
        if step is None:
            continue
        actions.append({"unit": uid, "type": "move", "to": [step[0], step[1]]})
        busy.add(uid)
        reserved.add(step)
        used_e.add((ex, ey))


def step_toward(x, y, ex, ey, threat, reserved):
    here = abs(x - ex) + abs(y - ey)
    best = None
    best_key = None
    for dx, dy in DIRS:
        nx, ny = x + dx, y + dy
        if not inb(nx, ny) or (nx, ny) in reserved:
            continue
        dist = abs(nx - ex) + abs(ny - ey)
        if dist >= here:
            continue
        if threat[ny][nx] <= 1 and dist != 1:
            continue
        key = (dist, threat[ny][nx] <= 1, nx, ny)
        if best_key is None or key < best_key:
            best_key = key
            best = (nx, ny)
    return best


def assign_local(movers, owner, player, threat, reserved, actions, busy, sx, sy, n):
    options = []
    for uid, x, y in movers:
        rank = 0
        local = []
        for dx, dy in DIRS:
            nx, ny = x + dx, y + dy
            if not inb(nx, ny) or (nx, ny) in reserved or threat[ny][nx] <= 1:
                continue
            if owner[ny][nx] == player:
                continue
            is_enemy = 1 if owner[ny][nx] not in (None, player) else 0
            dents = own_neighbors(nx, ny, owner, player)
            lateral = abs(nx * n - sx) + abs(ny * n - sy)
            fwd = forward(ny, player)
            local.append((is_enemy, dents, lateral, fwd, nx, ny))
        local.sort(reverse=True)
        for is_enemy, dents, lateral, fwd, nx, ny in local:
            options.append((is_enemy, dents, lateral, fwd, -rank, uid, nx, ny))
            rank += 1
    options.sort(reverse=True)
    for _enemy, _dents, _lat, _fwd, _rank, uid, nx, ny in options:
        if uid in busy or (nx, ny) in reserved:
            continue
        actions.append({"unit": uid, "type": "move", "to": [nx, ny]})
        busy.add(uid)
        reserved.add((nx, ny))


def own_neighbors(x, y, owner, player):
    count = 0
    for dx, dy in DIRS:
        nx, ny = x + dx, y + dy
        if inb(nx, ny) and owner[ny][nx] == player:
            count += 1
    return count


def assign_far(movers, owner, visible, player, occupied, threat, reserved, actions, sx, sy, n):
    if not movers:
        return
    blocked = [[False] * SIZE for _ in range(SIZE)]
    soft = [[False] * SIZE for _ in range(SIZE)]
    for y in range(SIZE):
        for x in range(SIZE):
            if (x, y) in occupied or threat[y][x] <= 1:
                blocked[y][x] = True
            if (x, y) in occupied:
                soft[y][x] = True
    maps = []
    for uid, x, y in movers:
        blocked[y][x] = False
        soft[y][x] = False
        maps.append((uid, x, y, bfs(x, y, blocked), bfs(x, y, soft)))
        blocked[y][x] = True
        soft[y][x] = True

    goals = []
    for y in range(SIZE):
        for x in range(SIZE):
            if (x, y) in occupied or owner[y][x] == player:
                continue
            if visible[y][x] and owner[y][x] not in (None, player):
                kind = 0
            elif visible[y][x]:
                kind = 1
            else:
                kind = 2
            goals.append((x, y, kind))

    pairs = []
    for index, (_uid, _x, _y, hard, _soft) in enumerate(maps):
        dist, _first = hard
        for gx, gy, kind in goals:
            d = dist[gy][gx]
            if d > 0:
                spread = abs(gx * n - sx) + abs(gy * n - sy)
                pairs.append((d, kind, -spread, gx, gy, index))
    pairs.sort()
    used_u = set()
    used_g = set()
    for _d, _kind, _spread, gx, gy, index in pairs:
        if index in used_u or (gx, gy) in used_g:
            continue
        uid, x, y, hard, soft = maps[index]
        step = hard[1][gy][gx]
        if step is None or step in reserved or threat[step[1]][step[0]] <= 1:
            step = detour(x, y, gx, gy, soft[0], threat, reserved)
        if step is None:
            continue
        actions.append({"unit": uid, "type": "move", "to": [step[0], step[1]]})
        reserved.add(step)
        used_u.add(index)
        used_g.add((gx, gy))

    for index, (uid, x, y, _hard, soft) in enumerate(maps):
        if index in used_u:
            continue
        step = escape(x, y, owner, player, threat, reserved, soft[0])
        if step is None:
            continue
        actions.append({"unit": uid, "type": "move", "to": [step[0], step[1]]})
        reserved.add(step)


def detour(x, y, gx, gy, dist, threat, reserved):
    here = dist[y][x]
    here_m = abs(x - gx) + abs(y - gy)
    best = None
    best_key = None
    for dx, dy in DIRS:
        nx, ny = x + dx, y + dy
        if not inb(nx, ny) or (nx, ny) in reserved or threat[ny][nx] <= 1:
            continue
        d = dist[ny][nx]
        man = abs(nx - gx) + abs(ny - gy)
        shorter = here >= 0 and 0 <= d < here
        closer = man < here_m
        if not shorter and not closer:
            continue
        key = (d if d >= 0 else 99, man)
        if best_key is None or key < best_key:
            best_key = key
            best = (nx, ny)
    return best


def escape(x, y, owner, player, threat, reserved, dist):
    best = None
    best_key = None
    for dx, dy in DIRS:
        nx, ny = x + dx, y + dy
        if not inb(nx, ny) or (nx, ny) in reserved or threat[ny][nx] <= 1:
            continue
        unowned = 0 if owner[ny][nx] == player else 1
        d = dist[ny][nx] if dist[ny][nx] >= 0 else 99
        key = (-unowned, d, -threat[ny][nx], -forward(ny, player))
        if best_key is None or key < best_key:
            best_key = key
            best = (nx, ny)
    return best


def bfs(x, y, blocked):
    dist = [[-1] * SIZE for _ in range(SIZE)]
    first = [[None] * SIZE for _ in range(SIZE)]
    dist[y][x] = 0
    queue = deque([(x, y)])
    while queue:
        cx, cy = queue.popleft()
        base = first[cy][cx]
        for dx, dy in DIRS:
            nx, ny = cx + dx, cy + dy
            if not inb(nx, ny) or dist[ny][nx] != -1 or blocked[ny][nx]:
                continue
            dist[ny][nx] = dist[cy][cx] + 1
            first[ny][nx] = (nx, ny) if (cx, cy) == (x, y) else base
            queue.append((nx, ny))
    return dist, first


def choose_spawn(player, turn, score, claims, mine, owner, visible, reserved, threat, claim_cells, sx, sy, n):
    # A claim this turn counts toward the two-cell spawn cost, and the claimed
    # cell is a legal anchor. The new unit has to land on a cell we can see,
    # or it can pop on top of a hidden enemy.
    if len(mine) >= 6 or turn >= SPAWN_UNTIL or score + claims < 2:
        return None
    anchors = [(x, y) for y in range(SIZE) for x in range(SIZE) if owner[y][x] == player]
    anchors.extend(claim_cells)
    if not anchors:
        return None
    best = None
    best_key = None
    seen = set()
    for ax, ay in anchors:
        for dx, dy in DIRS:
            nx, ny = ax + dx, ay + dy
            if not inb(nx, ny) or (nx, ny) in seen or (nx, ny) in reserved:
                continue
            seen.add((nx, ny))
            if not visible[ny][nx] or threat[ny][nx] <= 1:
                continue
            unowned = 0 if owner[ny][nx] == player else 1
            fwd = forward(ny, player)
            lateral = abs(nx * n - sx) + abs(ny * n - sy)
            if len(mine) < 4:
                key = (unowned, fwd, lateral)
            else:
                key = (unowned, lateral, fwd)
            if best_key is None or key > best_key:
                best_key = key
                best = (nx, ny)
    return best


def sanitize(player, mine, foes, owner, visible, occupied, score, actions, spawn):
    mine_pos = {uid: (x, y) for uid, x, y in mine}
    foe_pos = {eid: (x, y) for eid, x, y in foes}
    seen = set()
    clean = []
    claims = []
    reserved = set(occupied)
    for action in actions:
        uid = action.get("unit")
        if uid not in mine_pos or uid in seen:
            continue
        x, y = mine_pos[uid]
        kind = action.get("type")
        if kind == "attack":
            eid = action.get("target")
            if eid not in foe_pos:
                continue
            ex, ey = foe_pos[eid]
            if abs(x - ex) + abs(y - ey) != 1:
                continue
            clean.append({"unit": uid, "type": "attack", "target": eid})
            seen.add(uid)
        elif kind == "claim":
            if owner[y][x] == player:
                continue
            clean.append({"unit": uid, "type": "claim"})
            seen.add(uid)
            claims.append((x, y))
        elif kind == "move":
            dest = action.get("to")
            if not isinstance(dest, (list, tuple)) or len(dest) != 2:
                continue
            tx, ty = int(dest[0]), int(dest[1])
            if abs(tx - x) + abs(ty - y) != 1 or not inb(tx, ty) or (tx, ty) in reserved:
                continue
            clean.append({"unit": uid, "type": "move", "to": [tx, ty]})
            seen.add(uid)
            reserved.add((tx, ty))
    out = {"actions": clean}
    if spawn is None or len(mine) >= 6:
        return out
    sx, sy = int(spawn[0]), int(spawn[1])
    if (
        score + len(claims) < 2
        or not inb(sx, sy)
        or (sx, sy) in reserved
        or not visible[sy][sx]
    ):
        return out
    anchors = [(x, y) for y in range(SIZE) for x in range(SIZE) if owner[y][x] == player]
    anchors.extend(claims)
    if any(abs(sx - ax) + abs(sy - ay) == 1 for ax, ay in anchors):
        out["spawn"] = [sx, sy]
    return out


def inb(x, y):
    return 0 <= x < SIZE and 0 <= y < SIZE


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.stdout.write('{"actions":[]}\n')
        sys.stdout.flush()
