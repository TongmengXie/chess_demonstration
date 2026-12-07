# Boardroom

Boardroom is a local chess coach for completed games. Start with the synthetic White lesson, or import a PGN and review a decision from your own games. Your first move and predicted reply are recorded before feedback appears. The app binds to loopback and stores its records in SQLite.

## Set up and launch

On Linux, macOS or WSL with Python 3.11 or newer:

```sh
./setup.sh
./launch.sh
```

Open [Boardroom](http://127.0.0.1:8765). Use `./launch.sh --port 8767` if needed. WSL users can open the same address in a Windows browser when localhost forwarding is enabled.

On Windows, install Python 3.11. From PowerShell in this directory:

```powershell
.\setup.ps1
.\launch.ps1
```

If PowerShell script execution is disabled, use `py -3.11 -m venv .venv`, then run `.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock` and `.\.venv\Scripts\python.exe -m coach serve` directly. After installing the pinned dependency, the demo runs with no network. Use a standard virtual environment and a pip wheel cache for air-gapped installation.

Optional engine setup is to download [Stockfish 17.1](https://github.com/official-stockfish/Stockfish/releases/tag/sf_17.1), set `STOCKFISH` to the absolute path of the executable and relaunch. On Linux or WSL use `export STOCKFISH=/absolute/path/to/stockfish`. On Windows use `$env:STOCKFISH = 'C:\path\stockfish.exe'`. From Progress choose **Run Stockfish**. If the Linux binary requires a newer glibc, build the release source using `make -C src -j4 build ARCH=x86-64` or the architecture matching your machine.

## First lesson

1. On the synthetic White board, play **g4** and predict **Nc6**. Choose a confidence level.
2. Open **Play the other side** and deliver **Qh4#**. Use **Try another move** for **e4** or another move that avoids immediate mate.
3. Open **New position** and then **Quiet contrast**. The Black demo plays the final decision from Black's perspective.
4. In Practice, try the unlabeled mixed demo or print the [cards](docs/physical-cards.pdf) and separate [answer key](docs/physical-key.pdf). Record the physical moves from the Practice screen.

Click or drag a piece, or submit SAN with Enter. The board prompts for promotion when multiple pieces are legal. Use the arrows beneath a review board to look back, and return to the last position to make a move.

## Import and evaluate

Import completed local PGNs by exact player name, case-insensitive. Public username import is optional and reads recent public Chess.com or Lichess completed games. Use **Over-the-board PGN** for physical games. The profile includes counts by source and exact clock, elapsed-time coverage, examples, three skill rows and the review schedule. A game can yield zero verified examples. Public username fetches use the providers below and may be unavailable in restricted environments.

The default database is `data/coach.sqlite`. Set `CHESS_COACH_DB` or pass `--db PATH` before the command to use another file. Progress offers exports and a confirmed delete control. The database, public archive cache and your separately saved exports are local. When sharing a report, review its game names and opponent fields first. Boardroom is an independent project with no affiliation with either game provider. [Chess.com PubAPI](https://support.chess.com/en/articles/9650547-what-is-the-pubapi-and-how-do-i-use-it) · [Lichess API](https://lichess.org/api)

```sh
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m coach report > /tmp/boardroom-report.json
.venv/bin/python -m coach puzzles /path/to/lichess_puzzles.csv.bz2 assessment
.venv/bin/python -m coach quiet /path/to/separate_games.pgn assessment
.venv/bin/python -m coach.audit --stockfish /path/to/stockfish
```

Use the equivalent `.venv\Scripts\python.exe` on Windows. The puzzle importer processes at most 10,000 rows by default. It accepts plain CSV and bzip2 CSV. Decompress the Lichess zstd download to CSV with a local zstd utility before importing. Try **Start mixed block** after importing verified test items. The printed routes `/cards` and `/key` can also be saved as separate PDFs from the browser. [Lichess open data and puzzle schema](https://database.lichess.org/#puzzles)

## Handover

- [Data dictionary](docs/data-dictionary.md)
- [Pilot protocol](docs/protocol.md)
- [Implementation and evaluation report](docs/report.md)
- [Synthetic review sheet](docs/audit-results.csv)

Runtime dependencies are Python's standard library and the pinned `chess` distribution, GPL-3.0-or-later. Optional Stockfish 17.1 is GPL-3.0. Chess piece diagrams use the local browser's Unicode fonts. Lichess data is CC0. The optional human-move model stays outside this release. [python-chess](https://github.com/niklasf/python-chess) · [Stockfish](https://github.com/official-stockfish/Stockfish) · [Lichess open data](https://database.lichess.org/)
