import json
import sys

state = json.load(sys.stdin)
player = state["player"]
seed = state["turn"] * 37 + player * 901

def choose(options):
    global seed
    seed = (seed * 1103515245 + 12345) & 0x7fffffff
    return options[seed % len(options)]

actions = []
for unit in state["units"]:
    options = ["move", "claim"]
    enemies = [enemy for enemy in state["visible_units"] if enemy["owner"] != player and sum(abs(a - b) for a, b in zip(unit["position"], enemy["position"])) == 1]
    if enemies:
        actions.append({"unit": unit["id"], "type": "attack", "target": enemies[0]["id"]})
        continue
    kind = choose(options)
    if kind == "claim":
        actions.append({"unit": unit["id"], "type": kind})
    else:
        x, y = unit["position"]
        moves = [[nx, ny] for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)) if 0 <= nx < 15 and 0 <= ny < 15]
        actions.append({"unit": unit["id"], "type": "move", "to": choose(moves)})
print(json.dumps({"actions": actions}))
