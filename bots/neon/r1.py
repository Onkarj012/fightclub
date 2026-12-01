#!/usr/bin/env python3
"""Fightclub Round 1 bot — T7 6-unit ramp, oscillation-free raiding, disciplined combat, endgame parity."""

import json
import sys

DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))
LANE_SLOTS = (-10.0, -6.0, -2.0, 2.0, 6.0, 10.0)


def parse_pos(unit):
    pos = unit.get("position")
    if isinstance(pos, (list, tuple)) and len(pos) >= 2:
        return int(pos[0]), int(pos[1])
    if isinstance(pos, dict):
        return int(pos["x"]), int(pos["y"])
    return int(unit["x"]), int(unit["y"])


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
        if g == enemy_player:
            unit_cost[uid] = 4.0
        elif g == -1:
            unit_cost[uid] = 2.0
        else:
            unit_cost[uid] = 0.0

    best_score = (-1, -1e9, -100, -1e9)
    best_assign = {}
    cur_assign = {}
    covered = set()
    n_adj = len(adj_units)

    def dfs(idx, prio_sum, attackers, cost_sum):
        nonlocal best_score, best_assign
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

    # Parse own units and visible enemies as compact tuples (id, x, y).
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

    # Single compact board grid: -2 = unseen, -1 = visible neutral, 0/1 = visible player.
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

    hidden_my = my_score - vis_my
    if hidden_my < 0:
        hidden_my = 0
    hidden_enemy = enemy_score - vis_enemy
    if hidden_enemy < 0:
        hidden_enemy = 0
    hidden_neutral = unseen_count - hidden_my - hidden_enemy
    if hidden_neutral < 0:
        hidden_neutral = 0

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

    # Step 2: Calibrated cell value map (visible cells strictly dominate fog mirages).
    base_val = [[0.0] * w for _ in range(h)]
    early_game = turn < 26
    enemy_cell_val = 2.8 if early_game else 3.6
    has_hidden_value = unseen_count > 0 and (hidden_enemy > 0 or hidden_neutral > 0)

    for y in range(h):
        g_row = grid[y]
        bv_row = base_val[y]
        for x in range(w):
            g = g_row[x]
            if g == enemy_player:
                bv_row[x] = enemy_cell_val
            elif g == -1:
                if early_game:
                    bv_row[x] = 1.0 + 0.25 * center_bonus(x, y) + 0.18 * (progress(x, y) / max_prog)
                else:
                    bv_row[x] = 1.0
            elif g == -2 and has_hidden_value:
                p = progress(x, y) / max_prog
                q = 1.0 - p
                w_e = 0.10 + 2.4 * (p * p)
                w_n = 0.28 + 0.9 * (1.0 - abs(p - 0.55))
                w_m = 0.10 + 2.4 * (q * q)

                vis_e_nbr = 0
                vis_m_nbr = 0
                if x + 1 < w:
                    ng = g_row[x + 1]
                    if ng == enemy_player:
                        w_e += 3.5
                        vis_e_nbr += 1
                    elif ng == -1:
                        w_n += 1.4
                    elif ng == player:
                        w_m += 4.5
                        vis_m_nbr += 1
                if x > 0:
                    ng = g_row[x - 1]
                    if ng == enemy_player:
                        w_e += 3.5
                        vis_e_nbr += 1
                    elif ng == -1:
                        w_n += 1.4
                    elif ng == player:
                        w_m += 4.5
                        vis_m_nbr += 1
                if y + 1 < h:
                    ng = grid[y + 1][x]
                    if ng == enemy_player:
                        w_e += 3.5
                        vis_e_nbr += 1
                    elif ng == -1:
                        w_n += 1.4
                    elif ng == player:
                        w_m += 4.5
                        vis_m_nbr += 1
                if y > 0:
                    ng = grid[y - 1][x]
                    if ng == enemy_player:
                        w_e += 3.5
                        vis_e_nbr += 1
                    elif ng == -1:
                        w_n += 1.4
                    elif ng == player:
                        w_m += 4.5
                        vis_m_nbr += 1

                r_e = hidden_enemy * w_e
                r_n = hidden_neutral * w_n
                r_m = hidden_my * w_m
                tot = r_e + r_n + r_m + 1e-9
                fv = (enemy_cell_val * 0.50) * (r_e / tot) + 0.45 * (r_n / tot)
                if vis_m_nbr > 0 and vis_e_nbr == 0:
                    fv *= 0.50
                bv_row[x] = fv

    # Cluster value: rewards contiguous unowned patches and verified visibility.
    cluster_val = [[0.0] * w for _ in range(h)]
    valuable_cells = []
    for y in range(h):
        bv_row = base_val[y]
        cv_row = cluster_val[y]
        g_row = grid[y]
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
                cv = bv + 0.24 * nbr_sum
                if g_row[x] != -2:
                    cv += 0.30
                cv_row[x] = cv
                valuable_cells.append((x, y, cv))

    # Step 3: Disciplined trade-willingness model.
    # Avoid stepping into d=1 of claiming enemies (which gifts them a free +2 claim on even trades).
    # Only initiate trades when enemy cannot respawn or a stranded unit intercepts a rich raid.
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
                elif not fragile_army and turn < 185 and ur < 0.5 and enemy_raid[eid] >= 13.0:
                    tp = 4.0
                if fragile_army:
                    tp -= 8.0
                trade_pref[(uid, eid)] = tp

    # Step 4: Fast exact O(1) unblocked first-step distances (equivalent to open-grid BFS).
    lanes = assign_lanes(my_units)
    unblocked = {}
    for uid, ux, uy in remaining_units:
        ub = []
        for d_idx, (dx, dy) in enumerate(DIRS):
            nx, ny = ux + dx, uy + dy
            if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in all_occupied:
                ub.append((1 << d_idx, nx, ny))
        unblocked[uid] = ub

    def unit_dist_grid(u):
        uid, ux, uy = u
        ub = unblocked[uid]
        if not ub:
            return None
        full_open = (len(ub) == 4)
        return (ux, uy, ub, full_open)

    u_dist_info = {u[0]: unit_dist_grid(u) for u in remaining_units}

    def calc_dist(info, x, y):
        if info is None:
            return 999
        ux, uy, ub, full_open = info
        if x == ux and y == uy:
            return 0
        if full_open:
            return abs(x - ux) + abs(y - uy)
        best = 999
        for _, nx, ny in ub:
            d = 1 + abs(x - nx) + abs(y - ny)
            if d < best:
                best = d
        return best

    def calc_first_mask(info, tx, ty):
        if info is None:
            return 0
        ux, uy, ub, _ = info
        if tx == ux and ty == uy:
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

    # Step 5: Target assignment — units that MUST move this turn reserve targets first.
    movers = []
    claimers = []
    for u in remaining_units:
        if grid[u[2]][u[1]] == player:
            movers.append(u)
        else:
            claimers.append(u)

    def mover_sort_key(u):
        info = u_dist_info[u[0]]
        best_d = 99
        for x, y, _ in valuable_cells:
            if grid[y][x] != -2:
                d = calc_dist(info, x, y)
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
        info = u_dist_info[uid]
        is_mover = (grid[uy][ux] == player)
        if info is None:
            chosen_target[uid] = None
            continue

        lane_lat = lanes.get(uid, 0.0)
        other_infos = [u_dist_info[o[0]] for o in remaining_units if o[0] != uid and u_dist_info[o[0]] is not None]
        best_t_score = -1.0
        best_t = None

        for x, y, cv in valuable_cells:
            d = calc_dist(info, x, y)
            if d == 0 or d >= 999:
                continue
            v = cv * res_mult[y][x]
            if v <= 0.05:
                continue
            if turn >= 191 and d > rem_turns:
                v *= 0.02

            # Voronoi discount if another remaining unit is strictly closer.
            for oinfo in other_infos:
                if calc_dist(oinfo, x, y) < d:
                    v *= 0.40
                    break

            # Discount cells directly guarded by a non-tradeable enemy so units flank around instead of stalling.
            if surviving_enemies:
                for eid, ex, ey in surviving_enemies:
                    if abs(x - ex) + abs(y - ey) == 1 and trade_pref[(uid, eid)] < 3.0:
                        if grid[ey][ex] != enemy_player:
                            v *= 0.20
                        else:
                            v *= 0.55
                        break

            lat_align = 1.0 - abs((x - y) - lane_lat) / 14.0
            if lat_align < 0.0:
                lat_align = 0.0
            t_score = (v + lat_w * lat_align) / (d + 0.65)
            if t_score > best_t_score:
                best_t_score = t_score
                best_t = (x, y)

        # High-priority enemy intercept (e.g., permanent kill when enemy_score < 2).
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
                        d_adj = calc_dist(info, nx, ny)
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
                    and grid[dy_pos][dx_pos] != player
                ):
                    # Enemy is moving (no free claim gifted); stepping onto an unowned frontier cell beats retreating.
                    # Vary preference by turn parity so head-on move collisions break on the next turn.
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
                            if fragile_army:
                                score -= 4.0
                            else:
                                score -= 0.5
                        else:
                            # Moving to d=2 of a moving enemy risks a mutual step-in trade.
                            if grid[dy_pos][dx_pos] == enemy_player and not fragile_army:
                                score -= 1.0
                            elif fragile_army:
                                score -= 6.5
                            else:
                                score -= 2.2
                    else:
                        # Claiming enemy stays put -> d=2 is safe.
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

        # Option A: CLAIM current cell.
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

        # Option B: MOVE to each unoccupied orthogonal neighbor.
        if turn < 199:
            t_mask = calc_first_mask(u_dist_info[uid], target[0], target[1]) if target is not None else 0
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

                # Count continuation neighbors around destination (excluding current cell).
                e_nbrs = 0
                n_nbrs = 0
                fog_nbrs = 0
                for ddx, ddy in DIRS:
                    nnx, nny = nx + ddx, ny + ddy
                    if (nnx != ux or nny != uy) and 0 <= nnx < w and 0 <= nny < h:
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
                elif no == -1:
                    m_score = 3.5 if early_game else 2.8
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
    # Sort most constrained units (largest gap between #1 and #2 action) first for fast pruning.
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
        if nodes >= 2000:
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

    # Step 8: Spawn selection — supports same-turn claim+spawn for Turn 7 6-unit ramp.
    guaranteed_claims = len(guaranteed_claim_cells)
    post_claims_score = my_score - enemies_on_my_cells + guaranteed_claims
    spawn_pos = None

    if len(my_units) < 6 and turn <= 196 and post_claims_score >= 2:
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

                # Must be orthogonally adjacent to a safe owned cell or a cell being claimed this turn.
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
                            if ng == enemy_player:
                                e_nbr += 1
                            elif ng == -1:
                                n_nbr += 1
                if not adj_safe_owned:
                    continue

                # Enemy proximity safety check.
                adj_enemy = False
                ed2_pen = 0.0
                for _, ex, ey in surviving_enemies:
                    ed = abs(x - ex) + abs(y - ey)
                    if ed == 1:
                        adj_enemy = True
                        break
                    if ed == 2:
                        if grid[ey][ex] == enemy_player:
                            ed2_pen += 12.0
                        else:
                            ed2_pen += 3.5
                if adj_enemy:
                    continue

                # Endgame profitability filter.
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
                    s_score -= 5.5

                # Local richness around spawn cell.
                for dx, dy in DIRS:
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < w and 0 <= ny < h:
                        s_score += 2.6 * base_val[ny][nx]
                y0 = 0 if y < 2 else y - 2
                y1 = h if y + 3 > h else y + 3
                for ny in range(y0, y1):
                    ad = abs(ny - y)
                    rem_dx = 2 - ad
                    if rem_dx == 0:
                        s_score += 0.80 * base_val[ny][x]
                    else:
                        if x - rem_dx >= 0:
                            s_score += 0.80 * base_val[ny][x - rem_dx]
                        if x + rem_dx < w:
                            s_score += 0.80 * base_val[ny][x + rem_dx]

                # Spacing from our post-action unit positions.
                if post_friendly_positions:
                    min_d = min(abs(x - px) + abs(y - py) for px, py in post_friendly_positions)
                    s_score += (min_d if min_d < 6 else 6) * 2.2
                    if min_d == 1:
                        s_score -= 3.0

                # Forward progress & opening center push.
                if turn < 10:
                    s_score += 1.2 * progress(x, y) + 4.0 * center_bonus(x, y)
                else:
                    s_score += 0.35 * progress(x, y)
                    if turn < 30:
                        s_score += 2.0 * center_bonus(x, y)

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
