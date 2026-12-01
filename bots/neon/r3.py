#!/usr/bin/env python3
"""Fightclub Round 3 bot — deep-fog enemy hunting, anti-ambush combat, multi-front spread, exact endgame search."""

import json
import sys

DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))
LANE_SLOTS = (-10.0, -6.0, -2.0, 2.0, 6.0, 10.0)
FOG_DECAY = (0.0, 4.6, 2.6, 1.45, 0.75, 0.35, 0.15)

SPAWN_OFFSETS = tuple(
    (dx, dy, 3.0 if md == 1 else (1.35 if md == 2 else (0.50 if md == 3 else 0.20)))
    for dy in range(-4, 5)
    for dx in range(-4, 5)
    for md in (abs(dx) + abs(dy),)
    if 1 <= md <= 4
)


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


def solve_d1_attacks(my_units, enemies, grid, player, enemy_player, enemy_score, turn, w, h):
    """Exact max-kills / turn-199 dominance assignment for adjacent (dist 1) attacks."""
    enemy_by_id = {e[0]: e for e in enemies}
    is_final = turn >= 199

    enemy_claim_v = {}
    if is_final:
        for eid, ex, ey in enemies:
            g = grid[ey][ex]
            enemy_claim_v[eid] = 2 if g == player else (1 if g == -1 else 0)

    adj_units = []
    adj_map = {}
    unit_cost = {}

    for u in my_units:
        uid, ux, uy = u
        g = grid[uy][ux]
        u_claim_v = 2 if g == enemy_player else (1 if g == -1 else 0)
        targets = []
        for eid, ex, ey in enemies:
            if abs(ux - ex) + abs(uy - ey) == 1:
                if is_final:
                    # On turn 199, claiming weakly dominates attacking whenever V_u > V_e or V_e == 0.
                    if enemy_claim_v[eid] > 0 and enemy_claim_v[eid] >= u_claim_v:
                        targets.append(eid)
                else:
                    targets.append(eid)
        if targets:
            adj_units.append(u)
            adj_map[uid] = targets
            unit_cost[uid] = float(u_claim_v) if is_final else (4.0 if g == enemy_player else (2.0 if g == -1 else 0.0))

    if not adj_units:
        return {}, set()

    enemy_prio = {}
    for eid, ex, ey in enemies:
        if is_final:
            enemy_prio[eid] = float(enemy_claim_v[eid])
            continue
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

    best_score = (-1e9, -1, -1e9, -100, -1e9)
    best_assign = {}
    cur_assign = {}
    covered = set()
    n_adj = len(adj_units)

    def dfs(idx, prio_sum, attackers, cost_sum):
        nonlocal best_score, best_assign
        if not is_final and len(covered) + (n_adj - idx) < best_score[1]:
            return
        if idx == n_adj:
            if is_final:
                score = (prio_sum - cost_sum, len(covered), prio_sum, -attackers, -cost_sum)
            else:
                score = (0.0, len(covered), prio_sum, -attackers, -cost_sum)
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
    p0 = player == 0

    def progress(x, y):
        return float(x + y) if p0 else float((w - 1 - x) + (h - 1 - y))

    def center_bonus(x, y):
        v = 1.0 - (abs(x - cx) + abs(y - cy)) / c_denom
        return v if v > 0.0 else 0.0

    # Step 1: Exact distance-1 combat attacks (with turn-199 dominance).
    actions_by_uid, killed_enemies = solve_d1_attacks(
        my_units, enemies, grid, player, enemy_player, enemy_score, turn, w, h
    )
    surviving_enemies = [e for e in enemies if e[0] not in killed_enemies]
    surviving_enemy_pos = {(e[1], e[2]) for e in surviving_enemies}
    remaining_units = [u for u in my_units if u[0] not in actions_by_uid]
    fixed_attacker_positions = {(u[1], u[2]) for u in my_units if u[0] in actions_by_uid}

    claiming_positions = {
        (u[1], u[2]) for u in remaining_units if grid[u[2]][u[1]] != player
    }

    # Step 2: Spatial fog diffusion + deep-fog enemy hunting + mid/late neutral discipline.
    vis_e_seeds = []
    vis_m_seeds = []
    my_u_seeds = [u[2] * w + u[1] for u in my_units]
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
    for _, ex, ey in surviving_enemies:
        vis_e_seeds.append(ey * w + ex)

    d_vis_e = l1_dist_1d(vis_e_seeds, w, h)
    d_vis_m = l1_dist_1d(vis_m_seeds, w, h)
    d_my_u = l1_dist_1d(my_u_seeds, w, h)

    early_game = turn < 26 or enemy_score < 20
    mid_late = turn >= 30 and enemy_score >= 25
    enemy_cell_val = 2.8 if early_game else 3.8
    dir_w = (42.0 - turn) / 42.0 if turn < 42 else 0.0
    has_hidden_value = unseen_count > 0 and (hidden_enemy > 0 or hidden_neutral > 0)

    if hidden_enemy >= 20 and hidden_enemy > vis_enemy * 2:
        fog_e_mult = 0.86
    elif hidden_enemy >= 15:
        fog_e_mult = 0.78
    else:
        fog_e_mult = 0.58
    fog_n_mult = 0.34 if mid_late else 0.44

    base_val = [[0.0] * w for _ in range(h)]
    fog_eg_val = [0.0] * (w * h)

    for y in range(h):
        g_row = grid[y]
        bv_row = base_val[y]
        base = y * w
        y_edge = y == 0 or y == h - 1
        for x in range(w):
            if (x, y) in claiming_positions:
                continue
            g = g_row[x]
            idx = base + x
            if g == enemy_player:
                bv_row[x] = enemy_cell_val
            elif g == -1:
                if early_game:
                    bv_row[x] = 1.0 + 0.25 * center_bonus(x, y) + 0.18 * (progress(x, y) / max_prog)
                elif mid_late:
                    if d_vis_e[idx] == 1:
                        bv_row[x] = 1.05
                    elif y_edge or x == 0 or x == w - 1:
                        bv_row[x] = 0.42
                    else:
                        bv_row[x] = 0.58
                else:
                    bv_row[x] = 0.92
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
                    w_n = 0.80

                de = d_vis_e[idx]
                dm = d_vis_m[idx]
                du = d_my_u[idx]
                if 1 <= de <= 6:
                    w_e += 1.35 * FOG_DECAY[de]
                if 1 <= dm <= 6:
                    w_m += 1.35 * FOG_DECAY[dm]
                if du >= 5 and hidden_enemy >= 15:
                    w_e += 0.55 if du >= 7 else 0.30

                r_e = hidden_enemy * w_e
                r_n = hidden_neutral * w_n
                r_m = hidden_my * w_m
                tot = r_e + r_n + r_m + 1e-9
                p_e = r_e / tot
                p_n = r_n / tot
                fv = (enemy_cell_val * fog_e_mult) * p_e + fog_n_mult * p_n

                if dm <= 3 and de > dm + 2:
                    fv *= 0.48
                elif du >= 7 and hidden_enemy >= 18:
                    fv *= 1.32
                elif du >= 5 and hidden_enemy >= 15:
                    fv *= 1.20
                bv_row[x] = fv
                if turn >= 194:
                    fog_eg_val[idx] = 0.65 * (2.0 * p_e + 0.8 * p_n)

    # Cluster value: rewards contiguous enemy patches and deep fog continents.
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
                g = g_row[x]
                vis_b = 0.35 if g == enemy_player else (0.14 if (g == -1 and not mid_late) else 0.0)
                cv = bv + 0.25 * nbr_sum + vis_b
                cv_row[x] = cv
                valuable_cells.append((x, y, cv, base + x, g))

    # Step 3: Asymmetric teleportation trade-willingness.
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
                    total += 0.35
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
                er = enemy_raid[eid]
                if enemy_score < 2 and turn >= 5:
                    tp = 16.0
                    for ouid, oux, ouy in remaining_units:
                        if ouid != uid and abs(oux - ex) + abs(ouy - ey) <= 2:
                            tp += 3.0
                            break
                elif fragile_army:
                    tp = -16.0
                elif ur < 0.8 and er >= 4.8 and turn < 198:
                    tp = 6.0
                elif ur <= 2.5 and (er >= 7.2 or (grid[ey][ex] == player and er >= 5.2)) and turn < 197:
                    tp = 5.0
                elif len(my_units) == 6 and turn < 192 and er - ur >= 8.0 and er >= 9.0:
                    tp = 4.5
                elif ur >= 4.8 and ur > er + 1.0:
                    diff = ur - er
                    tp = -(6.0 + 0.6 * diff)
                    if tp < -15.0:
                        tp = -15.0
                else:
                    tp = -6.0
                trade_pref[(uid, eid)] = tp

    # Step 4: Unblocked neighbor moves + compact Voronoi over valuable_cells.
    unblocked = {}
    for uid, ux, uy in remaining_units:
        ub = []
        for d_idx, (dx, dy) in enumerate(DIRS):
            nx, ny = ux + dx, uy + dy
            if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in all_occupied:
                ub.append((1 << d_idx, nx, ny))
        unblocked[uid] = ub

    def unit_dist_to(uid, ux, uy, tx, ty):
        ub = unblocked[uid]
        if not ub:
            return 999
        if tx == ux and ty == uy:
            return 0
        if len(ub) == 4:
            return abs(tx - ux) + abs(ty - uy)
        best = 999
        for _, nx, ny in ub:
            cand = 1 + abs(tx - nx) + abs(ty - ny)
            if cand < best:
                best = cand
        return best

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

    # Tactical combat evaluator shared by midgame and endgame.
    def tactical_enemy_score(uid, ux, uy, dx_pos, dy_pos, is_claim):
        if not surviving_enemies:
            return 0.0
        score = 0.0
        d1_enemies = 0
        ur = unit_rich.get(uid, 0.0)

        for eid, ex, ey in surviving_enemies:
            d = abs(dx_pos - ex) + abs(dy_pos - ey)
            tp = trade_pref[(uid, eid)]
            er = enemy_raid[eid]
            e_likely_claims = grid[ey][ex] != enemy_player

            if d == 1:
                d1_enemies += 1
                if tp >= 3.0:
                    if e_likely_claims:
                        score += min(7.5, 1.8 + 0.65 * tp)
                    else:
                        score += min(5.5, 1.2 + 0.50 * tp)
                else:
                    # Never step into d=1 of a non-trade enemy (defeats WAIT-ambushes and bounces).
                    score -= 20.0
            elif d == 2:
                prev_d = abs(ux - ex) + abs(uy - ey)
                if tp >= 3.5 and d < prev_d:
                    score += 1.6
                elif tp < -1.0:
                    if not e_likely_claims:
                        if is_claim:
                            score -= 4.5 if fragile_army else 0.7
                        else:
                            if fragile_army:
                                score -= 7.5
                            elif ur > er + 2.0:
                                risk = 3.2 + 0.35 * (ur - er)
                                score -= 6.2 if risk > 6.2 else risk
                            elif ur >= 1.5:
                                score -= 2.4 if grid[dy_pos][dx_pos] == enemy_player else 3.2
                            else:
                                score -= 0.8
                    else:
                        score -= 0.25

        if d1_enemies >= 2:
            score -= 18.0
        return score

    # Step 5 & 6: Candidate action scoring (Exact Endgame Search for turn >= 194, Target+Tactical otherwise).
    unit_candidates = {}

    if turn >= 194:
        rem_turns = max(1, 200 - turn)
        eg_val = [0.0] * (w * h)
        for y in range(h):
            g_row = grid[y]
            base = y * w
            for x in range(w):
                g = g_row[x]
                idx = base + x
                if g == enemy_player:
                    eg_val[idx] = 2.0
                elif g == -1:
                    eg_val[idx] = 1.0
                elif g == -2:
                    eg_val[idx] = fog_eg_val[idx]

        # Precompute flat neighbor indices for fast endgame DFS.
        nbrs_1d = [None] * (w * h)
        for y in range(h):
            base = y * w
            for x in range(w):
                ns = []
                if x + 1 < w:
                    ns.append(base + x + 1)
                if x > 0:
                    ns.append(base + x - 1)
                if y + 1 < h:
                    ns.append(base + w + x)
                if y > 0:
                    ns.append(base - w + x)
                nbrs_1d[base + x] = tuple(ns)

        # Avoid stepping onto claiming enemy positions on turn + 1.
        e_stay_set = {ey * w + ex for _, ex, ey in surviving_enemies if grid[ey][ex] != enemy_player}

        # Order units: claimers on enemy cells first, then movers.
        eg_order = sorted(
            remaining_units,
            key=lambda u: (0 if grid[u[2]][u[1]] == enemy_player else (1 if grid[u[2]][u[1]] == -1 else 2), u[0]),
        )

        for uid, ux, uy in eg_order:
            u_idx = uy * w + ux
            u_bit = 1 << u_idx
            other_claim_mask = 0
            for cx_p, cy_p in claiming_positions:
                if cx_p != ux or cy_p != uy:
                    other_claim_mask |= 1 << (cy_p * w + cx_p)

            def solve_eg_from(start_idx, rem, init_mask, prev_idx):
                if rem <= 0:
                    return 0.0, init_mask
                best_v = -1.0
                best_m = init_mask
                eg_nodes = 0

                def rec(pos_idx, r, mask, acc, p_idx, depth):
                    nonlocal best_v, best_m, eg_nodes
                    bit = 1 << pos_idx
                    cur_v = 0.0 if (mask & bit) else eg_val[pos_idx]
                    if r == 1:
                        tot = acc + cur_v
                        if tot > best_v:
                            best_v = tot
                            best_m = (mask | bit) if cur_v > 0.0 else mask
                        return
                    ub_rem = ((r + 1) // 2) * 2.0 if cur_v > 0.0 else (r // 2) * 2.0
                    if acc + ub_rem <= best_v + 1e-9:
                        return
                    if eg_nodes >= 360:
                        return
                    eg_nodes += 1

                    # Branch 1: Claim current cell if valuable.
                    if cur_v > 0.0:
                        rec(pos_idx, r - 1, mask | bit, acc + cur_v, -1, depth + 1)

                    # Branch 2: Move to orthogonal neighbor (skip pointless backtrack if we didn't claim).
                    if r == 2:
                        # On turn 198, only move to cells that have claim value on turn 199.
                        for n_idx in nbrs_1d[pos_idx]:
                            if depth == 0 and n_idx in e_stay_set:
                                continue
                            n_bit = 1 << n_idx
                            nv = 0.0 if (mask & n_bit) else eg_val[n_idx]
                            if nv > 0.0:
                                tot = acc + nv
                                if tot > best_v:
                                    best_v = tot
                                    best_m = mask | n_bit
                    else:
                        for n_idx in nbrs_1d[pos_idx]:
                            if n_idx == p_idx:
                                continue
                            if depth == 0 and n_idx in e_stay_set:
                                continue
                            rec(n_idx, r - 1, mask, acc, pos_idx, depth + 1)

                rec(start_idx, rem, init_mask, 0.0, prev_idx, 0)
                if best_v < 0.0:
                    return 0.0, init_mask
                return best_v, best_m

            cands = []
            best_action_mask = other_claim_mask
            best_action_sc = -1e18

            # Candidate: CLAIM
            cur_v0 = 0.0 if (other_claim_mask & u_bit) else eg_val[u_idx]
            if rem_turns == 1:
                fut_v = cur_v0
                fut_m = (other_claim_mask | u_bit) if cur_v0 > 0.0 else other_claim_mask
            else:
                tail_v, fut_m = solve_eg_from(
                    u_idx,
                    rem_turns - 1,
                    (other_claim_mask | u_bit) if cur_v0 > 0.0 else other_claim_mask,
                    -1,
                )
                fut_v = cur_v0 + tail_v
            c_sc = fut_v * 8.0 + (0.4 if cur_v0 > 0.0 else -0.5) + tactical_enemy_score(uid, ux, uy, ux, uy, True)
            cands.append((c_sc, "claim", (ux, uy)))
            best_action_sc = c_sc
            best_action_mask = fut_m

            # Candidates: MOVE (only when rem_turns > 1, i.e., turn < 199)
            if rem_turns > 1:
                for _, nx, ny in unblocked[uid]:
                    n_idx = ny * w + nx
                    fut_v, fut_m = solve_eg_from(n_idx, rem_turns - 1, other_claim_mask, u_idx)
                    m_sc = (
                        fut_v * 8.0
                        + 0.12 * cluster_val[ny][nx]
                        + tactical_enemy_score(uid, ux, uy, nx, ny, False)
                    )
                    cands.append((m_sc, "move", (nx, ny)))
                    if m_sc > best_action_sc:
                        best_action_sc = m_sc
                        best_action_mask = fut_m

            cands.sort(key=lambda item: (item[0], item[1] == "claim", progress(item[2][0], item[2][1])), reverse=True)
            unit_candidates[uid] = cands

            # Discount cells claimed along this unit's chosen endgame path so teammates pick distinct patches.
            newly_claimed = best_action_mask & (~other_claim_mask)
            while newly_claimed:
                lowbit = newly_claimed & -newly_claimed
                b_idx = lowbit.bit_length() - 1
                eg_val[b_idx] *= 0.20
                newly_claimed ^= lowbit
    else:
        lanes = assign_lanes(my_units)
        n_val = len(valuable_cells)
        u_val_d = {}
        best1_d = [999] * n_val
        best1_u = [-1] * n_val
        best2_d = [999] * n_val

        for uid, ux, uy in remaining_units:
            ub = unblocked[uid]
            if not ub:
                u_val_d[uid] = None
                continue
            darr = [999] * n_val
            if len(ub) == 4:
                for vi in range(n_val):
                    vx, vy, _, _, _ = valuable_cells[vi]
                    d = abs(vx - ux) + abs(vy - uy)
                    darr[vi] = d
                    if d < best1_d[vi]:
                        best2_d[vi] = best1_d[vi]
                        best1_d[vi] = d
                        best1_u[vi] = uid
                    elif d < best2_d[vi]:
                        best2_d[vi] = d
            else:
                for vi in range(n_val):
                    vx, vy, _, _, _ = valuable_cells[vi]
                    if vx == ux and vy == uy:
                        d = 0
                    else:
                        d = 999
                        for _, nx, ny in ub:
                            cand = 1 + abs(vx - nx) + abs(vy - ny)
                            if cand < d:
                                d = cand
                    darr[vi] = d
                    if d < best1_d[vi]:
                        best2_d[vi] = best1_d[vi]
                        best1_d[vi] = d
                        best1_u[vi] = uid
                    elif d < best2_d[vi]:
                        best2_d[vi] = d
            u_val_d[uid] = darr

        movers = []
        claimers = []
        for u in remaining_units:
            if grid[u[2]][u[1]] == player:
                movers.append(u)
            else:
                claimers.append(u)

        vis_val_vis = [vi for vi in range(n_val) if valuable_cells[vi][4] != -2]

        def mover_sort_key(u):
            darr = u_val_d[u[0]]
            if darr is None or not vis_val_vis:
                return (99, u[0])
            best_d = 99
            for vi in vis_val_vis:
                d = darr[vi]
                if d < best_d:
                    best_d = d
            return (best_d, u[0])

        ordered_remaining = sorted(movers, key=mover_sort_key) + claimers
        res_mult = [[1.0] * w for _ in range(h)]
        chosen_target = {}
        rem_turns = max(1, 200 - turn)
        lat_w = 0.35 if turn < 25 else 0.12

        for u in ordered_remaining:
            uid, ux, uy = u
            darr = u_val_d[uid]
            is_mover = grid[uy][ux] == player
            if darr is None:
                chosen_target[uid] = None
                continue

            lane_lat = lanes.get(uid, 0.0)
            best_t_score = -1.0
            best_t = None

            for vi in range(n_val):
                d = darr[vi]
                if d == 0 or d >= 999:
                    continue
                x, y, cv, _, _ = valuable_cells[vi]
                v = cv * res_mult[y][x]
                if v <= 0.05:
                    continue
                if turn >= 190 and d > rem_turns:
                    v *= 0.02

                min_other = best2_d[vi] if best1_u[vi] == uid else best1_d[vi]
                if min_other < d:
                    v *= 0.38

                if surviving_enemies:
                    for eid, ex, ey in surviving_enemies:
                        if abs(x - ex) + abs(y - ey) == 1 and trade_pref[(uid, eid)] < 3.0:
                            v *= 0.15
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
                if abs(ux - ex) + abs(uy - ey) <= 6:
                    best_adj_d = 999
                    best_adj_cell = None
                    for dx, dy in DIRS:
                        nx, ny = ex + dx, ey + dy
                        if 0 <= nx < w and 0 <= ny < h:
                            d_adj = unit_dist_to(uid, ux, uy, nx, ny)
                            if d_adj < best_adj_d:
                                best_adj_d = d_adj
                                best_adj_cell = (nx, ny)
                    if best_adj_cell is not None and best_adj_d < 999:
                        intercept_score = (2.4 + 0.55 * tp) / (best_adj_d + 0.5)
                        if intercept_score > best_t_score:
                            best_t_score = intercept_score
                            best_t = best_adj_cell

            chosen_target[uid] = best_t
            if best_t is not None and is_mover:
                tx, ty = best_t
                is_fog_t = grid[ty][tx] == -2
                rad = 5 if is_fog_t else 3
                y0 = 0 if ty < rad else ty - rad
                y1 = h if ty + rad + 1 > h else ty + rad + 1
                for ny in range(y0, y1):
                    rem_d = rad - abs(ny - ty)
                    x0 = 0 if tx < rem_d else tx - rem_d
                    x1 = w if tx + rem_d + 1 > w else tx + rem_d + 1
                    rm_row = res_mult[ny]
                    for nx in range(x0, x1):
                        md = abs(nx - tx) + abs(ny - ty)
                        if md == 0:
                            rm_row[nx] = 0.0
                        elif is_fog_t:
                            if md <= 2:
                                rm_row[nx] *= 0.25
                            elif md == 3:
                                rm_row[nx] *= 0.45
                            elif md == 4:
                                rm_row[nx] *= 0.65
                            else:
                                rm_row[nx] *= 0.80
                        else:
                            if md == 1:
                                rm_row[nx] *= 0.35
                            elif md == 2:
                                rm_row[nx] *= 0.62
                            else:
                                rm_row[nx] *= 0.82

        for u in remaining_units:
            uid, ux, uy = u
            upos = (ux, uy)
            cur_g = grid[uy][ux]
            target = chosen_target[uid]
            cands = []

            claim_base = 20.0 if cur_g == enemy_player else (14.5 if cur_g == -1 else -5.0)
            claim_score = claim_base + tactical_enemy_score(uid, ux, uy, ux, uy, True)
            cands.append((claim_score, "claim", upos))

            t_mask = calc_first_mask(uid, ux, uy, target[0], target[1]) if target is not None else 0
            if target is not None:
                tg = grid[target[1]][target[0]]
                if tg == enemy_player:
                    t_bonus = 4.6
                elif tg == -2:
                    t_bonus = 3.8 if hidden_enemy >= 15 else 2.6
                else:
                    t_bonus = 2.5
                prev_t_dist = abs(ux - target[0]) + abs(uy - target[1])
            else:
                t_bonus = 0.0
                prev_t_dist = 0

            for bit, nx, ny in unblocked[uid]:
                npos = (nx, ny)
                no = grid[ny][nx]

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
                    m_score = 6.6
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
                elif no == -1:
                    if early_game:
                        m_score = 3.5
                        if e_nbrs >= 1:
                            m_score += 1.6
                        elif n_nbrs >= 1:
                            m_score += 0.6
                        elif fog_nbrs >= 1:
                            m_score += 0.3
                        u_nbrs = e_nbrs + n_nbrs
                        if u_nbrs == 1:
                            m_score += 0.25
                        elif u_nbrs == 2:
                            m_score += 0.15
                    elif mid_late:
                        if e_nbrs >= 1:
                            m_score = 4.6
                        else:
                            is_edge = nx == 0 or nx == w - 1 or ny == 0 or ny == h - 1
                            m_score = 0.95 if is_edge else 1.35
                            if fog_nbrs >= 1 and hidden_enemy >= 15:
                                m_score += 0.40
                            elif n_nbrs >= 1:
                                m_score += 0.25
                    else:
                        m_score = 2.6
                        if e_nbrs >= 1:
                            m_score += 1.6
                        elif n_nbrs >= 1:
                            m_score += 0.6
                        elif fog_nbrs >= 1:
                            m_score += 0.3
                else:
                    m_score = 0.9 if (not early_game and e_nbrs >= 1) else 0.0

                if target is not None:
                    if t_mask & bit:
                        m_score += t_bonus
                    else:
                        new_t_dist = abs(nx - target[0]) + abs(ny - target[1])
                        if new_t_dist < prev_t_dist:
                            m_score += 0.5 * t_bonus
                        elif new_t_dist > prev_t_dist:
                            m_score -= 0.9

                m_score += 0.18 * cluster_val[ny][nx]

                if turn < 25:
                    m_score += 0.45 * center_bonus(nx, ny) + 0.22 * (progress(nx, ny) / max_prog)

                for ax, ay in fixed_attacker_positions:
                    if abs(nx - ax) + abs(ny - ay) == 1:
                        m_score -= 0.35

                m_score += tactical_enemy_score(uid, ux, uy, nx, ny, False)
                cands.append((m_score, "move", npos))

            cands.sort(key=lambda item: (item[0], item[1] == "claim", progress(item[2][0], item[2][1])), reverse=True)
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
    clump_d1 = 0.85 if turn >= 12 else 0.55
    clump_d2 = 0.22 if turn >= 12 else 0.0

    def joint_dfs(idx, acc_score):
        nonlocal best_joint_score, best_joint_plan, nodes
        if nodes >= 350:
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
                md = abs(dx_p - px) + abs(dy_p - py)
                if md == 1:
                    clump_pen += clump_d1
                elif md == 2 and clump_d2 > 0.0:
                    clump_pen += clump_d2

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

    # Step 8: Spawn selection — fast precomputed radius-4 density, anti-crowding, endgame profitability.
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
                        ed2_pen += 13.0 if grid[ey][ex] == enemy_player else 4.0
                if adj_enemy:
                    continue

                if turn == 196:
                    if g != enemy_player or (e_nbr + n_nbr) == 0 or ed2_pen > 0.0:
                        continue
                    s_score = 32.0
                elif turn == 195:
                    if g == enemy_player and (e_nbr + n_nbr) > 0:
                        s_score = 30.0
                    elif g == -1 and e_nbr > 0:
                        s_score = 12.0
                    else:
                        continue
                else:
                    if g == enemy_player:
                        s_score = 32.0
                    elif g == -1:
                        s_score = 10.5 if mid_late else 12.0
                    else:
                        if turn > 191:
                            continue
                        s_score = 0.0

                s_score -= ed2_pen
                if has_blind_nbr and turn >= 10:
                    s_score -= 4.0 if (fragile_army or turn >= 194) else 1.0

                for dx, dy, wt in SPAWN_OFFSETS:
                    nx = x + dx
                    ny = y + dy
                    if 0 <= nx < w and 0 <= ny < h:
                        s_score += wt * spawn_val[ny][nx]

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
                        s_score += (min_d if min_d < 6 else 6) * 2.0 - near2 * 3.2 - near4 * 0.8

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
