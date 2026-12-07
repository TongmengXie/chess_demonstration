import argparse
import bz2
import json
import os
import shutil
from pathlib import Path

from . import lessons, study
from .engine import Worker, open_engine
from .server import Server
from .sources import puzzle_import, quiet_import
from .store import database


def main():
    parser = argparse.ArgumentParser(description='Boardroom local chess coach')
    parser.add_argument('--db', default=os.environ.get('CHESS_COACH_DB', 'data/coach.sqlite'))
    commands = parser.add_subparsers(dest='command')
    serve = commands.add_parser('serve')
    serve.add_argument('--port', type=int, default=8765)
    commands.add_parser('report')
    puzzles = commands.add_parser('puzzles')
    puzzles.add_argument('csv', type=Path)
    puzzles.add_argument('pool', choices=['practice', 'assessment'])
    puzzles.add_argument('--limit', type=int, default=10_000)
    quiet = commands.add_parser('quiet')
    quiet.add_argument('pgn', type=Path)
    quiet.add_argument('pool', choices=['practice', 'assessment'])
    quiet.add_argument('--limit', type=int, default=24)
    trial = commands.add_parser('trial')
    trial.add_argument('manifest', type=Path)
    trial.add_argument('--id', default='pilot')
    trial.add_argument('--seed', type=int, required=True)
    skip = commands.add_parser('skip')
    skip.add_argument('trial')
    skip.add_argument('item')
    skip.add_argument('reason')
    args = parser.parse_args()
    engine = os.environ.get('STOCKFISH') or shutil.which('stockfish')
    with database(args.db) as conn:
        lessons.load_demo(conn)
        if args.command == 'report':
            print(json.dumps(study.report(conn), indent=2))
        elif args.command == 'puzzles':
            opener = bz2.open if args.csv.suffix == '.bz2' else open
            with opener(args.csv, 'rt', encoding='utf-8', newline='') as handle:
                print(json.dumps(puzzle_import(conn, handle, args.pool, args.limit), indent=2))
        elif args.command == 'quiet':
            if not engine:
                parser.error('Configure Stockfish 17.1 to verify quiet positions.')
            with args.pgn.open(encoding='utf-8-sig') as handle, open_engine(engine) as stockfish:
                print(json.dumps(quiet_import(conn, handle, stockfish, args.pool, args.limit), indent=2))
        elif args.command == 'trial':
            print(json.dumps(study.freeze_trial(conn, json.loads(args.manifest.read_text()),
                                                args.seed, args.id), indent=2))
        elif args.command == 'skip':
            row = conn.execute('UPDATE exposures SET exclusion=? WHERE experiment=? AND item_id=? AND actual IS NULL',
                               (args.reason, args.trial, args.item))
            if not row.rowcount:
                parser.error('No pending exposure matched the trial and item.')
    if args.command in (None, 'serve'):
        port = getattr(args, 'port', 8765)
        with Server(('127.0.0.1', port), args.db, Worker(args.db, engine)) as server:
            print(f'Boardroom is running at http://127.0.0.1:{port}', flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == '__main__':
    main()
