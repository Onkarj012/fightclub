from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SIZE = 15
MAX_TURNS = 200
MAX_UNITS = 6
MOVE_TIMEOUT = 0.1


@dataclass
class Unit:
    id: int
    owner: int
    x: int
    y: int


@dataclass
class Game:
    turn: int = 0
    units: dict[int, Unit] = field(default_factory=dict)
    owners: list[list[int | None]] = field(default_factory=lambda: [[None for _ in range(SIZE)] for _ in range(SIZE)])
    claim_age: dict[tuple[int, int], int] = field(default_factory=dict)
    next_unit_id: int = 0
    failures: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def new(cls, seed: int = 0) -> Game:
        game = cls()
        offset = seed % 5
        game.units = {0: Unit(0, 0, offset, 0), 1: Unit(1, 1, 14 - offset, 14)}
        game.next_unit_id = 2
        return game

    def scores(self) -> list[int]:
        return [sum(owner == player for row in self.owners for owner in row) for player in (0, 1)]

    def visible(self, player: int) -> set[tuple[int, int]]:
        return {
            (x, y)
            for x in range(SIZE)
            for y in range(SIZE)
            if any(abs(unit.x - x) + abs(unit.y - y) <= 3 for unit in self.units.values() if unit.owner == player)
        }

    def state(self, player: int) -> dict[str, Any]:
        visible = self.visible(player)
        rows = [[{"owner": self.owners[y][x] if (x, y) in visible else None, "visible": (x, y) in visible} for x in range(SIZE)] for y in range(SIZE)]
        return {
            "player": player,
            "turn": self.turn,
            "units": [{"id": u.id, "owner": u.owner, "position": [u.x, u.y]} for u in sorted(self.units.values(), key=lambda u: u.id) if u.owner == player],
            "visible_units": [{"id": u.id, "owner": u.owner, "position": [u.x, u.y]} for u in sorted(self.units.values(), key=lambda u: u.id) if (u.x, u.y) in visible],
            "cells": rows,
            "scores": self.scores(),
        }

    def apply_round(self, orders: list[dict[str, Any]], spawns: list[list[int] | None]) -> None:
        starts = {uid: (u.x, u.y) for uid, u in self.units.items()}
        alive = set(self.units)
        killed: set[int] = set()
        claims: set[int] = set()
        moves: dict[int, tuple[int, int]] = {}
        attacks: list[tuple[int, int]] = []
        for player, output in enumerate(orders):
            for action in output.get("actions", []):
                uid = action.get("unit")
                if not isinstance(uid, int) or uid not in self.units or self.units[uid].owner != player:
                    continue
                kind = action.get("type")
                if kind == "claim":
                    claims.add(uid)
                elif kind == "move":
                    dest = action.get("to")
                    if valid_position(dest):
                        x, y = dest
                        sx, sy = starts[uid]
                        if abs(x - sx) + abs(y - sy) == 1:
                            moves[uid] = (x, y)
                elif kind == "attack":
                    target = action.get("target")
                    if isinstance(target, int) and target in self.units and self.units[target].owner != player:
                        tx, ty = starts[target]
                        sx, sy = starts[uid]
                        if abs(tx - sx) + abs(ty - sy) == 1:
                            attacks.append((uid, target))
        killed.update(target for _, target in attacks)
        alive.difference_update(killed)
        destinations: dict[tuple[int, int], list[int]] = {}
        occupied = {position: uid for uid, position in starts.items()}
        for uid, pos in moves.items():
            if uid in alive and pos not in occupied:
                destinations.setdefault(pos, []).append(uid)
        for pos, ids in destinations.items():
            if len(ids) == 1:
                self.units[ids[0]].x, self.units[ids[0]].y = pos
        for uid in alive:
            if uid in claims:
                unit = self.units[uid]
                pos = (unit.x, unit.y)
                self.owners[pos[1]][pos[0]] = unit.owner
                self.claim_age[pos] = self.turn
        spawn_candidates: list[tuple[int, tuple[int, int]]] = []
        for player, coord in enumerate(spawns):
            if not valid_position(coord) or sum(unit.owner == player for unit in self.units.values() if unit.id in alive) >= MAX_UNITS or self.scores()[player] < 2:
                continue
            x, y = coord
            if any(unit.x == x and unit.y == y for unit in self.units.values() if unit.id in alive):
                continue
            if any(self.owners[ny][nx] == player for nx, ny in neighbors(x, y)):
                spawn_candidates.append((player, (x, y)))
        counts = {pos: sum(candidate == pos for _, candidate in spawn_candidates) for _, pos in spawn_candidates}
        for player, (x, y) in spawn_candidates:
            if counts[(x, y)] > 1:
                continue
            oldest = sorted((age, pos) for pos, age in self.claim_age.items() if self.owners[pos[1]][pos[0]] == player)[:2]
            for _, (cx, cy) in oldest:
                self.owners[cy][cx] = None
                self.claim_age.pop((cx, cy), None)
            self.units[self.next_unit_id] = Unit(self.next_unit_id, player, x, y)
            alive.add(self.next_unit_id)
            self.next_unit_id += 1
        self.units = {uid: u for uid, u in self.units.items() if uid in alive}
        self.turn += 1

    def run_bot(self, path: Path, player: int) -> dict[str, Any]:
        try:
            result = subprocess.run([sys.executable, str(path.resolve())], input=json.dumps(self.state(player)), text=True, capture_output=True, timeout=MOVE_TIMEOUT)
            if result.returncode != 0:
                raise ValueError(f"exit {result.returncode}: {result.stderr[:300]}")
            output = json.loads(result.stdout)
            if not isinstance(output, dict) or not isinstance(output.get("actions"), list):
                raise ValueError("expected an object with an actions list")
            for action in output.get("actions", []):
                if not isinstance(action, dict) or not isinstance(action.get("unit"), int) or action.get("type") not in {"move", "claim", "attack"}:
                    raise ValueError("invalid action")
            if "spawn" in output and output["spawn"] is not None and not valid_position(output["spawn"]):
                raise ValueError("invalid spawn coordinate")
            accepted = []
            ordered: set[int] = set()
            for action in output.get("actions", []):
                unit = self.units.get(action["unit"])
                reason = None
                if unit is None or unit.owner != player:
                    reason = "unit is not owned by this player"
                elif unit.id in ordered:
                    reason = "unit has more than one order"
                elif action["type"] == "move":
                    dest = action.get("to")
                    if not valid_position(dest) or abs(dest[0] - unit.x) + abs(dest[1] - unit.y) != 1:
                        reason = "move must go to an orthogonal neighbor"
                elif action["type"] == "attack":
                    target = self.units.get(action.get("target"))
                    if target is None or target.owner == player or abs(target.x - unit.x) + abs(target.y - unit.y) != 1:
                        reason = "attack target must be an adjacent enemy"
                if reason:
                    self.failures.append({"turn": self.turn, "player": player, "bot": str(path), "error": f"invalid action for unit {action['unit']}: {reason}"})
                else:
                    accepted.append(action)
                    ordered.add(unit.id)
            output["actions"] = accepted
            return output
        except (subprocess.TimeoutExpired, OSError, ValueError, json.JSONDecodeError) as exc:
            self.failures.append({"turn": self.turn, "player": player, "bot": str(path), "error": str(exc)[:500]})
            return {"actions": []}

    def play(self, bot0: Path, bot1: Path, replay_path: Path | None = None) -> dict[str, Any]:
        replay: dict[str, Any] = {"version": 1, "players": [bot0.parent.name, bot1.parent.name], "turns": [], "failures": self.failures}
        for _ in range(MAX_TURNS):
            before_units = [unit_json(u) for u in self.units.values()]
            before_owners = [self.owners[y][x] for y in range(SIZE) for x in range(SIZE)]
            out0, out1 = self.run_bot(bot0, 0), self.run_bot(bot1, 1)
            self.apply_round([out0, out1], [out0.get("spawn"), out1.get("spawn")])
            replay["turns"].append({"units": before_units, "owners": before_owners, "actions": [out0, out1], "scores": self.scores()})
        result = {"scores": self.scores(), "winner": None if self.scores()[0] == self.scores()[1] else self.scores().index(max(self.scores())), "turn": self.turn, "failures": self.failures}
        replay["result"] = result
        if replay_path is not None:
            replay_path.parent.mkdir(parents=True, exist_ok=True)
            replay_path.write_text(json.dumps(replay, separators=(",", ":")))
        return result


def unit_json(unit: Unit) -> dict[str, Any]:
    return {"id": unit.id, "owner": unit.owner, "position": [unit.x, unit.y]}


def valid_position(value: Any) -> bool:
    return isinstance(value, list) and len(value) == 2 and all(isinstance(v, int) and 0 <= v < SIZE for v in value)


def neighbors(x: int, y: int) -> list[tuple[int, int]]:
    return [(nx, ny) for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)) if 0 <= nx < SIZE and 0 <= ny < SIZE]
