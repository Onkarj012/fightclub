import json
import sys

state = json.load(sys.stdin)
player = state["player"]
cells = state["cells"]
occupied = {tuple(unit["position"]) for unit in state["visible_units"]}
actions = []
for unit in state["units"]:
    uid = unit["id"]
    x, y = unit["position"]
    adjacent = [enemy for enemy in state["visible_units"] if enemy["owner"] != player and sum(abs(a - b) for a, b in zip([x, y], enemy["position"])) == 1]
    if adjacent:
        actions.append({"unit": uid, "type": "attack", "target": adjacent[0]["id"]})
        continue
    if cells[y][x]["owner"] != player:
        actions.append({"unit": uid, "type": "claim"})
        continue
    moves = [[nx, ny] for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)) if 0 <= nx < 15 and 0 <= ny < 15 and (nx, ny) not in occupied]
    if not moves:
        actions.append({"unit": uid, "type": "claim"})
        continue
    def value(pos):
        nx, ny = pos
        cell = cells[ny][nx]
        if cell["visible"] and cell["owner"] != player:
            return 100
        if not cell["visible"]:
            return 50
        return 0
    destination = max(moves, key=lambda pos: (value(pos), -abs(7 - pos[0]) - abs(7 - pos[1]), -pos[1], -pos[0]))
    actions.append({"unit": uid, "type": "move", "to": destination})
print(json.dumps({"actions": actions}))
