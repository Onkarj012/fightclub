#!/usr/bin/env python3
"""Fightclub bot. Grow one connected block, and step back before an enemy can touch it."""
import json
import sys

SIZE = 15
DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))


def main():
    try:
        data = json.loads(sys.stdin.read())
        out = decide(data)
    except Exception:
        out = {"actions": []}
    sys.stdout.write(json.dumps(out, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def decide(data):
    player = int(data["player"])
    turn = int(data.get("turn") or 0)
    owner, visible = read_board(data)
    mine, foes = parse_units(data, player)
    if not mine:
        return {"actions": []}
    score, _opp = read_scores(data, player)
    threat = threat_grid(foes)
    occupied = {(x, y) for _uid, x, y in mine}
    occupied.update((x, y) for _eid, x, y in foes)

    actions = []
    busy = set()
    claims = []
    used_e = set()

    # Already adjacent: a move will not save the unit if they swing.
    pairs = []
    for uid, x, y in mine:
        for eid, ex, ey in foes:
            if abs(x - ex) + abs(y - ey) != 1:
                continue
            on_us = 2 if owner[ey][ex] == player else 1 if touches_owned(ex, ey, owner, player) else 0
            stand = 0 if owner[y][x] == player else 1
            pairs.append((-on_us, stand, id_key(uid), uid, eid))
    pairs.sort()
    for _on, _stand, _key, uid, eid in pairs:
        if uid in busy or eid in used_e:
            continue
        actions.append({"unit": uid, "type": "attack", "target": eid})
        busy.add(uid)
        used_e.add(eid)

    for uid, x, y in mine:
        if uid in busy or owner[y][x] == player:
            continue
        actions.append({"unit": uid, "type": "claim"})
        busy.add(uid)
        claims.append((x, y))

    owned = [(x, y) for y in range(SIZE) for x in range(SIZE) if owner[y][x] == player]
    owned.extend(claims)
    owned_set = set(owned)
    shape = shape_of(owned, player)

    reserved = set(occupied)
    # Distance 2 is the turn before they step adjacent and trade-kill the unit.
    # The replays then spawn a replacement, and that spawn deletes two claims.
    # Step farther away. The cell just taken stays ours.
    for uid, x, y in mine:
        if uid in busy or threat[y][x] != 2:
            continue
        step = retreat_step(x, y, player, owner, visible, reserved, threat)
        if step is None:
            continue
        actions.append({"unit": uid, "type": "move", "to": [step[0], step[1]]})
        busy.add(uid)
        reserved.add(step)

    still = [(uid, x, y) for uid, x, y in mine if uid not in busy and threat[y][x] > 2]

    goals = frontier(owner, visible, player, occupied, threat, owned_set, shape)
    options = []
    for uid, x, y in still:
        blocked = walk_block(reserved, threat, visible, x, y)
        dist, first = bfs(x, y, blocked)
        for gx, gy, kind, nb, over, extend in goals:
            d = dist[gy][gx]
            if d <= 0:
                continue
            step = first[gy][gx]
            if step is None:
                continue
            options.append((-over, nb, extend, kind, -d, uid, step[0], step[1], gx, gy))
    options.sort(reverse=True)
    taken_u = set()
    taken_g = set()
    for _over, _nb, _ext, _kind, _negd, uid, sx, sy, gx, gy in options:
        if uid in taken_u or (gx, gy) in taken_g or (sx, sy) in reserved:
            continue
        actions.append({"unit": uid, "type": "move", "to": [sx, sy]})
        taken_u.add(uid)
        taken_g.add((gx, gy))
        reserved.add((sx, sy))

    spawn = choose_spawn(
        player, turn, score + len(claims), len(mine), owner, visible,
        reserved, threat, owned_set, shape, len(goals),
    )
    return sanitize(player, mine, foes, owner, visible, occupied, score, actions, spawn)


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
    return mine, foes


def read_scores(data, player):
    scores = data.get("scores")
    try:
        return int(scores[player]), int(scores[1 - player])
    except (TypeError, ValueError, IndexError, KeyError):
        return 0, 0


def id_key(uid):
    return (0, uid) if isinstance(uid, int) else (1, str(uid))


def fwd(y, player):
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


def shape_of(owned, player):
    if not owned:
        return (0, 0, 0, 0, 0)
    xs = [x for x, _y in owned]
    fs = [fwd(y, player) for _x, y in owned]
    minx, maxx = min(xs), max(xs)
    minf, maxf = min(fs), max(fs)
    return (minx, maxx, maxx - minx, maxf, minf)


def extend_of(x, y, player, shape):
    minx, maxx, span_x, maxf, minf = shape
    span_f = maxf - minf
    x_ext = 1 if x == minx - 1 or x == maxx + 1 else 0
    f_ext = 1 if fwd(y, player) == maxf + 1 else 0
    if span_x <= span_f:
        return x_ext * 2 + f_ext
    return f_ext * 2 + x_ext


def over_of(y, player, shape):
    _minx, _maxx, span_x, _maxf, _minf = shape
    return max(0, fwd(y, player) - (span_x + 2))


def touches_owned(x, y, owner, player):
    for dx, dy in DIRS:
        nx, ny = x + dx, y + dy
        if inb(nx, ny) and owner[ny][nx] == player:
            return True
    return False


def touch_count(x, y, owned_set):
    count = 0
    for dx, dy in DIRS:
        if (x + dx, y + dy) in owned_set:
            count += 1
    return count


def frontier(owner, visible, player, occupied, threat, owned_set, shape):
    goals = []
    if not owned_set:
        return goals
    ring = _neighbors_of(owned_set)
    for y in range(SIZE):
        for x in range(SIZE):
            if (x, y) not in ring or (x, y) in occupied or owner[y][x] == player or not visible[y][x]:
                continue
            enemy = owner[y][x] not in (None, player)
            # Unguarded cells only. A unit that steps next to an enemy dies
            # on the following turn, and the spawn that replaces it deletes
            # the two oldest claims.
            if enemy:
                if threat[y][x] < 4:
                    continue
                kind = 2
            else:
                if threat[y][x] < 3:
                    continue
                kind = 1
            goals.append((
                x, y, kind, touch_count(x, y, owned_set),
                over_of(y, player, shape), extend_of(x, y, player, shape),
            ))
    return goals


def _neighbors_of(owned_set):
    cells = set()
    for x, y in owned_set:
        for dx, dy in DIRS:
            nx, ny = x + dx, y + dy
            if inb(nx, ny):
                cells.add((nx, ny))
    return cells


def retreat_step(x, y, player, owner, visible, reserved, threat):
    here = threat[y][x]
    best = None
    best_key = None
    for dx, dy in DIRS:
        nx, ny = x + dx, y + dy
        if not inb(nx, ny) or (nx, ny) in reserved or not visible[ny][nx]:
            continue
        td = threat[ny][nx]
        if td <= here:
            continue
        who = owner[ny][nx]
        fresh = 2 if who is None else 1 if who != player else 0
        key = (td, fresh)
        if best_key is None or key > best_key:
            best_key = key
            best = (nx, ny)
    return best


def walk_block(reserved, threat, visible, sx, sy):
    blocked = [[False] * SIZE for _ in range(SIZE)]
    for y in range(SIZE):
        row = blocked[y]
        trow = threat[y]
        vrow = visible[y]
        for x in range(SIZE):
            # Fog can hide a unit, and a cell next to a seen enemy is a trade next turn.
            if (x, y) in reserved or trow[x] <= 2 or not vrow[x]:
                row[x] = True
    blocked[sy][sx] = False
    return blocked


def bfs(sx, sy, blocked):
    dist = [[-1] * SIZE for _ in range(SIZE)]
    first = [[None] * SIZE for _ in range(SIZE)]
    dist[sy][sx] = 0
    queue = [(sx, sy)]
    head = 0
    while head < len(queue):
        x, y = queue[head]
        head += 1
        base = first[y][x]
        nd = dist[y][x] + 1
        for dx, dy in DIRS:
            nx, ny = x + dx, y + dy
            if not inb(nx, ny) or dist[ny][nx] != -1 or blocked[ny][nx]:
                continue
            dist[ny][nx] = nd
            first[ny][nx] = (nx, ny) if base is None else base
            queue.append((nx, ny))
    return dist, first


def choose_spawn(player, turn, bank, n, owner, visible, reserved, threat, owned_set, shape, frontiers):
    # The first army is worth wiping the opening claims. After that, a spawn
    # has to spend two real cells, so skip it when the bank or the open land is thin.
    if n >= 6 or bank < 2 or turn >= 165:
        return None
    if turn >= 22 and (bank < 8 or frontiers < 3):
        return None
    best = None
    best_key = None
    seen = set()
    anchors = list(owned_set)
    for ax, ay in anchors:
        for dx, dy in DIRS:
            nx, ny = ax + dx, ay + dy
            if not inb(nx, ny) or (nx, ny) in seen or (nx, ny) in reserved:
                continue
            seen.add((nx, ny))
            if not visible[ny][nx] or threat[ny][nx] < 3:
                continue
            mine_cell = owner[ny][nx] == player
            if turn < 22:
                place = 0 if mine_cell else 1
                safe = 1 if threat[ny][nx] >= 3 else 0
            else:
                place = 1 if mine_cell else 0
                safe = 1 if threat[ny][nx] >= 4 else 0
            key = (
                safe, place, -over_of(ny, player, shape),
                touch_count(nx, ny, owned_set),
                extend_of(nx, ny, player, shape), threat[ny][nx],
            )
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
    anchors = [(x, y) for y in range(SIZE) for x in range(SIZE) if owner[y][x] == player]
    anchors.extend(claims)
    if (
        score + len(claims) >= 2
        and inb(sx, sy)
        and (sx, sy) not in reserved
        and visible[sy][sx]
        and any(abs(sx - ax) + abs(sy - ay) == 1 for ax, ay in anchors)
    ):
        out["spawn"] = [sx, sy]
    return out


def inb(x, y):
    return 0 <= x < SIZE and 0 <= y < SIZE


if __name__ == "__main__":
    main()
