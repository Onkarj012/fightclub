import time

START = time.perf_counter()

import json
import random
import sys

N = 15
LAST_TURN = 199
# The engine allows 100 ms including interpreter startup; stop planning well before that.
PLAN_BUDGET = 0.045
DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))
MAX_UNITS = 6
# A spawn costs two cells; a fresh unit needs a few rounds of claiming to pay that back.
SPAWN_MIN_TURNS_LEFT = 6
# Chance to step next to an enemy anyway. Both bots are stateless, so a fixed rule can
# make them bump or wait in lockstep; a coin flip breaks that.
CONTESTED_MOVE_P = 0.7
# Targets are rated by points per turn over a follow-up path, so a trail of enemy
# cells (2 points per move+claim) beats a blob of neutral ones (1 point). A short path
# made units settle for nearby neutral scraps while the opponent swept our dense home;
# six follow-up claims let a dense enemy block ~10 steps away win over local scraps.
LOOKAHEAD = 6
CROWD_PENALTY = 0.1
NEAR4 = [(dx, dy, 1.0 / (abs(dx) + abs(dy)))
         for dx in range(-4, 5) for dy in range(-4, 5) if 0 < abs(dx) + abs(dy) <= 4]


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


def neighbors(x, y):
    for dx, dy in DIRS:
        nx, ny = x + dx, y + dy
        if 0 <= nx < N and 0 <= ny < N:
            yield nx, ny


