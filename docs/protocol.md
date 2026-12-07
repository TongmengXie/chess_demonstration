# Single-player pilot protocol

## Question and outcomes

Does reply-adaptive feedback improve acceptable first moves on unseen unprompted boards after seven days compared with conventional verified-line feedback given equal training time? The seven-day result is primary. Fourteen-day retention, quiet-board false alarms, reply accuracy, confidence, physical results, training minutes and the rate of confirmed target errors per 100 eligible decisions in normal rapid games are secondary. Freeze a practical target with the player. The suggested target is a 10 percentage-point gain with no increase in quiet-board errors or timeouts.

Start with two weeks of baseline games and blind tests, six weeks of training and a two-week retention check. Select Chess.com 10+0 if available. Otherwise select the most common rapid pool with at least 20 imported games and confirm its suitability before freezing. Confirm unaided play at import or from the completed-game replay. Only confirmed games enter transfer analysis. Keep sources, speed groups, other rapid controls and over-the-board games distinct.

Create at least 12 matched pairs if possible. Group by motif and distinct tactical geometry, then match for time budget, difficulty and baseline performance. Keep quiet boards from separate completed games. Keep blind positions, repeats, practice and printed-board exposures distinct. Stockfish budget, rules, split, random seed, exclusions and endpoint plan should be finalized before assignments. An independent reviewer should audit a sample of at least 30 items.

## Operational workflow

Import practice and assessment items using the CLI. Review the item IDs in the JSON export. Author a manifest with training start and matched pairs. An entry uses exact item IDs, as illustrated below. A practice slot can also use an unexposed verified error such as `decision-37` from the personal decisions export. Give each family distinct day-seven and day-fourteen items. The quiet list interleaves by phase and requires imported quiet assessment items.

```json
{
  "training_start": "2027-01-04",
  "pairs": [[
    {"family": "family-a", "practice": ["item-a1"], "day7": ["item-a7"], "day14": ["item-a14"]},
    {"family": "family-b", "practice": ["item-b1"], "day7": ["item-b7"], "day14": ["item-b14"]}
  ]],
  "quiet": ["quiet-seven", "quiet-fourteen"]
}
```

```sh
.venv/bin/python -m coach trial manifest.json --id pilot --seed 1729
.venv/bin/python -m coach skip pilot item-a1 'session missed'
.venv/bin/python -m coach report > local-report.json
```

The seeded assignment maps one family in each pair to A and one to B. Both elicit a move and reply. A shows conventional line feedback and ordinary replay. B can contrast the predicted reply with a verified refutation and invite the perspective switch. Schedule four twelve-minute sessions per week, with four minutes of personal replay, four of mixed positions, two of due reviews and two of reflection. Record practice duration and schedule comparable time for both conditions. Use one printed session each week and play three separate unaided rapid games. Practice is available from the saved training start. Assessment phases unlock 49 and 56 days after that start.

Report B minus A in percentage points with raw totals and missing items. The CLI uses complete family pairs for the paired contrast, exact sign randomisation through 16 pairs, fixed-seed sampling after that, and a family bootstrap interval when multiple pairs exist. Any before/after transfer change is descriptive. The transfer report resamples games when at least five games per period are available and shows per-game data for audit. Treat exposure imbalances, missing assessments, opponent changes and skill spillover as threats to interpretation.

The software records assignment and exposure, validates game and position separation, and supports day-seven/day-fourteen blocks. The operator must verify distinct geometries beyond the automatic grouping, match family difficulty, assemble and match personal-mistake families, confirm unaided play, supervise equal time and manage week-by-week attendance. No participant study has been run.
