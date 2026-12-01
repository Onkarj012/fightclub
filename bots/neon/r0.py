#!/usr/bin/env python3
"""Fightclub Round 0 bot — fast 6-unit ramp, fog-inferred raiding, and exact combat."""

from __future__ import annotations

import json
import sys
from collections import deque
from typing import Any

DIRS: tuple[tuple[int, int], ...] = ((1, 0), (-1, 0), (0, 1), (0, -1))
LANE_SLOTS: tuple[float, ...] = (-10.0, -6.0, -2.0, 2.0, 6.0, 10.0)


def parse_pos(unit: dict[str, Any]) -> tuple[int, int]:
    pos = unit.get("position")
    if isinstance(pos, (list, tuple)) and len(pos) >= 2:
        return int(pos[0]), int(pos[1])
    if isinstance(pos, dict):
        return int(pos["x"]), int(pos["y"])
    return int(unit["x"]), int(unit["y"])


def manhattan(a: tuple[int, int], b: tuple[int, int]) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def solve_d1_attacks(
    my_units: list[dict[str, Any]],
    enemies: list[dict[str, Any]],
    owner_grid: list[list[int | None]],
    player: int,
    enemy_id_player: int,
    enemy_score: int,
    w: int,
    h: int,
) -> tuple[dict[int, dict[str, Any]], set[int]]:
    """Exact max-kills, min-opportunity-cost assignment for adjacent (dist 1) attacks."""
    enemy_by_id = {e["id"]: e for e in enemies}
    adj_units: list[dict[str, Any]] = []
    adj_map: dict[int, list[int]] = {}

    for u in my_units:
        upos = u["pos"]
        targets = [e["id"] for e in enemies if manhattan(upos, e["pos"]) == 1]
        if targets:
            adj_units.append(u)
            adj_map[u["id"]] = targets

    if not adj_units:
        return {}, set()

    # Enemy kill priority: higher = more urgent to kill.
    enemy_prio: dict[int, float] = {}
    for e in enemies:
        ex, ey = e["pos"]
        prio = 10.0
        cell_owner = owner_grid[ey][ex]
        if cell_owner == player:
            prio += 8.0
        elif cell_owner is None:
            prio += 4.0
        if enemy_score < 2:
            prio += 3.0
        for dx, dy in DIRS:
            nx, ny = ex + dx, ey + dy
            if 0 <= nx < w and 0 <= ny < h and owner_grid[ny][nx] == player:
                prio += 1.2
        enemy_prio[e["id"]] = prio

    # Friendly opportunity cost of attacking instead of claiming/moving.
    unit_cost: dict[int, float] = {}
    for u in adj_units:
        ux, uy = u["pos"]
        cell_owner = owner_grid[uy][ux]
        if cell_owner == enemy_id_player:
            unit_cost[u["id"]] = 4.0
        elif cell_owner is None:
            unit_cost[u["id"]] = 2.0
        else:
            unit_cost[u["id"]] = 0.0

    best_score: tuple[int, float, int, float] = (-1, -1e9, -100, -1e9)
    best_assign: dict[int, int] = {}
    cur_assign: dict[int, int] = {}
    covered: set[int] = set()
    n_adj = len(adj_units)

    def dfs(idx: int, prio_sum: float, attackers: int, cost_sum: float) -> None:
        nonlocal best_score, best_assign
        if idx == n_adj:
            score = (len(covered), prio_sum, -attackers, -cost_sum)
            if score > best_score:
                best_score = score
                best_assign = dict(cur_assign)
            return

        u = adj_units[idx]
        uid = u["id"]
        u_cost = unit_cost[uid]

        # Try attacking each currently-uncovered adjacent enemy.
        tried_uncovered = False
        for eid in adj_map[uid]:
            if eid not in covered:
                tried_uncovered = True
                covered.add(eid)
                cur_assign[uid] = eid
                dfs(idx + 1, prio_sum + enemy_prio[eid], attackers + 1, cost_sum + u_cost)
                del cur_assign[uid]
                covered.remove(eid)

        # Also allow leaving this unit free (so another unit can cover its targets, or if already covered).
        dfs(idx + 1, prio_sum, attackers, cost_sum)

        # Avoid unused variable lint; kept clear for readability.
        _ = tried_uncovered

    dfs(0, 0.0, 0, 0.0)

    actions: dict[int, dict[str, Any]] = {}
    killed: set[int] = set()
    for uid, eid in best_assign.items():
        if eid in enemy_by_id:
            actions[uid] = {"unit": uid, "type": "attack", "target": eid}
            killed.add(eid)
    return actions, killed


