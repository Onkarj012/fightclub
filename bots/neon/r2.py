#!/usr/bin/env python3
"""Fightclub Round 2 bot — spatial fog diffusion, claim-aware routing, radius-4 spawns, proactive raider intercepts."""

import json
import sys

DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))
LANE_SLOTS = (-10.0, -6.0, -2.0, 2.0, 6.0, 10.0)
FOG_DECAY = (0.0, 4.6, 2.6, 1.45, 0.75, 0.35, 0.15)


def parse_pos(unit):
    pos = unit.get("position")
    if isinstance(pos, (list, tuple)) and len(pos) >= 2:
        return int(pos[0]), int(pos[1])
    if isinstance(pos, dict):
        return int(pos["x"]), int(pos["y"])
    return int(unit["x"]), int(unit["y"])


def l1_dist_1d(seeds, w, h):
    """Two-pass exact L1 distance transform on a flat w*h grid."""
    dist = [99] * (w * h)
    if not seeds:
        return dist
    for idx in seeds:
        dist[idx] = 0
    for y in range(h):
        base = y * w
        if y > 0:
            pbase = base - w
            for x in range(w):
                idx = base + x
                d = dist[idx]
                if x > 0 and dist[idx - 1] + 1 < d:
                    d = dist[idx - 1] + 1
                if dist[pbase + x] + 1 < d:
                    d = dist[pbase + x] + 1
                dist[idx] = d
        else:
            for x in range(1, w):
                if dist[x - 1] + 1 < dist[x]:
                    dist[x] = dist[x - 1] + 1
    for y in range(h - 1, -1, -1):
        base = y * w
        if y + 1 < h:
            nbase = base + w
            for x in range(w - 1, -1, -1):
                idx = base + x
                d = dist[idx]
                if x + 1 < w and dist[idx + 1] + 1 < d:
                    d = dist[idx + 1] + 1
                if dist[nbase + x] + 1 < d:
                    d = dist[nbase + x] + 1
                dist[idx] = d
        else:
            for x in range(w - 2, -1, -1):
                idx = base + x
                if dist[idx + 1] + 1 < dist[idx]:
                    dist[idx] = dist[idx + 1] + 1
    return dist


def solve_d1_attacks(my_units, enemies, grid, player, enemy_player, enemy_score, w, h):
    """Exact max-kills, min-opportunity-cost assignment for adjacent (dist 1) attacks."""
    enemy_by_id = {e[0]: e for e in enemies}
    adj_units = []
    adj_map = {}

    for u in my_units:
        uid, ux, uy = u
        targets = [e[0] for e in enemies if abs(ux - e[1]) + abs(uy - e[2]) == 1]
        if targets:
            adj_units.append(u)
            adj_map[uid] = targets

    if not adj_units:
        return {}, set()

    enemy_prio = {}
    for eid, ex, ey in enemies:
        prio = 10.0
        g = grid[ey][ex]
        if g == player:
            prio += 8.0
        elif g == -1:
            prio += 4.0
        if enemy_score < 2:
            prio += 5.0
        for dx, dy in DIRS:
            nx, ny = ex + dx, ey + dy
            if 0 <= nx < w and 0 <= ny < h and grid[ny][nx] == player:
                prio += 1.2
        enemy_prio[eid] = prio

    unit_cost = {}
    for uid, ux, uy in adj_units:
        g = grid[uy][ux]
        unit_cost[uid] = 4.0 if g == enemy_player else (2.0 if g == -1 else 0.0)

    best_score = (-1, -1e9, -100, -1e9)
    best_assign = {}
    cur_assign = {}
    covered = set()
    n_adj = len(adj_units)

    def dfs(idx, prio_sum, attackers, cost_sum):
        nonlocal best_score, best_assign
        if len(covered) + (n_adj - idx) < best_score[0]:
            return
        if idx == n_adj:
            score = (len(covered), prio_sum, -attackers, -cost_sum)
            if score > best_score:
                best_score = score
                best_assign = dict(cur_assign)
            return

        uid = adj_units[idx][0]
        u_cost = unit_cost[uid]
        for eid in adj_map[uid]:
            if eid not in covered:
                covered.add(eid)
                cur_assign[uid] = eid
                dfs(idx + 1, prio_sum + enemy_prio[eid], attackers + 1, cost_sum + u_cost)
                del cur_assign[uid]
                covered.remove(eid)

        dfs(idx + 1, prio_sum, attackers, cost_sum)

    dfs(0, 0.0, 0, 0.0)

    actions = {}
    killed = set()
    for uid, eid in best_assign.items():
        if eid in enemy_by_id:
            actions[uid] = {"unit": uid, "type": "attack", "target": eid}
            killed.add(eid)
    return actions, killed


