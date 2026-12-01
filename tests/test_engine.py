from fightclub.engine import Game, Unit, neighbors


def test_claim_scores_current_cell():
    game = Game.new()
    game.apply_round([{"actions": [{"unit": 0, "type": "claim"}]}, {"actions": []}], [None, None])
    assert game.scores() == [1, 0]


def test_move_only_orthogonally_one_cell():
    game = Game.new()
    game.apply_round([{"actions": [{"unit": 0, "type": "move", "to": [1, 0]}]}, {"actions": []}], [None, None])
    assert (game.units[0].x, game.units[0].y) == (1, 0)
    game.apply_round([{"actions": [{"unit": 0, "type": "move", "to": [3, 0]}]}, {"actions": []}], [None, None])
    assert (game.units[0].x, game.units[0].y) == (1, 0)


def test_attack_kills_adjacent_enemy():
    game = Game.new()
    game.units[0] = Unit(0, 0, 13, 14)
    game.apply_round([{"actions": [{"unit": 0, "type": "attack", "target": 1}]}, {"actions": []}], [None, None])
    assert 1 not in game.units


def test_fog_uses_manhattan_distance_three():
    game = Game.new()
    visible = game.visible(0)
    assert (3, 0) in visible
    assert (4, 0) not in visible


def test_spawn_costs_two_oldest_claims():
    game = Game.new()
    for _ in range(2):
        game.apply_round([{"actions": [{"unit": 0, "type": "claim"}]}, {"actions": []}], [None, None])
    game.apply_round([{"actions": [{"unit": 0, "type": "move", "to": [1, 0]}]}, {"actions": []}], [None, None])
    game.apply_round([{"actions": [{"unit": 0, "type": "claim"}]}, {"actions": []}], [None, None])
    before = game.scores()[0]
    game.apply_round([{"actions": []}, {"actions": []}], [[0, 1], None])
    assert game.scores()[0] == before - 2
    assert len([unit for unit in game.units.values() if unit.owner == 0]) == 2


def test_neighbors_stay_inside_board():
    assert neighbors(0, 0) == [(1, 0), (0, 1)]


def test_same_destination_cancels_both_moves():
    game = Game.new()
    game.units[0] = Unit(0, 0, 6, 7)
    game.units[1] = Unit(1, 1, 8, 7)
    game.apply_round([{"actions": [{"unit": 0, "type": "move", "to": [7, 7]}]}, {"actions": [{"unit": 1, "type": "move", "to": [7, 7]}]}], [None, None])
    assert (game.units[0].x, game.units[0].y) == (6, 7)
    assert (game.units[1].x, game.units[1].y) == (8, 7)


def test_same_spawn_destination_cancels_both_spawns():
    game = Game.new()
    game.owners[0][0] = 0
    game.owners[0][1] = 0
    game.owners[1][0] = 0
    game.owners[2][1] = 1
    game.owners[3][1] = 1
    game.claim_age = {(0, 0): 0, (1, 0): 1, (0, 1): 2, (1, 2): 3, (1, 3): 4}
    game.units[0] = Unit(0, 0, 5, 5)
    game.units[1] = Unit(1, 1, 9, 9)
    game.apply_round([{"actions": []}, {"actions": []}], [[1, 1], [1, 1]])
    assert len(game.units) == 2