def assign_lanes(my_units: list[dict[str, Any]]) -> dict[int, float]:
    """Assign each living unit a distinct lateral lane slot with minimal total displacement."""
    k = len(my_units)
    if k == 0:
        return {}
    # Pick k evenly spaced slots from LANE_SLOTS.
    if k >= len(LANE_SLOTS):
        slots = list(LANE_SLOTS[:k])
    else:
        step = (len(LANE_SLOTS) - 1) / max(1, k - 1) if k > 1 else 0.0
        slots = [LANE_SLOTS[int(round(i * step))] for i in range(k)] if k > 1 else [0.0]

    # Sort units by current lateral coordinate (x - y, then id) and match in order.
    # For 1D points, sorted-to-sorted matching is provably minimum total |lat - slot|.
    ordered = sorted(my_units, key=lambda u: (u["pos"][0] - u["pos"][1], u["id"]))
    return {u["id"]: slots[i] for i, u in enumerate(ordered)}


def bfs_from_unit(
    start: tuple[int, int],
    blocked_first_step: set[tuple[int, int]],
    w: int,
    h: int,
) -> tuple[list[list[int]], list[list[int]]]:
    """Return (dist[y][x], first_dir_mask[y][x]) where step 1 avoids blocked_first_step."""
    inf = 999
    dist = [[inf] * w for _ in range(h)]
    mask = [[0] * w for _ in range(h)]
    sx, sy = start
    dist[sy][sx] = 0
    q: deque[tuple[int, int]] = deque()

    for d_idx, (dx, dy) in enumerate(DIRS):
        nx, ny = sx + dx, sy + dy
        if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in blocked_first_step:
            dist[ny][nx] = 1
            mask[ny][nx] = 1 << d_idx
            q.append((nx, ny))

    while q:
        x, y = q.popleft()
        nd = dist[y][x] + 1
        cur_m = mask[y][x]
        for dx, dy in DIRS:
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h:
                if dist[ny][nx] > nd:
                    dist[ny][nx] = nd
                    mask[ny][nx] = cur_m
                    q.append((nx, ny))
                elif dist[ny][nx] == nd:
                    mask[ny][nx] |= cur_m

    return dist, mask


