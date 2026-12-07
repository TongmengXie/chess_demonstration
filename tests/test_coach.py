import io
import json
import os
import tempfile
import unittest
from pathlib import Path

import chess

from coach import lessons, study
from coach.engine import Worker
from coach.motifs import LOOSE, PREVENT, TAKE, detect, geometry_key
from coach.server import export, mixed, print_page
from coach.sources import puzzle_import
from coach.store import database, import_pgn


class CoachTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'test.sqlite'

    def test_exact_demo(self):
        with database(self.path) as conn:
            lessons.load_demo(conn)
            white = conn.execute('SELECT * FROM games WHERE white=1').fetchone()
            self.assertEqual((white['plies'], white['terminal']), (4, 'CHECKMATE'))
            decision = conn.execute('SELECT * FROM decisions WHERE game_id=? AND ply=3', (white['id'],)).fetchone()
            self.assertEqual(decision['elapsed'], 5.0)
            item = lessons.exercises(conn, demo=True)[0]
            attempt = lessons.start(conn, item['id'])
            self.assertNotIn('g2g4', json.dumps(attempt['context']))
            self.assertNotIn('Qh4', json.dumps(attempt))
            self.assertNotIn('0-1', json.dumps(attempt))
            with self.assertRaises(ValueError):
                lessons.feedback(conn, attempt['token'])
            token = attempt['token']
            lessons.choose(conn, token, 'g4')
            result = lessons.commit(conn, token, 'Nc6', 'high', "don't remember")
            self.assertEqual(result['predicted']['san'], 'g4 Nc6')
            self.assertEqual(result['strongest']['san'], 'g4 Qh4#')
            self.assertEqual(result['original']['san'], 'g4 Qh4#')
            self.assertLessEqual(len(result['explanation'].split()), 50)
            self.assertTrue(lessons.switch_sides(conn, token, 'Qh4#')['mate'])
            self.assertIn('e4', result['acceptable'])
            self.assertGreater(len(result['acceptable']), 1)
            retry = lessons.start(conn, item['id'])['token']
            lessons.choose(conn, retry, 'e4')
            self.assertTrue(lessons.commit(conn, retry, None, 'medium')['outcome'])
            self.assertEqual([r['first'] for r in conn.execute('SELECT first FROM attempts ORDER BY started')], [1,0])
            self.assertEqual(len(study.dashboard(conn)['due']), 4)

    def test_black_and_dedup(self):
        with database(self.path) as conn:
            lessons.load_demo(conn)
            pgn = lessons.DEMO.read_text()
            self.assertEqual(import_pgn(conn, pgn, 'Demo')['imported'], 1)
            self.assertEqual(import_pgn(conn, pgn, 'Demo')['duplicates'], 1)
            self.assertEqual(import_pgn(conn, pgn, 'Someone')['rejected'], 1)
            item = lessons.exercises(conn)[0]
            self.assertEqual(item['color'], 'Black')
            attempt = lessons.start(conn, item['id'])
            self.assertEqual(attempt['board']['squares'][0]['square'], 'h1')
            self.assertTrue(lessons.choose(conn, attempt['token'], 'Qh4#')['terminal'])
            self.assertTrue(lessons.commit(conn, attempt['token'], None, 'high')['outcome'])

    def test_missing_and_reported_clock(self):
        with database(self.path) as conn:
            pgn = lessons.DEMO.read_text().replace('[%clk 0:09:57]', '').replace(
                '[%clk 0:09:52]', '[%clk 0:09:52.25] [%emt 0:00:04.25]', 1)
            import_pgn(conn, pgn, 'Learner')
            self.assertEqual([row['elapsed'] for row in conn.execute('SELECT * FROM decisions')], [None, 4.25])
            row = conn.execute('SELECT clocks FROM decisions WHERE ply=3').fetchone()
            self.assertEqual(json.loads(row['clocks']), dict(clk=['0:09:52.25'], emt=['0:00:04.25']))

    def test_custom_start_and_promotion(self):
        pgn = '''[Event "Promotion fixture"]
[White "Learner"]
[Black "Synthetic"]
[Result "1-0"]
[SetUp "1"]
[FEN "7k/P7/8/8/8/8/8/6K1 w - - 0 1"]

1. a8=R+ 1-0
'''
        with database(self.path) as conn:
            self.assertEqual(import_pgn(conn, pgn, 'Learner')['imported'], 1)
            move = conn.execute('SELECT move FROM decisions').fetchone()['move']
            self.assertEqual(move, 'a7a8r')
            self.assertEqual(lessons.legal_move(chess.Board('7k/P7/8/8/8/8/8/6K1 w - - 0 1'), 'a8=N').uci(),
                             'a7a8n')

    def test_rejection_and_forced_moves(self):
        with database(self.path) as conn:
            pgn = lessons.DEMO.read_text().replace('0-1','*')
            self.assertEqual(import_pgn(conn, pgn, 'Learner')['rejected'], 1)
            forced = '''[White "Learner"]
[Black "Opponent"]
[Result "0-1"]
[SetUp "1"]
[FEN "7k/8/8/8/8/2q5/r2n4/K7 w - - 0 1"]

1. Kxa2 0-1
'''
            board = chess.Board('7k/8/8/8/8/2q5/r2n4/K7 w - - 0 1')
            self.assertEqual(board.legal_moves.count(), 1)
            self.assertEqual(import_pgn(conn, forced, 'Learner')['imported'], 1)
            self.assertFalse(conn.execute('SELECT eligible FROM decisions').fetchone()['eligible'])

    def test_mixed_and_print(self):
        with database(self.path) as conn:
            lessons.load_demo(conn)
            block = mixed(conn, True)
            self.assertEqual(len(block),2)
            lessons.choose(conn, block[0]['token'], block[0]['board']['legal'][0])
            with self.assertRaises(ValueError):
                lessons.feedback(conn, block[0]['token'])
            lessons.choose(conn, block[1]['token'], block[1]['board']['legal'][0], no_tactic=True)
            self.assertIn('outcome', lessons.feedback(conn, block[0]['token']))
            with self.assertRaises(ValueError):
                mixed(conn, True)
            self.assertNotIn('Acceptable', print_page(conn, False))
            self.assertIn('Acceptable',print_page(conn,True))
            self.assertNotIn('downloads', export(conn))

    def test_missed_punishment_still_counts_as_risk(self):
        with database(self.path) as conn:
            pgn = lessons.DEMO.read_text().replace('Qh4#', 'Nc6')
            import_pgn(conn, pgn, 'Learner')
            item = lessons.exercises(conn)[0]
            attempt = lessons.start(conn, item['id'])
            lessons.choose(conn, attempt['token'], 'g4')
            result = lessons.commit(conn, attempt['token'], 'Nc6', 'medium')
            self.assertEqual(result['original']['san'], 'g4 Nc6')
            self.assertEqual(result['strongest']['san'], 'g4 Qh4#')
            self.assertEqual(study.dashboard(conn)['skills']['manual 600+0'][PREVENT]['errors'], 1)

    def test_board_history(self):
        from coach.store import board_at
        history = 'e2e4 a7a6 e4e5 d7d5'.split()
        board = board_at(chess.STARTING_FEN, history)
        self.assertIn(chess.Move.from_uci('e5d6'), board.legal_moves)
        board.push_uci('e5d6')
        self.assertIsNone(board.piece_at(chess.D5))
        root = '4k3/8/8/8/8/8/8/R3K2R w KQ - 0 1'
        castled = board_at(root, ['e1g1'])
        self.assertEqual(castled.piece_at(chess.F1), chess.Piece(chess.ROOK, chess.WHITE))
        repeated = board_at(chess.STARTING_FEN, 'g1f3 g8f6 f3g1 f6g8'.split() * 2)
        self.assertTrue(repeated.is_repetition(3))

    def test_puzzle_setup_and_split(self):
        pos = chess.Board()
        for uci in ('f2f3','e7e5'):
            pos.push_uci(uci)
        file = 'PuzzleId,FEN,Moves,GameUrl\nfirst,' + pos.fen() + ',g2g4 d8h4,https://lichess.org/example#2\n'
        with database(self.path) as conn:
            self.assertEqual(puzzle_import(conn, io.StringIO(file), 'assessment')['imported'], 1)
            self.assertEqual(puzzle_import(conn, io.StringIO(file), 'practice')['imported'], 0)
            row = conn.execute('SELECT * FROM items').fetchone()
            self.assertEqual(json.loads(row['history']), ['g2g4'])
            self.assertEqual(row['motif'], TAKE)

    def test_motif_identity_and_compensation_prefilter(self):
        board = chess.Board('r5k1/5ppp/8/8/8/8/1R3PPP/6K1 w - - 0 1')
        facts = detect(board)
        self.assertEqual(facts['motif'], LOOSE)
        self.assertFalse(facts['verified'])
        self.assertIn('b2a2', facts['refutations'])
        self.assertEqual(geometry_key(board), geometry_key(board.mirror()))
        self.assertEqual(geometry_key(board), geometry_key(board.transform(chess.flip_horizontal)))
        report = study.paired_summary([0.25, 0.5])
        self.assertEqual(report['difference_pp'], 37.5)
        self.assertEqual(report['randomisation_p'], 0.5)

    def test_frozen_trial_is_deterministic(self):
        with database(self.path) as conn:
            from coach.store import dump
            for index in range(6):
                conn.execute('INSERT INTO items VALUES (?,?,?,?,?,?,?,?,?)', (
                    str(index), 'practice' if index % 3 == 0 else 'assessment', str(index // 3),
                    str(index), str(index), chess.STARTING_FEN, '[]', None, dump(dict(
                        motif=None, acceptable=['e2e4'], verified=True, refutations={}))))
            manifest = dict(training_start='2025-01-01',pairs=[[dict(
                family=family, practice=[str(start)], day7=[str(start+1)], day14=[str(start+2)])
                for family, start in [('one',0),('two',3)]]])
            first = study.freeze_trial(conn, manifest, 42, 'first')
            second = study.freeze_trial(conn, manifest, 42, 'second')
            self.assertEqual(first, second)
            self.assertEqual({row['condition'] for row in first['schedule']}, {'A','B'})
            self.assertEqual(study.report(conn)['status'], 'Insufficient evidence')
            trial = study.trial_start(conn, 'first', 'day7')
            lessons.choose(conn, trial[0]['token'], 'e4')
            lessons.choose(conn, trial[1]['token'], 'e4')
            self.assertEqual(study.report(conn)['trials'][0]['assessment']['day7']['paired']['difference_pp'], 0)

    @unittest.skipUnless(os.environ.get('STOCKFISH'), 'configure Stockfish 17.1 for UCI integration')
    def test_stockfish_resumes(self):
        with database(self.path) as conn:
            lessons.load_demo(conn)
        worker = Worker(self.path, os.environ['STOCKFISH'])
        worker.start()
        worker.thread.join(60)
        self.assertEqual(worker.state['status'], 'complete', worker.state)
        self.assertEqual(worker.state['processed'], 4)
        worker.start()
        worker.thread.join(30)
        self.assertEqual(worker.state['processed'], 0)
        with database(self.path) as conn:
            rows = conn.execute('SELECT * FROM analysis').fetchall()
            self.assertEqual(len(rows), 4)
            self.assertTrue(all('expected' in json.loads(row['results'])['screen_played'] for row in rows))


if __name__ == '__main__':
    unittest.main()
