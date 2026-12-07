"""Regenerate the synthetic motif review sheet with optional pinned engine checks."""
import argparse
import csv
from pathlib import Path

import chess

from .engine import analyse, open_engine
from .motifs import detect
from .store import dump

ROOT = Path(__file__).resolve().parents[1]


def audit(engine, source, output):
    fields = ['id', 'fen', 'candidate_san', 'expected_motif', 'expected_outcome', 'reason',
              'observed_motif', 'observed_outcome', 'line_count', 'illegal_lines', 'verdict']
    with source.open(newline='') as handle, output.open('w', newline='') as report:
        writer = csv.DictWriter(report, fieldnames=fields)
        writer.writeheader()
        for row in csv.DictReader(handle):
            board = chess.Board(row['fen'])
            move = board.parse_san(row['candidate_san']).uci()
            facts = detect(board)
            if facts and not facts['verified'] and engine is not None:
                _, confirmed = analyse(engine, board, {'move': move, 'facts': dump(facts)})
                facts = confirmed or facts
            motif = facts['motif'] if facts else 'Quiet'
            verdict = 'acceptable' if not facts else (
                ('acceptable' if move in facts['acceptable'] else 'error') if facts['verified'] else 'unverified')
            illegal = checked = 0
            if facts:
                for root, replies in facts['refutations'].items():
                    for reply in replies:
                        checked += 1
                        line = board.copy()
                        try:
                            line.push_uci(root)
                            line.push_uci(reply)
                        except ValueError:
                            illegal += 1
            agrees = motif == row['expected_motif'] and verdict == row['expected_outcome']
            writer.writerow(dict(row, observed_motif=motif, observed_outcome=verdict,
                                 line_count=checked, illegal_lines=illegal,
                                 verdict='agrees' if agrees and not illegal else 'review'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stockfish')
    parser.add_argument('--output', type=Path, default=ROOT / 'docs' / 'audit-results.csv')
    args = parser.parse_args()
    source = ROOT / 'fixtures' / 'audit.csv'
    if args.stockfish:
        with open_engine(args.stockfish) as engine:
            audit(engine, source, args.output)
    else:
        audit(None, source, args.output)


if __name__ == '__main__':
    main()