def decide(state: dict[str, Any]) -> dict[str, Any]:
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

    # Parse own units and visible enemies.
    my_units_map: dict[int, dict[str, Any]] = {}
    for raw in state.get("units", []):
        uid = int(raw["id"])
        pos = parse_pos(raw)
        if 0 <= pos[0] < w and 0 <= pos[1] < h:
            my_units_map[uid] = {"id": uid, "pos": pos, "owner": player}

    if not my_units_map:
        return {"actions": []}

    my_units = [my_units_map[uid] for uid in sorted(my_units_map)]

    enemy_map: dict[int, dict[str, Any]] = {}
    for raw in state.get("visible_units", []):
        if raw.get("owner") != player:
            eid = int(raw["id"])
            pos = parse_pos(raw)
            if 0 <= pos[0] < w and 0 <= pos[1] < h:
                enemy_map[eid] = {"id": eid, "pos": pos, "owner": raw.get("owner")}
    enemies = [enemy_map[eid] for eid in sorted(enemy_map)]

    all_occupied: set[tuple[int, int]] = {u["pos"] for u in my_units} | {e["pos"] for e in enemies}
    enemy_positions: set[tuple[int, int]] = {e["pos"] for e in enemies}

    # Unpack board grids.
    owner_grid: list[list[int | None]] = [[None] * w for _ in range(h)]
    vis_grid: list[list[bool]] = [[False] * w for _ in range(h)]
    vis_my = 0
    vis_enemy = 0
    unseen_count = 0

    for y in range(h):
        row = cells[y]
        og_row = owner_grid[y]
        vg_row = vis_grid[y]
        for x in range(w):
            c = row[x]
            v = bool(c.get("visible", False))
            vg_row[x] = v
            if v:
                o = c.get("owner")
                og_row[x] = o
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

    def progress(x: int, y: int) -> float:
        return float(x + y) if player == 0 else float((w - 1 - x) + (h - 1 - y))

    def center_bonus(x: int, y: int) -> float:
        return max(0.0, 1.0 - (abs(x - cx) + abs(y - cy)) / (cx + cy))

    # Step 1: Exact distance-1 combat attacks.
    actions_by_uid, killed_enemies = solve_d1_attacks(
        my_units, enemies, owner_grid, player, enemy_player, enemy_score, w, h
    )
    surviving_enemies = [e for e in enemies if e["id"] not in killed_enemies]
    remaining_units = [u for u in my_units if u["id"] not in actions_by_uid]
    fixed_attacker_positions = {u["pos"] for u in my_units if u["id"] in actions_by_uid}

    # Step 2: Build base cell value map (visible + fog Bayesian prior).
    base_val: list[list[float]] = [[0.0] * w for _ in range(h)]
    early_game = turn < 28
    enemy_cell_val = 2.6 if early_game else 3.4

    for y in range(h):
        for x in range(w):
            if vis_grid[y][x]:
                o = owner_grid[y][x]
                if o == enemy_player:
                    base_val[y][x] = enemy_cell_val
                elif o is None:
                    val = 1.0
                    if early_game:
                        val += 0.25 * center_bonus(x, y) + 0.16 * (progress(x, y) / max_prog)
                    base_val[y][x] = val
                else:
                    base_val[y][x] = 0.0
            elif unseen_count > 0 and (hidden_enemy > 0 or hidden_neutral > 0):
                p = progress(x, y) / max_prog
                w_e = 0.12 + 2.6 * (p * p)
                w_n = 0.30 + 1.0 * (1.0 - abs(p - 0.55))
                w_m = 0.12 + 2.6 * ((1.0 - p) * (1.0 - p))

                # Incorporate local visible neighbor cues into fog priors.
                for dx, dy in DIRS:
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < w and 0 <= ny < h and vis_grid[ny][nx]:
                        no = owner_grid[ny][nx]
                        if no == enemy_player:
                            w_e += 2.0
                        elif no is None:
                            w_n += 0.45
                        elif no == player:
                            w_m += 1.2

                r_e = hidden_enemy * w_e
                r_n = hidden_neutral * w_n
                r_m = hidden_my * w_m
                tot = r_e + r_n + r_m + 1e-9
                base_val[y][x] = (enemy_cell_val * 0.88) * (r_e / tot) + 0.82 * (r_n / tot)

    # Cluster value: rewards cells embedded in rich enemy/unowned patches.
    cluster_val: list[list[float]] = [[0.0] * w for _ in range(h)]
    for y in range(h):
        for x in range(w):
            bv = base_val[y][x]
            if bv > 0.05:
                nbr_sum = 0.0
                for dx, dy in DIRS:
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < w and 0 <= ny < h:
                        nbr_sum += base_val[ny][nx]
                cluster_val[y][x] = bv + 0.26 * nbr_sum

    # Step 3: Tactical trade-willingness model.
    # Default to avoiding 1-for-1 trades (preserve raiding tempo and save 2-cell respawn cost);
    # only intercept when enemy cannot respawn, is raiding our rich territory, or in a 2v1 pinch.
    enemies_on_my_cells = sum(
        1 for e in surviving_enemies if owner_grid[e["pos"][1]][e["pos"][0]] == player
    )
    fragile_army = (len(my_units) < 6 and my_score < 2 + enemies_on_my_cells)

    def local_richness(pos: tuple[int, int], target_owner: int | None) -> float:
        px, py = pos
        total = 0.0
        for dy in range(-2, 3):
            ny = py + dy
            if not (0 <= ny < h):
                continue
            rem = 2 - abs(dy)
            for dx in range(-rem, rem + 1):
                nx = px + dx
                if 0 <= nx < w and vis_grid[ny][nx]:
                    o = owner_grid[ny][nx]
                    if o == target_owner:
                        total += 2.4
                    elif o is None:
                        total += 0.6
        return total

    unit_rich: dict[int, float] = {
        u["id"]: local_richness(u["pos"], enemy_player) for u in remaining_units
    }
    enemy_raid: dict[int, float] = {}
    for e in surviving_enemies:
        ex, ey = e["pos"]
        r = local_richness(e["pos"], player)
        if owner_grid[ey][ex] == player:
            r += 4.0
        enemy_raid[e["id"]] = r

    trade_pref: dict[tuple[int, int], float] = {}
    for u in remaining_units:
        uid = u["id"]
        for e in surviving_enemies:
            eid = e["id"]
            tp = -2.0  # Default: prefer raiding over burning 2 cells + tempo on an even trade.
            if enemy_score < 2 and turn >= 5:
                tp += 12.0
            if fragile_army:
                tp -= 8.0
            tp += 0.55 * (enemy_raid[eid] - unit_rich[uid])
            # Bonus if another friendly unit is also close (2v1 pinch).
            helpers = sum(
                1
                for other in remaining_units
                if other["id"] != uid and manhattan(other["pos"], e["pos"]) <= 2
            )
            if helpers > 0:
                tp += 2.8
            if turn >= 186 and my_score > enemy_score + 8:
                tp += 2.5
            trade_pref[(uid, eid)] = tp

    # Step 4: BFS distances and lane slots for remaining units.
    lanes = assign_lanes(my_units)
    bfs_dist: dict[int, list[list[int]]] = {}
    bfs_mask: dict[int, list[list[int]]] = {}
    for u in remaining_units:
        d_grid, m_grid = bfs_from_unit(u["pos"], all_occupied, w, h)
        bfs_dist[u["id"]] = d_grid
        bfs_mask[u["id"]] = m_grid

    # Step 5: Sequential target assignment with Voronoi & anti-overlap reservation.
    # Sort units by proximity to visible unowned cells so frontline units claim first.
    def unit_sort_key(u: dict[str, Any]) -> tuple[int, int]:
        ux, uy = u["pos"]
        if vis_grid[uy][ux] and owner_grid[uy][ux] != player:
            return (0, u["id"])
        d_grid = bfs_dist[u["id"]]
        best_d = 99
        for y in range(h):
            for x in range(w):
                if vis_grid[y][x] and owner_grid[y][x] != player and d_grid[y][x] < best_d:
                    best_d = d_grid[y][x]
        return (best_d, u["id"])

    ordered_remaining = sorted(remaining_units, key=unit_sort_key)
    res_mult: list[list[float]] = [[1.0] * w for _ in range(h)]
    chosen_target: dict[int, tuple[int, int] | None] = {}
    rem_turns_est = max(1, 200 - turn)

    for u in ordered_remaining:
        uid = u["id"]
        d_grid = bfs_dist[uid]
        lane_lat = lanes.get(uid, 0.0)
        best_t_score = -1.0
        best_t: tuple[int, int] | None = None

        for y in range(h):
            d_row = d_grid[y]
            cv_row = cluster_val[y]
            rm_row = res_mult[y]
            for x in range(w):
                cv = cv_row[x]
                if cv <= 0.05:
                    continue
                d = d_row[x]
                if d == 0 or d >= 999:
                    continue

                v = cv * rm_row[x]
                if turn >= 191 and d > rem_turns_est:
                    v *= 0.05

                # Voronoi discount if another remaining unit is strictly closer.
                closer_teammate = False
                for other in remaining_units:
                    if other["id"] != uid and bfs_dist[other["id"]][y][x] < d:
                        closer_teammate = True
                        break
                if closer_teammate:
                    v *= 0.42

                lat_align = max(0.0, 1.0 - abs((x - y) - lane_lat) / 14.0)
                t_score = (v + 0.10 * lat_align) / (d + 0.65)
                if t_score > best_t_score:
                    best_t_score = t_score
                    best_t = (x, y)

        # Check high-priority enemy intercept targets (e.g. enemy raiding our territory).
        for e in surviving_enemies:
            ex, ey = e["pos"]
            tp = trade_pref[(uid, e["id"])]
            if tp < 3.5:
                continue
            d_e = manhattan(u["pos"], (ex, ey))
            if d_e <= 4:
                # Find closest reachable cell adjacent to enemy.
                best_adj_d = 999
                best_adj_cell: tuple[int, int] | None = None
                for dx, dy in DIRS:
                    nx, ny = ex + dx, ey + dy
                    if 0 <= nx < w and 0 <= ny < h and d_grid[ny][nx] < best_adj_d:
                        best_adj_d = d_grid[ny][nx]
                        best_adj_cell = (nx, ny)
                if best_adj_cell is not None and best_adj_d < 999:
                    intercept_score = (1.6 + 0.45 * tp) / (best_adj_d + 0.5)
                    if intercept_score > best_t_score:
                        best_t_score = intercept_score
                        best_t = best_adj_cell

        chosen_target[uid] = best_t
        if best_t is not None:
            tx, ty = best_t
            for dy in range(-2, 3):
                ny = ty + dy
                if not (0 <= ny < h):
                    continue
                rem_d = 2 - abs(dy)
                for dx in range(-rem_d, rem_d + 1):
                    nx = tx + dx
                    if 0 <= nx < w:
                        md = abs(dx) + abs(dy)
                        if md == 0:
                            res_mult[ny][nx] = 0.0
                        elif md == 1:
                            res_mult[ny][nx] *= 0.52
                        else:
                            res_mult[ny][nx] *= 0.80

    # Step 6: Score every candidate action (CLAIM or MOVE) for each remaining unit.
    # Candidate format: (score, action_type, dest_pos)
    unit_candidates: dict[int, list[tuple[float, str, tuple[int, int]]]] = {}

    def tactical_enemy_score(
        u: dict[str, Any], dest: tuple[int, int], is_claim: bool
    ) -> float:
        uid = u["id"]
        upos = u["pos"]
        score = 0.0
        d1_enemies = 0

        for e in surviving_enemies:
            epos = e["pos"]
            ex, ey = epos
            d = manhattan(dest, epos)
            tp = trade_pref[(uid, e["id"])]
            e_likely_claims = (owner_grid[ey][ex] != enemy_player)

            if d == 1:
                d1_enemies += 1
                if tp >= 3.0:
                    if e_likely_claims:
                        score += min(7.5, 1.8 + 0.65 * tp)
                    else:
                        score += min(4.5, 0.8 + 0.40 * tp)
                else:
                    score += max(-24.0, -11.5 + 1.8 * tp)
            elif d == 2:
                if tp >= 3.5 and d < manhattan(upos, epos):
                    score += 1.2
                elif tp < -1.0:
                    if not e_likely_claims:
                        # Banking a +2 enemy claim beats running away when we aren't fragile.
                        if is_claim and owner_grid[upos[1]][upos[0]] == enemy_player and not fragile_army:
                            score += max(-2.0, 0.20 * tp)
                        elif is_claim and not fragile_army:
                            score += max(-3.0, 0.30 * tp)
                        else:
                            score += max(-8.0, 0.85 * tp)
                    else:
                        score += max(-1.2, 0.15 * tp)
            elif d == 3 and tp < -2.0 and manhattan(upos, epos) == 2:
                score += 2.0

        # Never walk into a 1v2 ambush.
        if d1_enemies >= 2:
            score -= 16.0

        return score

    for u in remaining_units:
        uid = u["id"]
        ux, uy = u["pos"]
        upos = u["pos"]
        target = chosen_target[uid]
        m_grid = bfs_mask[uid]
        cands: list[tuple[float, str, tuple[int, int]]] = []

        # Option A: CLAIM current cell.
        cur_owner = owner_grid[uy][ux] if vis_grid[uy][ux] else player
        if cur_owner == enemy_player:
            claim_base = 24.0 if turn >= 196 else 18.0
        elif cur_owner is None:
            claim_base = 18.0 if turn >= 196 else 13.0
        else:
            claim_base = -4.0
        claim_score = claim_base + tactical_enemy_score(u, upos, is_claim=True)
        cands.append((claim_score, "claim", upos))

        # Option B: MOVE to each unoccupied orthogonal neighbor.
        t_mask = m_grid[target[1]][target[0]] if target is not None else 0
        for d_idx, (dx, dy) in enumerate(DIRS):
            nx, ny = ux + dx, uy + dy
            if not (0 <= nx < w and 0 <= ny < h):
                continue
            npos = (nx, ny)
            if npos in all_occupied:
                continue

            m_score = 0.0
            if target is not None:
                if t_mask & (1 << d_idx):
                    m_score += 4.2
                elif manhattan(npos, target) < manhattan(upos, target):
                    m_score += 2.1
                elif manhattan(npos, target) > manhattan(upos, target):
                    m_score -= 0.9

            # Direct cell quality of destination (breaks ties & rewards stepping on unowned cells).
            if vis_grid[ny][nx]:
                no = owner_grid[ny][nx]
                if no == enemy_player:
                    m_score += 4.2 if turn >= 197 else 2.4
                elif no is None:
                    m_score += 2.2 if turn >= 197 else 1.15
            m_score += 0.25 * cluster_val[ny][nx]

            if turn < 25:
                m_score += 0.35 * center_bonus(nx, ny) + 0.16 * (progress(nx, ny) / max_prog)

            # Small repulsion from already-committed attacking units.
            for apos in fixed_attacker_positions:
                if manhattan(npos, apos) == 1:
                    m_score -= 0.35

            m_score += tactical_enemy_score(u, npos, is_claim=False)
            cands.append((m_score, "move", npos))

        cands.sort(key=lambda item: (item[0], item[1] == "claim", -item[2][1], -item[2][0]), reverse=True)
        unit_candidates[uid] = cands

    # Step 7: Joint non-conflicting move selection across remaining units.
    n_rem = len(remaining_units)
    # Precompute optimistic upper bound per remaining unit for fast branch-and-bound.
    max_unit_scores = [unit_candidates[u["id"]][0][0] for u in remaining_units]
    suffix_max = [0.0] * (n_rem + 1)
    for i in range(n_rem - 1, -1, -1):
        suffix_max[i] = suffix_max[i + 1] + max_unit_scores[i]

    best_joint_score = -1e18
    best_joint_plan: list[tuple[str, tuple[int, int]]] = []
    cur_plan: list[tuple[str, tuple[int, int]]] = []
    used_move_dests: set[tuple[int, int]] = set()
    chosen_end_positions: list[tuple[int, int]] = []

    def joint_dfs(idx: int, acc_score: float) -> None:
        nonlocal best_joint_score, best_joint_plan
        if acc_score + suffix_max[idx] <= best_joint_score + 1e-9:
            return
        if idx == n_rem:
            best_joint_score = acc_score
            best_joint_plan = list(cur_plan)
            return

        uid = remaining_units[idx]["id"]
        # Top 4 candidates suffice (at most 5 total anyway).
        for sc, act_type, dest in unit_candidates[uid][:5]:
            if act_type == "move" and dest in used_move_dests:
                continue
            clump_pen = 0.0
            for prev_pos in chosen_end_positions:
                if manhattan(dest, prev_pos) == 1:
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

    reserved_move_dests: set[tuple[int, int]] = set()
    post_friendly_positions: list[tuple[int, int]] = list(fixed_attacker_positions)
    guaranteed_claims = 0

    for u, (act_type, dest) in zip(remaining_units, best_joint_plan):
        uid = u["id"]
        if act_type == "move":
            actions_by_uid[uid] = {"unit": uid, "type": "move", "to": [dest[0], dest[1]]}
            reserved_move_dests.add(dest)
            post_friendly_positions.append(dest)
        else:
            ux, uy = u["pos"]
            actions_by_uid[uid] = {"unit": uid, "type": "claim"}
            post_friendly_positions.append(u["pos"])
            if vis_grid[uy][ux] and owner_grid[uy][ux] != player:
                # Safe from death unless adjacent to a surviving enemy.
                if all(manhattan(u["pos"], e["pos"]) > 1 for e in surviving_enemies):
                    guaranteed_claims += 1

    # Step 8: Spawn selection (ramp fast to 6 units, spawn directly on frontier unowned cells).
    spawn_pos: list[int] | None = None
    if (
        len(my_units) < 6
        and turn <= 195
        and my_score >= 2
        and (my_score - enemies_on_my_cells + guaranteed_claims >= 2)
    ):
        best_spawn_score = -1e9
        best_spawn: tuple[int, int] | None = None

        for y in range(h):
            for x in range(w):
                if not vis_grid[y][x]:
                    continue
                pos = (x, y)
                if pos in all_occupied or pos in reserved_move_dests:
                    continue

                # Must be orthogonally adjacent to a cell we visibly own (not stood on by enemy).
                adj_safe_owned = False
                has_blind_nbr = False
                for dx, dy in DIRS:
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < w and 0 <= ny < h:
                        if not vis_grid[ny][nx]:
                            has_blind_nbr = True
                        elif owner_grid[ny][nx] == player and (nx, ny) not in enemy_positions:
                            adj_safe_owned = True
                if not adj_safe_owned:
                    continue

                o = owner_grid[y][x]
                if o == enemy_player:
                    s_score = 28.0
                elif o is None:
                    if turn > 193:
                        continue
                    s_score = 12.0
                else:
                    if turn > 191:
                        continue
                    s_score = 0.0

                if has_blind_nbr:
                    s_score -= 5.0

                # Local richness around spawn cell.
                for dx, dy in DIRS:
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < w and 0 <= ny < h:
                        s_score += 2.4 * base_val[ny][nx]
                for dy in range(-2, 3):
                    ny = y + dy
                    if not (0 <= ny < h):
                        continue
                    for dx in range(-2, 3):
                        if abs(dx) + abs(dy) != 2:
                            continue
                        nx = x + dx
                        if 0 <= nx < w:
                            s_score += 0.75 * base_val[ny][nx]

                # Enemy safety check: avoid cells adjacent to surviving enemies (block/instant-trade risk).
                adj_enemy = False
                for e in surviving_enemies:
                    ed = manhattan(pos, e["pos"])
                    if ed == 1:
                        adj_enemy = True
                        break
                    if ed == 2:
                        s_score -= 4.5
                if adj_enemy:
                    continue

                # Spacing from our post-action unit positions.
                if post_friendly_positions:
                    min_d = min(manhattan(pos, p) for p in post_friendly_positions)
                    s_score += min(min_d, 6) * 2.0
                    if min_d == 1:
                        s_score -= 3.5

                # Forward progress & early center control.
                s_score += 0.35 * progress(x, y)
                if turn < 30:
                    s_score += 2.0 * center_bonus(x, y)

                if s_score > best_spawn_score:
                    best_spawn_score = s_score
                    best_spawn = pos

        if best_spawn is not None and best_spawn_score > -12.0:
            spawn_pos = [best_spawn[0], best_spawn[1]]

    # Step 9: Strict final output validation (guarantee zero invalid orders).
    valid_actions: list[dict[str, Any]] = []
    used_move_final: set[tuple[int, int]] = set()
    enemy_id_set = set(enemy_map.keys())

    for u in my_units:
        uid = u["id"]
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
                    and manhattan(u["pos"], tpos) == 1
                    and tpos not in all_occupied
                    and tpos not in used_move_final
                ):
                    used_move_final.add(tpos)
                    valid_actions.append({"unit": uid, "type": "move", "to": [tx, ty]})
        elif atype == "attack":
            tid = act.get("target")
            if tid in enemy_id_set and manhattan(u["pos"], enemy_map[tid]["pos"]) == 1:
                valid_actions.append({"unit": uid, "type": "attack", "target": int(tid)})
        elif atype == "claim":
            valid_actions.append({"unit": uid, "type": "claim"})

    result: dict[str, Any] = {"actions": valid_actions}
    if spawn_pos is not None:
        spos = (spawn_pos[0], spawn_pos[1])
        if (
            len(my_units) < 6
            and my_score >= 2
            and 0 <= spos[0] < w
            and 0 <= spos[1] < h
            and vis_grid[spos[1]][spos[0]]
            and spos not in all_occupied
            and spos not in used_move_final
        ):
            result["spawn"] = spawn_pos

    return result


def main() -> None:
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