NC = N * N
NBI = [[nx + ny * N for nx, ny in neighbors(i % N, i // N)] for i in range(NC)]


def idx(c):
    return c[0] + c[1] * N


def lookahead(vals, depth):
    """follow[j][i]: most value from j more claims after cell i, never stepping straight back."""
    best = [0.0] * NC
    arg = [-1] * NC
    second = [0.0] * NC
    follow = [best]
    for _ in range(depth):
        nb_best, nb_arg, nb_sec = [0.0] * NC, [-1] * NC, [0.0] * NC
        for c in range(NC):
            b1 = b2 = -1.0
            a1 = -1
            for n in NBI[c]:
                g = vals[n] + (second[n] if arg[n] == c else best[n])
                if g > b1:
                    b2, b1, a1 = b1, g, n
                elif g > b2:
                    b2 = g
            nb_best[c], nb_arg[c], nb_sec[c] = b1, a1, b2
        best, arg, second = nb_best, nb_arg, nb_sec
        follow.append(best)
    return follow


def best_rate(v, follow, c, d, turns_left):
    best = 0.0
    i = idx(c)
    for j in range(len(follow)):
        turns = d + 1 + 2 * j
        if turns > turns_left:
            break
        r = (v + follow[j][i]) / turns
        if r > best:
            best = r
    return best


def bfs(start, blocked):
    dist = {start: 0}
    frontier = [start]
    d = 0
    while frontier:
        d += 1
        nxt = []
        for c in frontier:
            for n in neighbors(*c):
                if n not in dist and n not in blocked:
                    dist[n] = d
                    nxt.append(n)
        frontier = nxt
    return dist


def manhattan(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def main():
    state = json.loads(sys.stdin.read())
    me = int(state.get("player", 0))
    opp = 1 - me
    turn = int(state.get("turn", 0))
    turns_left = max(1, LAST_TURN - turn + 1)
    raw_cells = state.get("cells") or []
    rng = random.Random()

    mine, enemies = [], []
    for u in state.get("units", []):
        (mine if u.get("owner", me) == me else enemies).append(u)
    seen_ids = {e.get("id") for e in enemies}
    for u in state.get("visible_units", []):
        if u.get("owner", opp) != me and u.get("id") not in seen_ids:
            enemies.append(u)
    my_pos = {u["id"]: pos_of(u) for u in mine}
    enemy_pos = {u["id"]: pos_of(u) for u in enemies}

    # GAME.md: cells[y][x] = {owner, visible}.
    grid = {}
    for y in range(N):
        row = raw_cells[y] if y < len(raw_cells) else []
        for x in range(N):
            c = row[x] if x < len(row) else None
            if isinstance(c, dict):
                grid[(x, y)] = (c.get("owner"), bool(c.get("visible", False)))
            else:
                grid[(x, y)] = (None, False)

    my_score = score_of(state.get("scores"), me)
    opp_score = score_of(state.get("scores"), opp)

    my_corner = (0, 0) if me == 0 else (N - 1, N - 1)
    opp_corner = (N - 1, N - 1) if me == 0 else (0, 0)

    # Hidden cells: the scores tell us how many of each side's cells we cannot see.
    # Territory is clustered, so a hidden cell probably matches the visible cells near it;
    # blend that local evidence with a mild tilt toward each side's home, then rescale
    # so the expected hidden counts match the scores.
    hidden = [c for c, (_, vis) in grid.items() if not vis]
    vis_mine = sum(1 for o, vis in grid.values() if vis and o == me)
    vis_opp = sum(1 for o, vis in grid.values() if vis and o == opp)
    hid_mine = max(0, my_score - vis_mine)
    hid_opp = max(0, opp_score - vis_opp)
    n_hidden = max(1, len(hidden))
    g_mine = hid_mine / n_hidden
    g_opp = hid_opp / n_hidden
    w_mine, w_opp = {}, {}
    for c in hidden:
        lm = lo = lw = 0.0
        cx, cy = c
        for dx, dy, w in NEAR4:
            m = (cx + dx, cy + dy)
            cell = grid.get(m)
            if cell is None or not cell[1]:
                continue
            lw += w
            if cell[0] == me:
                lm += w
            elif cell[0] == opp:
                lo += w
        k = lw / (lw + 2.0)
        f_mine = (1 - k) * g_mine + (k * lm / lw if lw else 0.0)
        f_opp = (1 - k) * g_opp + (k * lo / lw if lw else 0.0)
        w_mine[c] = f_mine * (0.4 + manhattan(c, opp_corner) / 20.0)
        w_opp[c] = f_opp * (0.4 + manhattan(c, my_corner) / 20.0)
    sum_mine = sum(w_mine.values()) or 1.0
    sum_opp = sum(w_opp.values()) or 1.0

    values = {}
    for c, (owner, vis) in grid.items():
        if vis:
            values[c] = 2.0 if owner == opp else (1.0 if owner is None else 0.0)
        else:
            p_mine = min(0.95, hid_mine * w_mine[c] / sum_mine)
            p_opp = min(0.95 - p_mine, hid_opp * w_opp[c] / sum_opp)
            values[c] = 0.9 * ((1.0 - p_mine - p_opp) + 2.0 * p_opp)

    vals = [0.0] * NC
    for c, v in values.items():
        vals[idx(c)] = v
    follow = lookahead(vals, LOOKAHEAD)

    def out_of_time():
        return time.perf_counter() - START > PLAN_BUDGET

    occupied = set(my_pos.values()) | set(enemy_pos.values())
    actions = []
    destinations = set()
    targets = []
    pending = []
    # Cells we will own after this round's claims; spawning may use them.
    claimed_now = []

    # Attacks resolve on starting positions, so attacking always beats fleeing.
    # A second attack on the same enemy is wasted, so spread attackers over targets,
    # placing the units with the fewest options first.
    adjacent = {uid: [eid for eid, e in enemy_pos.items() if manhattan(e, p) == 1]
                for uid, p in my_pos.items()}
    attacked = set()
    threatened = {uid for uid, adj in adjacent.items() if adj}
    for uid in sorted(threatened, key=lambda u: len(adjacent[u])):
        fresh = [e for e in adjacent[uid] if e not in attacked]
        if fresh:
            attacked.add(fresh[0])
            actions.append({"unit": uid, "type": "attack", "target": fresh[0]})
            destinations.add(my_pos[uid])
        else:
            pending.append(uid)

    for uid, (x, y) in my_pos.items():
        if uid in threatened:
            continue
        owner, vis = grid[(x, y)]
        if vis and owner != me:
            actions.append({"unit": uid, "type": "claim"})
            destinations.add((x, y))
            targets.append((x, y))
            claimed_now.append((x, y))
            continue
        pending.append(uid)

    # A threatened unit whose enemy is already covered still does useful work: claim if it can.
    for uid in [u for u in pending if u in threatened]:
        x, y = my_pos[uid]
        owner, vis = grid[(x, y)]
        if vis and owner != me:
            pending.remove(uid)
            actions.append({"unit": uid, "type": "claim"})
            destinations.add((x, y))
            targets.append((x, y))

    # Per-unit candidates sorted by base score; the crowd penalty only lowers scores,
    # so each search can stop as soon as the base score falls below the best found.
    cands = {}
    for uid in pending:
        dist = bfs(my_pos[uid], occupied - {my_pos[uid]})
        lst = []
        for c, d in dist.items():
            if d == 0 or d + 1 > turns_left:
                continue
            v = values[c]
            if v <= 0:
                continue
            lst.append((best_rate(v, follow, c, d, turns_left), c))
        lst.sort(reverse=True)
        cands[uid] = lst

    def best_target(uid):
        best, best_s = None, 0.0
        for base, c in cands[uid]:
            if base <= best_s:
                break
            if c in targets:
                continue
            crowd = sum(1 for t in targets if manhattan(t, c) <= 2)
            s = base - CROWD_PENALTY * crowd
            if s > best_s:
                best, best_s = c, s
        return best, best_s

    def contested(n):
        return any(manhattan(n, e) == 1 for e in enemy_pos.values())

    # Greedy: the unit with the strongest target picks first.
    while pending:
        if out_of_time():
            # Out of planning time: step each remaining unit onto its best free neighbor
            # rather than idling.
            for uid in list(pending):
                pending.remove(uid)
                x, y = my_pos[uid]
                opts = [n for n in neighbors(x, y)
                        if n not in occupied and n not in destinations and values[n] > 0]
                if not opts:
                    destinations.add((x, y))
                    continue
                n = max(opts, key=lambda c: values[c])
                destinations.add(n)
                actions.append({"unit": uid, "type": "move", "to": [n[0], n[1]]})
            break
        choice = max(((best_target(uid), uid) for uid in pending), key=lambda t: t[0][1])
        (tgt, _), uid = choice
        pending.remove(uid)
        x, y = my_pos[uid]
        if tgt is None:
            destinations.add((x, y))
            continue
        targets.append(tgt)
        back = bfs(tgt, occupied - {my_pos[uid]})
        # Prefer the shortest-path step that is uncontested and claimable. A contested step
        # may bump into an enemy heading for the same cell; idling every time wastes the turn.
        step = None
        for n in neighbors(x, y):
            if n in occupied or n in destinations or n not in back:
                continue
            key = (back[n], contested(n), -values[n])
            if step is None or key < step[0]:
                step = (key, n)
        if step is not None and step[0][1] and rng.random() > CONTESTED_MOVE_P:
            step = None
        if step is None:
            destinations.add((x, y))
            continue
        step = step[1]
        destinations.add(step)
        actions.append({"unit": uid, "type": "move", "to": [step[0], step[1]]})
    for uid in pending:
        destinations.add(my_pos[uid])

    out = {"actions": actions}

    # Spawn cost and adjacency are settled after this round's claims, so a unit claiming
    # its second cell can pay for a spawn the same round. Only unthreatened claims count:
    # a killed unit's claim never lands.
    projected = my_score + len(claimed_now)
    if (len(my_pos) < MAX_UNITS and projected >= 2 and turns_left >= SPAWN_MIN_TURNS_LEFT
            and not out_of_time()):
        owned = {c for c, (o, vis) in grid.items() if vis and o == me}
        owned.update(claimed_now)
        best, best_s = None, None
        seen = set()
        for c in owned:
            for n in neighbors(*c):
                if n in seen or n in owned:
                    continue
                seen.add(n)
                if n in occupied or n in destinations:
                    continue
                if any(manhattan(n, e) <= 2 for e in enemy_pos.values()):
                    continue
                # A spawn on a claimable cell claims on its first turn.
                s = best_rate(values[n], follow, n, 1, turns_left)
                s += 0.02 * min(5, min((manhattan(n, u) for u in my_pos.values()), default=5))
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
