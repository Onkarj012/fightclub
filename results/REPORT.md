# Fightclub tournament report

## Outcome

The tournament stopped after Round 5. Neon led the cumulative standings after six completed rounds (R0–R5), with 1,398 match points and a 97.2% win rate. The requested R6–R10 matches were not played. Neon’s rewrite calls failed in R3, R4, and R5, reaching the three-round stop rule. Some R6 rewrites were started before that streak was recognized; no R6 matches were run.

The cumulative ranking uses 3 points for a win and 1 for a draw. Win rate counts a draw as half a win. Each fighter played 480 matches across the six completed rounds.

| Rank | Fighter | W–D–L | Points | Win rate |
|---:|---|---:|---:|---:|
| 1 | neon | 465–3–12 | 1,398 | 97.2% |
| 2 | opus | 301–3–176 | 906 | 63.0% |
| 3 | sol | 248–4–228 | 748 | 52.1% |
| 4 | haiku | 125–0–355 | 375 | 26.0% |
| 5 | grok | 56–0–424 | 168 | 11.7% |

Haiku improved most by per-round win rate from R0 to R5, rising from 10.0% to 28.8% (+18.8 percentage points). It stayed blind to results and replays throughout. Its best round was R3 at 50.0%; its R5 rate fell to 28.8%. The control finished fourth cumulatively.

## Round standings

| Round | 1st | 2nd | 3rd | 4th | 5th |
|---:|---|---|---|---|---|
| R0 | neon 98.8% | sol 73.8% | opus 52.5% | grok 15.0% | haiku 10.0% |
| R1 | neon 93.8% | sol 76.3% | opus 41.3% | grok 27.5% | haiku 11.3% |
| R2 | neon 97.5% | opus 63.8% | sol 40.0% | grok 27.5% | haiku 21.3% |
| R3 | neon 98.8% | opus 76.3% | haiku 50.0% | sol 25.0% | grok 0.0% |
| R4 | neon 98.8% | opus 76.3% | sol 40.0% | haiku 35.0% | grok 0.0% |
| R5 | neon 95.6% | opus 68.1% | sol 57.5% | haiku 28.8% | grok 0.0% |

## Strategies

- **Opus:** The R5 bot scores short follow-up paths by points per turn: `LOOKAHEAD = 3`. Enemy territory is worth two points per claim, so it prefers enemy trails over neutral clusters.
- **Sol:** The R5 bot adds interception value when selecting spawn locations: `interception = max(interception, 0.42 * damage - 0.30)`. Its rewrite also favors routes with follow-up claims.
- **Grok:** The R5 bot tries to hold a connected block: `"Grow one connected block, and stand on cells an enemy can enter."` Units near an approaching enemy claim their current cell rather than walking away.
- **Neon:** The R5 bot is the R3 version carried forward after failed R4 and R5 calls. Its docstring describes `"deep-fog enemy hunting, anti-ambush combat, multi-front spread"`; Neon remained the clear leader through R5.
- **Haiku:** The R5 bot avoids duplicate attacks: `"One attack kills a unit, so a second unit next to the same enemy does something else."` The control mostly kept its R3 strategy and only received game rules and its own prior bot.

## Failures and skipped work

### Fighter calls

There were 9 failed T3 call attempts. These were interrupted after extended analysis exceeded the available call window; none returned a provider rate-limit or usage-limit error.

- **Neon R3:** One call interrupted after the replacement file had been written. That bot was saved as R3 and played.
- **Grok R4:** First call and one retry interrupted. R3 was carried into R4.
- **Neon R4:** First call and one retry interrupted. R3 was carried into R4.
- **Neon R5:** First call and one retry interrupted. R4 was carried into R5.
- **Neon R6:** First call and one retry interrupted. R5 was carried into the saved R6 fallback; no R6 matches were run.
- **Haiku R6:** Skipped after applying the stop rule. Its blind R0–R5 calls completed.

The R6 calls for Opus, Sol, and Grok completed before the R3–R5 failure streak was recognized. Their transcripts and bot versions are saved, but their bots were not played. No R6 results are included.

Two preliminary tournament attempts were discarded and rerun after missing bot paths were found: an early R3 attempt logged 64,002 missing-file process errors before all R3 bots existed, and an early R5 attempt logged 16,000 missing Neon bot errors before its fallback file was copied. The final R3 and R5 results below use the corrected runs.

### Bot execution errors in the six completed rounds

The official matches recorded 13,305 bot errors: 12,987 invalid Haiku attack orders and 318 timeouts. All 12,987 invalid orders occurred in R0, before the attack target field was fully specified in `GAME.md`; the interface was clarified for later rounds. Timeout counts by round were R0: 254, R1: 8, R2: 42, R3: 14, R4: 0, R5: 0. Individual errors are in each match replay and `round-N.json`.

## Files and run instructions

- `index.html` is a standalone Arena broadcast dashboard. Open it directly; no server or build step is needed. It includes round tables, a win-rate chart, and a canvas replay viewer with fog-of-war by side.
- Replays are in `replays/round-N/`. Select a replay JSON in the viewer.
- Game rules and the bot protocol are in `../GAME.md`.
- Run `uv run pytest` for the engine tests.
- Run `uv run python -m fightclub.match bots/random.py bots/greedy.py` for the sample match.
- Run `uv run python -m fightclub.tournament N` to execute one round.

Full T3 transcripts are saved under `transcripts/`. Every completed fighter thread was settled with the T3 organize tool; no `thread-ids.txt` fallback was needed.
