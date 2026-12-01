import json
import sys
from collections import deque

N = 15
DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))
SPAWN_LAST_TURN = 170
MAX_UNITS = 6


def pos_of(u):
    p = u.get("position", u.get("pos"))
    if p is None:
        p = [u.get("x"), u.get("y")]
    return int(p[0]), int(p[1])


def score_of(scores, player):
    if isinstance(scores, list):
        return scores[player] if player < len(scores) else 0
    if isinstance(scores, dict):
        for k in (player, str(player)):
            if k in scores:
                return scores[k]
    return 0


def inb(x, y):
    return 0 <= x < N and 0 <= y < N


def neighbors(x, y):
    for dx, dy in DIRS:
        nx, ny = x + dx, y + dy
        if inb(nx, ny):
            yield nx, ny


def bfs(start, blocked):
    dist = {start: 0}
    q = deque([start])
    while q:
        c = q.popleft()
        for n in neighbors(*c):
            if n not in dist and n not in blocked:
                dist[n] = dist[c] + 1
                q.append(n)
    return dist


def main():
    state = json.loads(sys.stdin.read())
    me = int(state.get("player", 0))
    opp = 1 - me
    turn = int(state.get("turn", 0))
    raw_cells = state.get("cells") or [[{} for _ in range(N)] for _ in range(N)]

    mine, enemies = [], []
    for u in state.get("units", []):
        (mine if u.get("owner", me) == me else enemies).append(u)
    seen_ids = {e.get("id") for e in enemies}
    for u in state.get("visible_units", []):
        if u.get("owner", opp) != me and u.get("id") not in seen_ids:
            enemies.append(u)
    my_pos = {u["id"]: pos_of(u) for u in mine}
    enemy_pos = {u["id"]: pos_of(u) for u in enemies}

    def cell_raw(r, c):
        cell = raw_cells[r][c]
        if isinstance(cell, dict):
            return cell.get("owner"), bool(cell.get("visible", True))
        return cell, cell is not None

    # Rows are probably y, but confirm by matching the fog diamond around our units.
    def mismatch(rows_are_y):
        bad = 0
        for r in range(N):
            for c in range(N):
                x, y = (c, r) if rows_are_y else (r, c)
                expect = any(abs(x - ux) + abs(y - uy) <= 3 for ux, uy in my_pos.values())
                if expect != cell_raw(r, c)[1]:
                    bad += 1
        return bad

    rows_are_y = mismatch(True) <= mismatch(False) if my_pos else True

    def cell(x, y):
        return cell_raw(y, x) if rows_are_y else cell_raw(x, y)

    my_score = score_of(state.get("scores"), me)
    opp_score = score_of(state.get("scores"), opp)
    neutral_works = turn <= 3 or my_score >= 2 or opp_score >= 2

    my_corner = (0, 0) if me == 0 else (N - 1, N - 1)

    def value(x, y):
        owner, visible = cell(x, y)
        if visible:
            if owner == opp:
                return 2.0
            if owner is None:
                return 1.0 if neutral_works else 0.0
            return 0.0
        # Hidden: likely ours near home, likely enemy's far away.
        far = (abs(x - my_corner[0]) + abs(y - my_corner[1])) / 28.0
        return (0.3 + 1.0 * far) if neutral_works else 0.6 * far

    occupied = set(my_pos.values()) | set(enemy_pos.values())
    actions = []
    destinations = set()
    targets = []
    pending = []

    for uid, (x, y) in my_pos.items():
        adj = [eid for eid, (ex, ey) in enemy_pos.items() if abs(ex - x) + abs(ey - y) == 1]
        if adj:
            actions.append({"unit": uid, "type": "attack", "target": adj[0]})
            destinations.add((x, y))
            continue
        if value(x, y) >= 1.0 and cell(x, y)[1]:
            actions.append({"unit": uid, "type": "claim"})
            destinations.add((x, y))
            targets.append((x, y))
            continue
        pending.append(uid)

    # Enemy raiders standing on our land are worth chasing.
    raider_spots = set()
    for ex, ey in enemy_pos.values():
        owner, visible = cell(ex, ey)
        if owner == me or abs(ex - my_corner[0]) + abs(ey - my_corner[1]) <= 8:
            for n in neighbors(ex, ey):
                raider_spots.add(n)

    unit_dist = {uid: bfs(my_pos[uid], occupied - {my_pos[uid]}) for uid in pending}

    def best_target(uid):
        dist = unit_dist[uid]
        best, best_s = None, 0.0
        for (tx, ty), d in dist.items():
            if d == 0:
                continue
            v = value(tx, ty)
            if (tx, ty) in raider_spots:
                v = max(v, 2.5)
            if v <= 0:
                continue
            crowd = sum(1 for t in targets if abs(t[0] - tx) + abs(t[1] - ty) <= 2)
            s = v / (d + 1.5) - 0.08 * crowd
            if s > best_s:
                best, best_s = (tx, ty), s
        return best, best_s

    # Greedy: the unit with the strongest target picks first.
    while pending:
        choice = max(((best_target(uid), uid) for uid in pending), key=lambda t: t[0][1])
        (tgt, _), uid = choice
        pending.remove(uid)
        x, y = my_pos[uid]
        if tgt is None:
            destinations.add((x, y))
            continue
        targets.append(tgt)
        back = bfs(tgt, occupied - {my_pos[uid]})
        step = None
        for n in neighbors(x, y):
            if n in occupied or n in destinations or n not in back:
                continue
            if step is None or back[n] < back[step]:
                step = n
        if step is None:
            destinations.add((x, y))
            continue
        destinations.add(step)
        actions.append({"unit": uid, "type": "move", "to": [step[0], step[1]]})

    out = {"actions": actions}

    if len(my_pos) < MAX_UNITS and my_score >= 2 and turn <= SPAWN_LAST_TURN:
        best, best_s = None, None
        for x in range(N):
            for y in range(N):
                if cell(x, y)[0] != me or not cell(x, y)[1]:
                    continue
                for n in neighbors(x, y):
                    if n in occupied or n in destinations:
                        continue
                    if any(abs(n[0] - ex) + abs(n[1] - ey) <= 2 for ex, ey in enemy_pos.values()):
                        continue
                    s = value(*n) * 2
                    s += sum(value(*m) for m in neighbors(*n))
                    s += 0.1 * min((abs(n[0] - ux) + abs(n[1] - uy) for ux, uy in my_pos.values()), default=5)
                    if best_s is None or s > best_s:
                        best, best_s = n, s
        if best is not None:
            out["spawn"] = [best[0], best[1]]

    sys.stdout.write(json.dumps(out))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.stdout.write(json.dumps({"actions": []}))