def assign_lanes(my_units):
    k = len(my_units)
    if k == 0:
        return {}
    if k >= len(LANE_SLOTS):
        slots = list(LANE_SLOTS[:k])
    elif k == 1:
        slots = [0.0]
    else:
        step = (len(LANE_SLOTS) - 1) / (k - 1)
        slots = [LANE_SLOTS[int(round(i * step))] for i in range(k)]
    ordered = sorted(my_units, key=lambda u: (u[1] - u[2], u[0]))
    return {u[0]: slots[i] for i, u in enumerate(ordered)}


def decide(state):
    player = int(state.get("player", 0))
    enemy_player = 1 - player
    turn = int(state.get("turn", 0))
    scores = state.get("scores", [0, 0])
    my_score = int(scores[player]) if len(scores) > player else 0
    enemy_score = int(scores[enemy_player]) if len(scores) > enemy_player else 0

    cells = state.get("cells") or []
    if not cells or not cells[0]:
        return {"actions": []}
    h = len(cells)
    w = len(cells[0])

    my_units_map = {}
    for raw in state.get("units", []):
        uid = int(raw["id"])
        ux, uy = parse_pos(raw)
        if 0 <= ux < w and 0 <= uy < h:
            my_units_map[uid] = (uid, ux, uy)

    if not my_units_map:
        return {"actions": []}

    my_units = [my_units_map[uid] for uid in sorted(my_units_map)]

    enemy_map = {}
    for raw in state.get("visible_units", []):
        if raw.get("owner") != player:
            eid = int(raw["id"])
            ex, ey = parse_pos(raw)
            if 0 <= ex < w and 0 <= ey < h:
                enemy_map[eid] = (eid, ex, ey)
    enemies = [enemy_map[eid] for eid in sorted(enemy_map)]

    all_occupied = {(u[1], u[2]) for u in my_units} | {(e[1], e[2]) for e in enemies}

    # Compact board grid: -2 = unseen, -1 = visible neutral, 0/1 = visible player.
    grid = [[-2] * w for _ in range(h)]
    vis_my = 0
    vis_enemy = 0
    unseen_count = 0

    for y in range(h):
        row = cells[y]
        g_row = grid[y]
        for x in range(w):
            c = row[x]
            if c.get("visible"):
                o = c.get("owner")
                if o is None:
                    g_row[x] = -1
                else:
                    g_row[x] = o
                    if o == player:
                        vis_my += 1
                    elif o == enemy_player:
                        vis_enemy += 1
            else:
                unseen_count += 1

    hidden_my = max(0, my_score - vis_my)
    hidden_enemy = max(0, enemy_score - vis_enemy)
    hidden_neutral = max(0, unseen_count - hidden_my - hidden_enemy)

    max_prog = float((w - 1) + (h - 1))
    cx = (w - 1) * 0.5
    cy = (h - 1) * 0.5
    c_denom = cx + cy if (cx + cy) > 0.0 else 1.0
    p0 = (player == 0)

    def progress(x, y):
        return float(x + y) if p0 else float((w - 1 - x) + (h - 1 - y))

    def center_bonus(x, y):
        v = 1.0 - (abs(x - cx) + abs(y - cy)) / c_denom
        return v if v > 0.0 else 0.0

    # Step 1: Exact distance-1 combat attacks.
    actions_by_uid, killed_enemies = solve_d1_attacks(
        my_units, enemies, grid, player, enemy_player, enemy_score, w, h
    )
    surviving_enemies = [e for e in enemies if e[0] not in killed_enemies]
    surviving_enemy_pos = {(e[1], e[2]) for e in surviving_enemies}
    remaining_units = [u for u in my_units if u[0] not in actions_by_uid]
    fixed_attacker_positions = {(u[1], u[2]) for u in my_units if u[0] in actions_by_uid}

    # Cells already occupied by non-attacking friendly units on unowned squares will be claimed this turn.
    claiming_positions = {
        (u[1], u[2]) for u in remaining_units if grid[u[2]][u[1]] != player
    }

    # Step 2: Multi-step spatial fog diffusion + decayed opening directional prior.
    vis_e_seeds = []
    vis_m_seeds = []
    vis_n_seeds = []
    for y in range(h):
        g_row = grid[y]
        base = y * w
        for x in range(w):
            g = g_row[x]
            if g == -2:
                continue
            if (x, y) in claiming_positions or g == player:
                vis_m_seeds.append(base + x)
            elif g == enemy_player:
                vis_e_seeds.append(base + x)
            else:
                vis_n_seeds.append(base + x)
    for _, ex, ey in surviving_enemies:
        vis_e_seeds.append(ey * w + ex)

    d_vis_e = l1_dist_1d(vis_e_seeds, w, h)
    d_vis_m = l1_dist_1d(vis_m_seeds, w, h)
    d_vis_n = l1_dist_1d(vis_n_seeds, w, h)

    base_val = [[0.0] * w for _ in range(h)]
    early_game = turn < 26
    enemy_cell_val = 2.8 if early_game else 3.7
    neutral_cell_val = 0.92 if (turn >= 45 and enemy_score >= 25) else 1.0
    dir_w = (42.0 - turn) / 42.0 if turn < 42 else 0.0
    has_hidden_value = unseen_count > 0 and (hidden_enemy > 0 or hidden_neutral > 0)

    for y in range(h):
        g_row = grid[y]
        bv_row = base_val[y]
        base = y * w
        for x in range(w):
            if (x, y) in claiming_positions:
                continue
            g = g_row[x]
            if g == enemy_player:
                bv_row[x] = enemy_cell_val
            elif g == -1:
                if early_game:
                    bv_row[x] = 1.0 + 0.25 * center_bonus(x, y) + 0.18 * (progress(x, y) / max_prog)
                else:
                    bv_row[x] = neutral_cell_val
            elif g == -2 and has_hidden_value:
                if dir_w > 0.0:
                    p = progress(x, y) / max_prog
                    q = 1.0 - p
                    w_e = 1.0 + dir_w * (2.4 * p * p - 0.9)
                    w_m = 1.0 + dir_w * (2.4 * q * q - 0.9)
                    w_n = 0.85 + dir_w * (0.75 * (1.0 - abs(p - 0.55)) - 0.4)
                else:
                    w_e = 1.0
                    w_m = 1.0
                    w_n = 0.85

                idx = base + x
                de = d_vis_e[idx]
                dm = d_vis_m[idx]
                dn = d_vis_n[idx]
                if 1 <= de <= 6:
                    w_e += 1.25 * FOG_DECAY[de]
                if 1 <= dm <= 6:
                    w_m += 1.35 * FOG_DECAY[dm]
                if 1 <= dn <= 4:
                    w_n += 0.55 * FOG_DECAY[dn]

                r_e = hidden_enemy * w_e
                r_n = hidden_neutral * w_n
                r_m = hidden_my * w_m
                tot = r_e + r_n + r_m + 1e-9
                fv = (enemy_cell_val * 0.50) * (r_e / tot) + (0.44 * neutral_cell_val) * (r_n / tot)

                # Discount fog tucked behind our cleared territory; prioritize deep unexplored fog.
                if dm <= 3 and de > dm + 2:
                    fv *= 0.52
                elif dm >= 4 and hidden_enemy >= 15:
                    fv *= 1.15
                bv_row[x] = fv

    # Cluster value: rewards contiguous unowned patches and verified visibility.
    cluster_val = [[0.0] * w for _ in range(h)]
    valuable_cells = []
    for y in range(h):
        bv_row = base_val[y]
        cv_row = cluster_val[y]
        g_row = grid[y]
        base = y * w
        for x in range(w):
            bv = bv_row[x]
            if bv > 0.05:
                nbr_sum = 0.0
                if x + 1 < w:
                    nbr_sum += bv_row[x + 1]
                if x > 0:
                    nbr_sum += bv_row[x - 1]
                if y + 1 < h:
                    nbr_sum += base_val[y + 1][x]
                if y > 0:
                    nbr_sum += base_val[y - 1][x]
                cv = bv + 0.25 * nbr_sum + (0.32 if g_row[x] != -2 else 0.0)
                cv_row[x] = cv
                valuable_cells.append((x, y, cv, base + x))

    # Step 3: Disciplined trade-willingness with proactive stranded-unit raider intercepts.
    enemies_on_my_cells = sum(1 for _, ex, ey in surviving_enemies if grid[ey][ex] == player)
    fragile_army = len(my_units) < 6 and my_score < 2 + enemies_on_my_cells

    def local_richness(px, py, target_owner):
        total = 0.0
        y0 = 0 if py < 2 else py - 2
        y1 = h if py + 3 > h else py + 3
        for ny in range(y0, y1):
            rem = 2 - abs(ny - py)
            x0 = 0 if px < rem else px - rem
            x1 = w if px + rem + 1 > w else px + rem + 1
            g_row = grid[ny]
            for nx in range(x0, x1):
                if target_owner == enemy_player and (nx, ny) in claiming_positions:
                    continue
                g = g_row[nx]
                if g == target_owner:
                    total += 2.4
                elif g == -1:
                    total += 0.5
        return total

    unit_rich = {}
    enemy_raid = {}
    trade_pref = {}
    if surviving_enemies:
        for uid, ux, uy in remaining_units:
            unit_rich[uid] = local_richness(ux, uy, enemy_player)
        for eid, ex, ey in surviving_enemies:
            r = local_richness(ex, ey, player)
            if grid[ey][ex] == player:
                r += 4.0
            enemy_raid[eid] = r

        for uid, ux, uy in remaining_units:
            ur = unit_rich[uid]
            for eid, ex, ey in surviving_enemies:
                tp = -6.0
                if enemy_score < 2 and turn >= 5:
                    tp = 14.0
                    for ouid, oux, ouy in remaining_units:
                        if ouid != uid and abs(oux - ex) + abs(ouy - ey) <= 2:
                            tp += 3.0
                            break
                elif not fragile_army and turn < 188:
                    if ur < 0.8 and enemy_raid[eid] >= 12.0:
                        tp = 4.2
                    elif grid[ey][ex] == enemy_player and ur < 3.5 and enemy_raid[eid] >= 5.5:
                        # Enemy is moving (no free claim gifted); stranded unit intercepts raider.
                        tp = 4.2
                if fragile_army:
                    tp -= 8.0
                trade_pref[(uid, eid)] = tp

    # Step 4: Precompute flat 1D unblocked distances + O(1) top-2 Voronoi lookup per cell.
    lanes = assign_lanes(my_units)
    unblocked = {}
    for uid, ux, uy in remaining_units:
        ub = []
        for d_idx, (dx, dy) in enumerate(DIRS):
            nx, ny = ux + dx, uy + dy
            if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in all_occupied:
                ub.append((1 << d_idx, nx, ny))
        unblocked[uid] = ub

    n_cells = w * h
    u_dists = {}
    best1_d = [999] * n_cells
    best1_u = [-1] * n_cells
    best2_d = [999] * n_cells

    for uid, ux, uy in remaining_units:
        ub = unblocked[uid]
        if not ub:
            u_dists[uid] = None
            continue
        darr = [999] * n_cells
        if len(ub) == 4:
            for y in range(h):
                dy = abs(y - uy)
                base = y * w
                for x in range(w):
                    d = abs(x - ux) + dy
                    idx = base + x
                    darr[idx] = d
                    if d < best1_d[idx]:
                        best2_d[idx] = best1_d[idx]
                        best1_d[idx] = d
                        best1_u[idx] = uid
                    elif d < best2_d[idx]:
                        best2_d[idx] = d
        else:
            for y in range(h):
                base = y * w
                for x in range(w):
                    if x == ux and y == uy:
                        d = 0
                    else:
                        d = 999
                        for _, nx, ny in ub:
                            cand = 1 + abs(x - nx) + abs(y - ny)
                            if cand < d:
                                d = cand
                    idx = base + x
                    darr[idx] = d
                    if d < best1_d[idx]:
                        best2_d[idx] = best1_d[idx]
                        best1_d[idx] = d
                        best1_u[idx] = uid
                    elif d < best2_d[idx]:
                        best2_d[idx] = d
        u_dists[uid] = darr

    def calc_first_mask(uid, ux, uy, tx, ty):
        ub = unblocked[uid]
        if not ub or (tx == ux and ty == uy):
            return 0
        best = 999
        mask = 0
        for bit, nx, ny in ub:
            d = 1 + abs(tx - nx) + abs(ty - ny)
            if d < best:
                best = d
                mask = bit
            elif d == best:
                mask |= bit
        return mask

    # Step 5: Target assignment — movers reserve targets first with O(1) Voronoi discount.
    movers = []
    claimers = []
    for u in remaining_units:
        if grid[u[2]][u[1]] == player:
            movers.append(u)
        else:
            claimers.append(u)

    vis_val_indices = [idx for x, y, _, idx in valuable_cells if grid[y][x] != -2]

    def mover_sort_key(u):
        darr = u_dists[u[0]]
        if darr is None or not vis_val_indices:
            return (99, u[0])
        best_d = 99
        for idx in vis_val_indices:
            d = darr[idx]
            if d < best_d:
                best_d = d
        return (best_d, u[0])

    ordered_remaining = sorted(movers, key=mover_sort_key) + claimers
    res_mult = [[1.0] * w for _ in range(h)]
    chosen_target = {}
    rem_turns = max(1, 200 - turn)
    lat_w = 0.35 if turn < 25 else 0.10

    for u in ordered_remaining:
        uid, ux, uy = u
        darr = u_dists[uid]
        is_mover = (grid[uy][ux] == player)
        if darr is None:
            chosen_target[uid] = None
            continue

        lane_lat = lanes.get(uid, 0.0)
        best_t_score = -1.0
        best_t = None

        for x, y, cv, idx in valuable_cells:
            d = darr[idx]
            if d == 0 or d >= 999:
                continue
            v = cv * res_mult[y][x]
            if v <= 0.05:
                continue
            if turn >= 191 and d > rem_turns:
                v *= 0.02

            min_other = best2_d[idx] if best1_u[idx] == uid else best1_d[idx]
            if min_other < d:
                v *= 0.40

            if surviving_enemies:
                for eid, ex, ey in surviving_enemies:
                    if abs(x - ex) + abs(y - ey) == 1 and trade_pref[(uid, eid)] < 3.0:
                        v *= 0.20 if grid[ey][ex] != enemy_player else 0.55
                        break

            lat_align = 1.0 - abs((x - y) - lane_lat) / 14.0
            if lat_align < 0.0:
                lat_align = 0.0
            t_score = (v + lat_w * lat_align) / (d + 0.65)
            if t_score > best_t_score:
                best_t_score = t_score
                best_t = (x, y)

        # High-priority enemy intercept.
        for eid, ex, ey in surviving_enemies:
            tp = trade_pref[(uid, eid)]
            if tp < 3.5:
                continue
            if abs(ux - ex) + abs(uy - ey) <= 5:
                best_adj_d = 999
                best_adj_cell = None
                for dx, dy in DIRS:
                    nx, ny = ex + dx, ey + dy
                    if 0 <= nx < w and 0 <= ny < h:
                        d_adj = darr[ny * w + nx]
                        if d_adj < best_adj_d:
                            best_adj_d = d_adj
                            best_adj_cell = (nx, ny)
                if best_adj_cell is not None and best_adj_d < 999:
                    intercept_score = (2.0 + 0.50 * tp) / (best_adj_d + 0.5)
                    if intercept_score > best_t_score:
                        best_t_score = intercept_score
                        best_t = best_adj_cell

        chosen_target[uid] = best_t
        if best_t is not None and is_mover:
            tx, ty = best_t
            y0 = 0 if ty < 2 else ty - 2
            y1 = h if ty + 3 > h else ty + 3
            for ny in range(y0, y1):
                rem_d = 2 - abs(ny - ty)
                x0 = 0 if tx < rem_d else tx - rem_d
                x1 = w if tx + rem_d + 1 > w else tx + rem_d + 1
                rm_row = res_mult[ny]
                for nx in range(x0, x1):
                    md = abs(nx - tx) + abs(ny - ty)
                    if md == 0:
                        rm_row[nx] = 0.0
                    elif md == 1:
                        rm_row[nx] *= 0.45
                    else:
                        rm_row[nx] *= 0.75

    # Step 6: Score every candidate action (CLAIM or MOVE) per remaining unit.
    unit_candidates = {}

    def tactical_enemy_score(uid, ux, uy, dx_pos, dy_pos, is_claim):
        if not surviving_enemies:
            return 0.0
        score = 0.0
        d1_enemies = 0
        ur = unit_rich.get(uid, 0.0)

        for eid, ex, ey in surviving_enemies:
            d = abs(dx_pos - ex) + abs(dy_pos - ey)
            tp = trade_pref[(uid, eid)]
            e_likely_claims = (grid[ey][ex] != enemy_player)

            if d == 1:
                d1_enemies += 1
                if tp >= 3.0:
                    if e_likely_claims:
                        score += min(7.5, 1.8 + 0.65 * tp)
                    else:
                        score += min(5.0, 1.0 + 0.45 * tp)
                elif (
                    not is_claim
                    and not e_likely_claims
                    and not fragile_army
                    and (grid[dy_pos][dx_pos] != player or ur < 1.0)
                ):
                    base_pen = 4.5 if grid[dy_pos][dx_pos] == enemy_player else 3.2
                    if ((turn + (uid >> 1) + player + dx_pos) & 1) == 1:
                        base_pen += 3.5
                    score -= base_pen
                else:
                    score -= 20.0
            elif d == 2:
                prev_d = abs(ux - ex) + abs(uy - ey)
                if tp >= 3.5 and d < prev_d:
                    score += 1.4
                elif tp < -1.0:
                    if not e_likely_claims:
                        if is_claim:
                            score -= 4.0 if fragile_army else 0.5
                        else:
                            if grid[dy_pos][dx_pos] == enemy_player and not fragile_army:
                                score -= 1.0
                            elif fragile_army:
                                score -= 6.5
                            elif ur < 1.0:
                                score -= 0.6
                            else:
                                score -= 2.2
                    else:
                        score -= 0.2

        if d1_enemies >= 2:
            score -= 18.0
        return score

    def is_endgame_safe(nx, ny):
        for _, ex, ey in surviving_enemies:
            ed = abs(nx - ex) + abs(ny - ey)
            if ed <= 1:
                return False
            if ed == 2 and grid[ey][ex] == enemy_player:
                return False
        return True

    for u in remaining_units:
        uid, ux, uy = u
        upos = (ux, uy)
        cur_g = grid[uy][ux]
        target = chosen_target[uid]
        cands = []

        if turn >= 199:
            claim_base = 30.0 if cur_g == enemy_player else (20.0 if cur_g == -1 else 1.0)
        elif turn == 198:
            claim_base = 30.0 if cur_g == enemy_player else (10.0 if cur_g == -1 else -6.0)
        elif turn == 197:
            claim_base = 28.0 if cur_g == enemy_player else (20.0 if cur_g == -1 else -5.0)
        elif turn == 196:
            claim_base = 26.0 if cur_g == enemy_player else (16.0 if cur_g == -1 else -4.0)
        else:
            claim_base = 20.0 if cur_g == enemy_player else (14.5 if cur_g == -1 else -5.0)

        claim_score = claim_base + tactical_enemy_score(uid, ux, uy, ux, uy, True)
        cands.append((claim_score, "claim", upos))

        if turn < 199:
            t_mask = calc_first_mask(uid, ux, uy, target[0], target[1]) if target is not None else 0
            if target is not None:
                tg = grid[target[1]][target[0]]
                t_bonus = 3.6 if tg == enemy_player else (2.8 if tg == -1 else 2.4)
                prev_t_dist = abs(ux - target[0]) + abs(uy - target[1])
            else:
                t_bonus = 0.0
                prev_t_dist = 0

            for bit, nx, ny in unblocked[uid]:
                npos = (nx, ny)
                no = grid[ny][nx]

                if turn == 198:
                    safe = is_endgame_safe(nx, ny)
                    if no == enemy_player:
                        m_score = 14.0 if safe else 5.0
                    elif no == -1:
                        m_score = 7.5 if safe else 2.5
                    else:
                        m_score = 0.0
                    m_score += tactical_enemy_score(uid, ux, uy, nx, ny, False)
                    cands.append((m_score, "move", npos))
                    continue

                # Continuation neighbors around destination (exclude cells already being claimed).
                e_nbrs = 0
                n_nbrs = 0
                fog_nbrs = 0
                for ddx, ddy in DIRS:
                    nnx, nny = nx + ddx, ny + ddy
                    if (nnx != ux or nny != uy) and 0 <= nnx < w and 0 <= nny < h:
                        if (nnx, nny) in claiming_positions:
                            continue
                        ng = grid[nny][nnx]
                        if ng == enemy_player:
                            e_nbrs += 1
                        elif ng == -1:
                            n_nbrs += 1
                        elif ng == -2:
                            fog_nbrs += 1

                if no == enemy_player:
                    m_score = 6.0
                    if e_nbrs >= 1:
                        m_score += 1.6
                        if e_nbrs == 1:
                            m_score += 0.35
                        elif e_nbrs == 2:
                            m_score += 0.20
                    elif n_nbrs >= 1:
                        m_score += 0.7
                    elif fog_nbrs >= 1:
                        m_score += 0.4
                    if turn == 196 and cur_g == -1 and e_nbrs >= 1 and is_endgame_safe(nx, ny):
                        m_score += 11.5
                    if turn in (195, 196) and cur_g == player and e_nbrs >= 1:
                        m_score += 2.5
                elif no == -1:
                    m_score = 3.5 if early_game else 2.6
                    if e_nbrs >= 1:
                        m_score += 1.6
                    elif n_nbrs >= 1:
                        m_score += 0.6
                    elif fog_nbrs >= 1:
                        m_score += 0.3
                    if early_game:
                        u_nbrs = e_nbrs + n_nbrs
                        if u_nbrs == 1:
                            m_score += 0.25
                        elif u_nbrs == 2:
                            m_score += 0.15
                else:
                    m_score = 0.8 if (not early_game and e_nbrs >= 1) else 0.0

                if target is not None:
                    if t_mask & bit:
                        m_score += t_bonus
                    else:
                        new_t_dist = abs(nx - target[0]) + abs(ny - target[1])
                        if new_t_dist < prev_t_dist:
                            m_score += 0.5 * t_bonus
                        elif new_t_dist > prev_t_dist:
                            m_score -= 0.7

                m_score += 0.18 * cluster_val[ny][nx]

                if turn < 25:
                    m_score += 0.45 * center_bonus(nx, ny) + 0.22 * (progress(nx, ny) / max_prog)

                for ax, ay in fixed_attacker_positions:
                    if abs(nx - ax) + abs(ny - ay) == 1:
                        m_score -= 0.35

                m_score += tactical_enemy_score(uid, ux, uy, nx, ny, False)
                cands.append((m_score, "move", npos))

        cands.sort(key=lambda item: (item[0], item[1] == "claim", -item[2][1], -item[2][0]), reverse=True)
        unit_candidates[uid] = cands

    # Step 7: Fast branch-and-bound joint non-conflicting move selection.
    def dfs_order_key(u):
        c = unit_candidates[u[0]]
        gap = (c[0][0] - c[1][0]) if len(c) >= 2 else 1e9
        return (-gap, u[0])

    dfs_units = sorted(remaining_units, key=dfs_order_key)
    n_rem = len(dfs_units)
    cand_lists = [unit_candidates[u[0]][:5] for u in dfs_units]
    suffix_max = [0.0] * (n_rem + 1)
    for i in range(n_rem - 1, -1, -1):
        suffix_max[i] = suffix_max[i + 1] + cand_lists[i][0][0]

    best_joint_score = -1e18
    best_joint_plan = [c[0][1:] for c in cand_lists]
    cur_plan = []
    used_move_dests = set()
    chosen_end_positions = []
    nodes = 0

    def joint_dfs(idx, acc_score):
        nonlocal best_joint_score, best_joint_plan, nodes
        if nodes >= 600:
            return
        if acc_score + suffix_max[idx] <= best_joint_score + 1e-9:
            return
        if idx == n_rem:
            best_joint_score = acc_score
            best_joint_plan = list(cur_plan)
            return

        nodes += 1
        for sc, act_type, dest in cand_lists[idx]:
            if act_type == "move" and dest in used_move_dests:
                continue
            dx_p, dy_p = dest
            clump_pen = 0.0
            for px, py in chosen_end_positions:
                if abs(dx_p - px) + abs(dy_p - py) == 1:
                    clump_pen += 0.55

            if act_type == "move":
                used_move_dests.add(dest)
            chosen_end_positions.append(dest)
            cur_plan.append((act_type, dest))

            joint_dfs(idx + 1, acc_score + sc - clump_pen)

            cur_plan.pop()
            chosen_end_positions.pop()
            if act_type == "move":
                used_move_dests.remove(dest)

    joint_dfs(0, 0.0)

    reserved_move_dests = set()
    post_friendly_positions = list(fixed_attacker_positions)
    guaranteed_claim_cells = set()

    for u, (act_type, dest) in zip(dfs_units, best_joint_plan):
        uid, ux, uy = u
        if act_type == "move":
            actions_by_uid[uid] = {"unit": uid, "type": "move", "to": [dest[0], dest[1]]}
            reserved_move_dests.add(dest)
            post_friendly_positions.append(dest)
        else:
            actions_by_uid[uid] = {"unit": uid, "type": "claim"}
            post_friendly_positions.append((ux, uy))
            g = grid[uy][ux]
            if g != -2 and g != player:
                if all(abs(ux - ex) + abs(uy - ey) > 1 for _, ex, ey in surviving_enemies):
                    guaranteed_claim_cells.add((ux, uy))

    # Step 8: Spawn selection — radius-4 richness, anti-crowding, decayed early progress bias.
    guaranteed_claims = len(guaranteed_claim_cells)
    post_claims_score = my_score - enemies_on_my_cells + guaranteed_claims
    spawn_pos = None

    if len(my_units) < 6 and turn <= 196 and post_claims_score >= 2:
        spawn_val = [row[:] for row in base_val]
        for rx, ry in reserved_move_dests:
            spawn_val[ry][rx] = 0.0

        best_spawn_score = -1e9
        best_spawn = None

        for y in range(h):
            g_row = grid[y]
            for x in range(w):
                g = g_row[x]
                if g == -2:
                    continue
                pos = (x, y)
                if pos in all_occupied or pos in reserved_move_dests:
                    continue

                adj_safe_owned = False
                has_blind_nbr = False
                e_nbr = 0
                n_nbr = 0
                for dx, dy in DIRS:
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < w and 0 <= ny < h:
                        ng = grid[ny][nx]
                        if ng == -2:
                            has_blind_nbr = True
                        else:
                            if (ng == player and (nx, ny) not in surviving_enemy_pos) or (nx, ny) in guaranteed_claim_cells:
                                adj_safe_owned = True
                            if (nx, ny) not in claiming_positions and (nx, ny) not in reserved_move_dests:
                                if ng == enemy_player:
                                    e_nbr += 1
                                elif ng == -1:
                                    n_nbr += 1
                if not adj_safe_owned:
                    continue

                adj_enemy = False
                ed2_pen = 0.0
                for _, ex, ey in surviving_enemies:
                    ed = abs(x - ex) + abs(y - ey)
                    if ed == 1:
                        adj_enemy = True
                        break
                    if ed == 2:
                        ed2_pen += 12.0 if grid[ey][ex] == enemy_player else 3.5
                if adj_enemy:
                    continue

                if turn == 196:
                    if g != enemy_player or (e_nbr + n_nbr) == 0 or ed2_pen > 0.0:
                        continue
                    s_score = 32.0
                elif turn == 195:
                    if g == enemy_player:
                        s_score = 30.0
                    elif g == -1 and e_nbr > 0:
                        s_score = 12.0
                    else:
                        continue
                else:
                    if g == enemy_player:
                        s_score = 30.0
                    elif g == -1:
                        s_score = 12.0
                    else:
                        if turn > 191:
                            continue
                        s_score = 0.0

                s_score -= ed2_pen
                if has_blind_nbr and turn >= 10:
                    s_score -= 2.0

                # Local richness out to radius 4 (excluding claimed and move-reserved cells).
                y0 = 0 if y < 4 else y - 4
                y1 = h if y + 5 > h else y + 5
                for ny in range(y0, y1):
                    ady = abs(ny - y)
                    rem_x = 4 - ady
                    x0 = 0 if x < rem_x else x - rem_x
                    x1 = w if x + rem_x + 1 > w else x + rem_x + 1
                    sv_row = spawn_val[ny]
                    for nx in range(x0, x1):
                        md = ady + abs(nx - x)
                        if md == 1:
                            s_score += 2.7 * sv_row[nx]
                        elif md == 2:
                            s_score += 1.15 * sv_row[nx]
                        elif md == 3:
                            s_score += 0.45 * sv_row[nx]
                        elif md == 4:
                            s_score += 0.18 * sv_row[nx]

                # Spacing & anti-crowding from post-action friendly positions.
                if post_friendly_positions:
                    min_d = 99
                    near2 = 0
                    near4 = 0
                    for px, py in post_friendly_positions:
                        fd = abs(x - px) + abs(y - py)
                        if fd < min_d:
                            min_d = fd
                        if fd <= 2:
                            near2 += 1
                        if fd <= 4:
                            near4 += 1
                    if turn < 10:
                        s_score += (min_d if min_d < 6 else 6) * 2.2
                        if min_d == 1:
                            s_score -= 3.0
                    else:
                        s_score += (min_d if min_d < 7 else 7) * 2.4 - near2 * 3.5 - near4 * 1.2

                # Opening forward/center push (decays to 0 by turn 35).
                if turn < 10:
                    s_score += 1.2 * progress(x, y) + 4.0 * center_bonus(x, y)
                elif turn < 35:
                    w_p = (35.0 - turn) / 25.0
                    s_score += 0.30 * w_p * progress(x, y) + 1.8 * w_p * center_bonus(x, y)

                if s_score > best_spawn_score:
                    best_spawn_score = s_score
                    best_spawn = pos

        if best_spawn is not None and best_spawn_score > -12.0:
            spawn_pos = [best_spawn[0], best_spawn[1]]

    # Step 9: Strict final output validation (guarantee zero invalid orders).
    valid_actions = []
    used_move_final = set()
    enemy_id_set = set(enemy_map.keys())

    for uid, ux, uy in my_units:
        act = actions_by_uid.get(uid)
        if not act:
            continue
        atype = act.get("type")
        if atype == "move":
            to = act.get("to")
            if isinstance(to, list) and len(to) == 2:
                tx, ty = int(to[0]), int(to[1])
                tpos = (tx, ty)
                if (
                    0 <= tx < w
                    and 0 <= ty < h
                    and abs(ux - tx) + abs(uy - ty) == 1
                    and tpos not in all_occupied
                    and tpos not in used_move_final
                ):
                    used_move_final.add(tpos)
                    valid_actions.append({"unit": uid, "type": "move", "to": [tx, ty]})
        elif atype == "attack":
            tid = act.get("target")
            if tid in enemy_id_set:
                _, ex, ey = enemy_map[tid]
                if abs(ux - ex) + abs(uy - ey) == 1:
                    valid_actions.append({"unit": uid, "type": "attack", "target": int(tid)})
        elif atype == "claim":
            valid_actions.append({"unit": uid, "type": "claim"})

    result = {"actions": valid_actions}
    if spawn_pos is not None:
        sx, sy = spawn_pos[0], spawn_pos[1]
        spos = (sx, sy)
        if (
            len(my_units) < 6
            and post_claims_score >= 2
            and 0 <= sx < w
            and 0 <= sy < h
            and grid[sy][sx] != -2
            and spos not in all_occupied
            and spos not in used_move_final
        ):
            adj_ok = False
            for dx, dy in DIRS:
                nx, ny = sx + dx, sy + dy
                if 0 <= nx < w and 0 <= ny < h:
                    if (grid[ny][nx] == player and (nx, ny) not in surviving_enemy_pos) or (nx, ny) in guaranteed_claim_cells:
                        adj_ok = True
                        break
            if adj_ok:
                result["spawn"] = spawn_pos

    return result


def main():
    raw = sys.stdin.read().strip()
    if not raw:
        sys.stdout.write('{"actions":[]}\n')
        return
    try:
        state = json.loads(raw)
        out = decide(state)
    except Exception:
        out = {"actions": []}
    sys.stdout.write(json.dumps(out, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main()
