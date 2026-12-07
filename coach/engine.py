import hashlib
import json
import re
import threading
import time
from pathlib import Path

import chess.engine

from .motifs import LOOSE
from .store import board_at, database, dump

SCREEN = 20_000
CONFIRM = 200_000
OPTIONS = {'Threads': 1, 'Hash': 32, 'UCI_ShowWDL': True}


def open_engine(path):
    engine = chess.engine.SimpleEngine.popen_uci(path, timeout=30)
    if not re.fullmatch(r'Stockfish 17\.1', engine.id.get('name', '')):
        engine.quit()
        raise ValueError('Configure the pinned Stockfish 17.1 executable.')
    engine.configure(OPTIONS)
    return engine


def search(engine, board, nodes, roots=None, count=1):
    rows = engine.analyse(board, chess.engine.Limit(nodes=nodes), multipv=count,
                          root_moves=[board.parse_uci(uci) for uci in roots] if roots else None,
                          game=object())
    results = []
    for row in rows:
        score = row['score'].pov(board.turn)
        if 'wdl' not in row:
            raise ValueError('Stockfish returned no WDL estimate.')
        wdl = row['wdl'].pov(board.turn)
        pv = row.get('pv', [])
        check = board.copy()
        for move in pv:
            if move not in check.legal_moves:
                raise ValueError('Stockfish returned an illegal principal variation.')
            check.push(move)
        if pv:
            results.append(dict(move=pv[0].uci(), pv=[move.uci() for move in pv],
                                cp=score.score(), mate=score.mate(), wdl=list(wdl),
                                expected=wdl.expectation(), nodes=row.get('nodes')))
    if not results:
        raise ValueError('Stockfish returned no legal principal variation.')
    return results


def gap(best, played):
    return best['expected'] - played['expected']


def analyse(engine, board, row):
    quick = search(engine, board, SCREEN, count=3)
    played = next((entry for entry in quick if entry['move'] == row['move']), None)
    if played is None:
        played = search(engine, board, SCREEN, [row['move']])[0]
    facts = json.loads(row['facts'])
    result = dict(screen=quick, screen_played=played, stable=None)
    if not facts and gap(quick[0], played) < .16:
        return result, None
    deep = search(engine, board, CONFIRM, count=3)
    played_deep = search(engine, board, CONFIRM, [row['move']])[0]
    loss = gap(deep[0], played_deep)
    result.update(confirm=deep, confirm_played=played_deep, loss=loss,
                  stable=abs(loss - gap(quick[0], played)) <= .15)
    if not facts or facts['motif'] != LOOSE:
        return result, None
    plausible = set(facts['acceptable'])
    safe = [root['move'] for root in deep if root['move'] in plausible and gap(deep[0], root) <= .10]
    proven = {}
    checks = {}
    for move, captures in facts['refutations'].items():
        fast = search(engine, board, SCREEN, [move])[0]
        if gap(quick[0], fast) < .15:
            continue
        deep_move = search(engine, board, CONFIRM, [move])[0]
        checks[move] = deep_move
        if (gap(deep[0], deep_move) >= .20
                and abs(gap(deep[0], deep_move) - gap(quick[0], fast)) <= .15
                and len(deep_move['pv']) > 1 and deep_move['pv'][1] in captures):
            proven[move] = [deep_move['pv'][1]]
    result['exchange_checks'] = checks
    if not result['stable'] or not safe or not proven or row['move'] not in set(safe) | proven.keys():
        return result, None
    facts.update(acceptable=safe, refutations=proven, verified=True,
                 severity=loss, partial_denominator=True)
    return result, facts


class Worker:
    def __init__(self, path, executable):
        self.path = path
        self.executable = executable
        self.state = {'status': 'ready' if executable else 'Stockfish 17.1 is optional for the demo'}
        self.lock = threading.Lock()
        self.thread = None

    def start(self):
        with self.lock:
            if not self.executable:
                raise ValueError('Set STOCKFISH to the path of Stockfish 17.1 and relaunch.')
            if self.thread and self.thread.is_alive():
                return
            self.state = {'status': 'running', 'processed': 0}
            self.thread = threading.Thread(target=self.run, daemon=True)
            self.thread.start()

    def run(self):
        started = time.monotonic()
        try:
            with open_engine(self.executable) as engine:
                identity = dict(uci=engine.id, executable_sha256=hashlib.sha256(
                    Path(self.executable).read_bytes()).hexdigest(), options=OPTIONS,
                    network={name: option.default for name, option in engine.options.items()
                             if name.startswith('EvalFile')},
                    chess=chess.__version__, policy='coach-2-stockfish17.1-native-wdl')
                key = dump(identity)
                with database(self.path) as conn:
                    records = conn.execute("""SELECT d.*,g.initial FROM decisions d JOIN games g ON g.id=d.game_id
                                            WHERE d.eligible=1 AND NOT EXISTS (
                                            SELECT 1 FROM analysis a WHERE a.decision_id=d.id AND a.engine_key=?)
                                            ORDER BY d.id""", (key,)).fetchall()
                for row in records:
                    board = board_at(row['initial'], json.loads(row['history']))
                    result, facts = analyse(engine, board, row)
                    with database(self.path) as conn:
                        if conn.execute('SELECT 1 FROM decisions WHERE id=? AND fen=? AND move=?',
                                        (row['id'], row['fen'], row['move'])).fetchone():
                            conn.execute('INSERT OR REPLACE INTO analysis VALUES (?,?,?,?)',
                                         (row['id'], key, dump([SCREEN, CONFIRM]), dump(result)))
                            if facts:
                                conn.execute('UPDATE decisions SET facts=? WHERE id=?',
                                             (dump(facts), row['id']))
                    self.state = {'status': 'running', 'processed': self.state['processed'] + 1,
                                  'total': len(records)}
            self.state = dict(self.state, status='complete', seconds=round(time.monotonic() - started, 2))
        except (OSError, ValueError, chess.engine.EngineError, TimeoutError) as error:
            self.state = dict(self.state, status=str(error))
