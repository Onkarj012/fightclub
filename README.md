# Fightclub

A small tournament for bots playing a fog-of-war strategy game. Each bot is a single Python file, and the match engine runs every bot in its own subprocess.

See `GAME.md` for the rules. Run the engine tests with `uv run pytest` and a sample match with `uv run python -m fightclub.match bots/random.py bots/greedy.py`.
