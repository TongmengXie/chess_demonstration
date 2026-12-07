# Data dictionary

Dates from PGNs retain their original precision. App timestamps use ISO 8601 UTC. UCI strings represent moves. JSON fields are encoded as compact JSON text in SQLite and can be decoded after export.

| Record | Key fields | Interpretation |
| --- | --- | --- |
| games | id, source, source_id, fingerprint, learner, white | Source ID within provider and deduplication fingerprint from starting FEN, moves, player names and date |
| games | date, white_rating, black_rating, control, event, arena, result, terminal, pgn, initial, moves, plies, status, unaided | Completed game metadata and original PGN record. Arena is 1 when explicit and otherwise unknown. Terminal uses board outcome or the supplied ending description. Transfer requires the player’s unaided confirmation. |
| decisions | id, game_id, ply, fen, history, move, reply | Learner move only. Ply is one-based within the imported game. FEN includes counters and raw en passant target. History replays from the game’s initial FEN. |
| decisions | clocks, elapsed, clock_flag, eligible, motif, rules, facts | Raw clock tags and precision, elapsed seconds or null, estimator flags, choice eligibility, detector version and candidate facts |
| analysis | decision_id, engine_key, budgets, results | Caches verified PVs, configurations, mover-facing centipawn or mate scores, WDL, expected score, search nodes and stability |
| items | id, pool, family, source_game, fingerprint, initial, history, motif, facts | Verified practice or assessment boards, game-group key and canonical position identity |
| attempts | id, item_id, pool, started, committed, candidate, reply, confidence, recall, duration, hints, first, outcome, no_tactic, medium, block, feedback, reply_correct | Elicited predictions and self-reported recollection. First is scoped to item and medium. A missing reply or an ambiguous reply score remains null. |
| schedule | item_id, interval, due, completed | Item-based reviews after 1, 3, 7 and 14 days |
| experiments | id, seed, protocol, created, assignment | Frozen manifest and seeded family assignment |
| exposures | experiment, item_id, condition, scheduled, actual, seconds, exclusion | Planned and measured exposure, or skipped reason |
| settings | key, value | Frozen evaluation pool and date |
| rejections | source, entry, reason | Rejected file entries. Duplicate counts are in each import response. |
| downloads | url, fetched, body | Local, expiring read cache for public archives. Exported records omit cached HTTP bodies. |

`facts.acceptable` lists moves accepted by the exercise rule. `facts.refutations` maps unsafe candidate moves to verified replies for published exercises. Pre-screened loose-piece rows carry `verified=false` until the engine worker confirms a usable decision. Confirmed rows carry `partial_denominator=true`. These counts describe the verified subset and should be excluded from pooled skill rates.

An accepted mate-prevention move avoids mate on the following ply under the rule. A strong engine move may still be preferable on other criteria. The overlap order is take mate, prevent mate, then loose-piece capture. Exact position keys discard counters, include legal en passant and castling, and group color mirrors plus horizontal reflections when castling rights are absent.

`%emt` supplies elapsed seconds when valid. For simple Fischer controls, remaining-time deltas use the same player's previous clock and increment. A fresh game starts from base time and tracks each player separately. Missing data, whole-second precision and possible resets or lag are recorded. Custom start clocks and delay calculations have no initial estimate.
