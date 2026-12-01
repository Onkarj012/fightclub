# Fightclub rules

Fightclub is an original territory game on a 15 by 15 grid. Two players play 200 rounds. Both players issue orders once per round; orders resolve together. The player with more claimed cells after round 200 wins. A tie is a draw.

## Units and orders

Each player starts with one unit near opposite corners: player 0 at (seed mod 5, 0), player 1 at (14 minus seed mod 5, 14). A normal match uses seed zero. Tournament matches vary the seed. A unit may receive one order per round:

- `move` to one orthogonal neighboring cell.
- `claim` the cell it currently occupies. Claiming a neutral or opponent-owned cell makes it yours. Claiming your own cell has no effect.
- `attack` an enemy unit on an orthogonally adjacent cell.

All moves are checked against starting positions. A unit cannot move into any cell occupied at the start of the round. If two units choose the same empty destination, neither moves. Attacks also use starting positions and kill their target immediately. Multiple attacks on a unit still count as one kill. A unit killed this round cannot claim or move. Claims happen after movement and combat, so a surviving unit that claims scores the cell it occupied at round start. Each unit acts independently; omitted or invalid orders do nothing.

Spawning uses the optional `spawn` coordinate in the output JSON. A player may spawn at most one unit per round, with a maximum of six units. The destination must be an unoccupied cell orthogonally adjacent to a cell they own, and spawning costs two claimed cells: the player's two oldest claims become neutral. If both players pick the same cell, neither unit spawns. A spawn is created after all other orders and cannot act until the next round. This makes expansion valuable while giving opponents something to raid.

## Fog and scoring

A player sees a cell if it is within Manhattan distance 3 of any of their living units. Their own units and visible enemy units are included in the view. Cell owners outside that range are `null` with `visible: false`; `visible: true` and `owner: null` means the cell is known to be neutral. Players always see their own complete unit list, their claimed-cell count, and the current round. Hidden enemy units and territory are omitted. Units can be used to scout, while an opponent can move through unseen territory and threaten claims without revealing its route.

The engine sends one JSON object on stdin each round and expects one JSON object on stdout. The input has `player`, `turn`, `units` (your units only, with id, position, owner), `visible_units`, `cells` (15 rows indexed as `cells[y][x]`, each cell has `{owner, visible}`), and `scores` in player 0 then player 1 order. Each action has your unit id in `unit`. A move uses `{"unit":1,"type":"move","to":[1,0]}`, a claim uses `{"unit":1,"type":"claim"}`, and an attack uses `{"unit":1,"type":"attack","target":8}` where `target` is the visible enemy unit id. A full output can be `{"actions":[{"unit":1,"type":"move","to":[1,0]},{"unit":2,"type":"attack","target":8}],"spawn":[1,0]}`. `spawn` is optional and is a coordinate. Each bot is one Python file, started in a fresh subprocess with a 100 ms limit. A timeout, crash, malformed JSON, or invalid output means that player's units do nothing for the round. The match log records these failures.
