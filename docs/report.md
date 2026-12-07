# Boardroom implementation report

Boardroom launches locally and completes the synthetic White and Black review flows. In the White fixture it imports four plies, estimates five seconds for White’s second move, starts immediately before 2.g4, accepts 2…Nc6 as the learner’s legal prediction, reveals 2…Qh4# after commitment and lets the player deliver it. The rule also accepts 2.e4 and other moves that prevent immediate mate. The synthetic user can continue into a different mating geometry and a quiet board.

## Verification

| Check | Result |
| --- | --- |
| Clean setup | The pinned package installed into a fresh Python 3.11 environment using the setup script. |
| Automated suite | 12 tests passed with Stockfish enabled, covering both colours, clocks, deduplication, legality, missed punishment, position history, split, concealment, schedule, trial assignment and worker resume. |
| Browser | Headless Firefox exercised board clicks, typed SAN, confidence, side switch, checkmate, safe retry and the next board. It also imported the PGN through the browser, confirmed deduplication, opened the profile and observed the Stockfish worker complete. |
| Physical exercise | Two A4 card pages and a separate two-page key were generated and inspected. |
| Engine | Stockfish 17.1 was built from official release source for the host’s GLIBC. Native WDL, one thread and 32 MiB hash are fixed. The test screens four synthetic decisions at 20,000 nodes, confirms selected roots at 200,000 and processes zero decisions on an unchanged second run. The whole 12-test suite with engine took about 2.4 seconds on an AMD EPYC 7643 host. This is a smoke benchmark. |
| Real player evidence | No personal games, participant attempts, independent audit, week-by-week exposure or over-the-board results were supplied. |

## Provisional accuracy

The predefined synthetic sheet contains 32 candidate decisions. It includes safe alternatives, cases that miss a mate, examples that hang a piece, and intended quiet controls. The check agreed with 27 of 32 expected labels and outcomes, or 84.4%, with zero illegal refutations in 33 checked lines. A descriptive Wilson interval is approximately 68% to 93% under an independence assumption. Several cases share boards, so treat that interval as illustrative.

| Case type | Agreement |
| --- | --- |
| Prevent mate in one | 12 / 13 |
| Take mate in one | 5 / 5 |
| Avoid a loose-piece loss | 6 / 6 |
| Intended quiet | 4 / 8 |

The preset expected that Kf1 would allow mate on a back-rank fixture. The king can escape via e2, so the implementation correctly accepts the move. The four quiet disagreements were opening choices on boards with legal moves that leave a piece loose. The broad prefilter can label the position as a possible opportunity even when the learner plays an ordinary move. Loose-piece lessons require Stockfish confirmation, and only the subset with confirmed classifications is counted. The original expectations remain in the sheet for traceability. The audit lacks independent human review and a broad sample of deliberately compensating sacrifices. The provisional score is below the brief’s target. [Expected audit cases](../fixtures/audit.csv) · [Generated review sheet](audit-results.csv)

## Study readiness

The software imports and replays local completed games, fetches optional public archives on request, schedules item reviews, imports bounded samples of open puzzles and quiet boards, records the first move on an unlabeled test board, and generates a reproducible pilot report. It stores a seeded family assignment and calculates matched contrasts and game-level transfer summaries. The WDL expectation is an engine score proxy. A review prediction describes the review attempt, and recollection has its own field.

Some study operations remain manual. The operator must select and audit families, match practice budgets and difficulties, monitor attendance, and verify position separation beyond exact transformations and the one-piece near-duplicate rule used on imported pools. Closely related retries are item-based and can repeat a board. Stockfish analysis resumes by skipping cached decisions when restarted. The evaluation control and periods require confirmed unaided games, dated results and enough eligible decisions. The loose-piece transfer rate is withheld because its opportunity denominator is incomplete. Windows and live public username imports were not exercised in this environment.

Personalised move prediction already exists. Maia and subsequent individual modelling studies motivate measuring a person’s predictions, while this coach tests a teaching intervention with transfer and retention outcomes. A future personal model should first beat simple baselines on chronological holdouts and may still fail to improve teaching. The current implementation trains zero models. [Maia study](https://arxiv.org/abs/2006.01855) · [Individual modelling study](https://arxiv.org/abs/2008.10086)

Begin with a local PGN and the short review loop. Before interpreting the loose-piece counts or freezing the study, review fresh positions independently and refine the rule that determines whether a candidate is plausible enough to count as an opportunity. The follow-up pilot can estimate individual benefit once observations exist.
