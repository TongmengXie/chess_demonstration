import hashlib
import io
import json
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import chess
import chess.pgn

TABLES = ('games', 'decisions', 'rejections', 'analysis', 'items', 'attempts',
          'schedule', 'experiments', 'exposures', 'settings', 'downloads')
SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
 id INTEGER PRIMARY KEY, source TEXT, source_id TEXT, fingerprint TEXT UNIQUE,
 date TEXT, learner TEXT, white INTEGER, white_rating TEXT, black_rating TEXT,
 control TEXT, event TEXT, arena INTEGER, result TEXT, pgn TEXT, terminal TEXT,
 plies INTEGER, initial TEXT, moves TEXT, status TEXT, unaided INTEGER, UNIQUE(source,source_id));
CREATE TABLE IF NOT EXISTS decisions (
 id INTEGER PRIMARY KEY, game_id INTEGER REFERENCES games(id) ON DELETE CASCADE,
 ply INTEGER, fen TEXT, history TEXT, clocks TEXT, elapsed REAL, clock_flag TEXT,
 move TEXT, reply TEXT, eligible INTEGER, motif TEXT, rules TEXT, facts TEXT);
CREATE TABLE IF NOT EXISTS rejections (
 id INTEGER PRIMARY KEY, source TEXT, entry INTEGER, reason TEXT);
CREATE TABLE IF NOT EXISTS analysis (
 decision_id INTEGER REFERENCES decisions(id) ON DELETE CASCADE, engine_key TEXT,
 budgets TEXT, results TEXT, PRIMARY KEY(decision_id,engine_key));
CREATE TABLE IF NOT EXISTS items (
 id TEXT PRIMARY KEY, pool TEXT, family TEXT, source_game TEXT, fingerprint TEXT UNIQUE,
 initial TEXT, history TEXT, motif TEXT, facts TEXT);
CREATE TABLE IF NOT EXISTS attempts (
 id TEXT PRIMARY KEY, item_id TEXT, pool TEXT, started TEXT, committed TEXT,
 candidate TEXT, reply TEXT, confidence TEXT, recall TEXT, duration REAL, hints INTEGER,
 first INTEGER, outcome INTEGER, no_tactic INTEGER, medium TEXT, block TEXT,
 feedback TEXT, reply_correct INTEGER);
CREATE TABLE IF NOT EXISTS schedule (
 item_id TEXT, interval INTEGER, due TEXT, completed TEXT, PRIMARY KEY(item_id,interval));
CREATE TABLE IF NOT EXISTS experiments (
 id TEXT PRIMARY KEY, created TEXT, seed INTEGER, protocol TEXT, assignment TEXT);
CREATE TABLE IF NOT EXISTS exposures (
 id INTEGER PRIMARY KEY, experiment TEXT, item_id TEXT, condition TEXT,
 scheduled TEXT, actual TEXT, seconds REAL, exclusion TEXT);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS downloads (
 url TEXT PRIMARY KEY, fetched REAL, body BLOB);
"""


@contextmanager
def database(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute('PRAGMA foreign_keys=ON')
        conn.executescript(SCHEMA)
        if 'unaided' not in {row['name'] for row in conn.execute('PRAGMA table_info(games)')}:
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                if 'unaided' not in {row['name'] for row in conn.execute('PRAGMA table_info(games)')}:
                    conn.execute('ALTER TABLE games ADD COLUMN unaided INTEGER')
        with conn:
            yield conn
    finally:
        conn.close()


def dump(value):
    return json.dumps(value, separators=(',', ':'), sort_keys=True)


def board_at(initial, history):
    board = chess.Board(initial)
    for move in history:
        board.push_uci(move)
    return board


def clock_tags(comment):
    return {
        key: re.findall(r'\[%' + key + r'\s+([^\]]+)\]', comment)
        for key in ('clk', 'emt')
    }


def seconds(tags):
    if len(tags) != 1:
        return None
    match = re.fullmatch(r'(\d+):([0-5]\d):([0-5]\d(?:\.\d+)?)', tags[0])
    if not match:
        return None
    hours, minutes, value = map(float, match.groups())
    return hours * 3600 + minutes * 60 + value


def timed_decisions(game, nodes):
    control = re.fullmatch(r'(\d+)\+(\d+)', game.headers.get('TimeControl', ''))
    base, increment = map(int, control.groups()) if control else (None, None)
    last = {chess.WHITE: base, chess.BLACK: base} if game.board().fen() == chess.Board().fen() else {}
    first = {chess.WHITE, chess.BLACK}
    for node in nodes:
        color = not node.turn()
        tags = clock_tags(node.comment)
        current, elapsed = seconds(tags['clk']), seconds(tags['emt'])
        previous = last.get(color)
        flags = []
        if elapsed is not None:
            flags.append('reported_elapsed')
        elif control and previous is not None and current is not None:
            elapsed = previous + increment - current
            flags.append('estimated_first_move' if color in first else 'estimated')
            if elapsed < 0:
                elapsed = None
                flags.append('possible_reset_or_lag')
        else:
            flags.append('missing_or_unsupported_control')
        if any('.' not in tag for values in tags.values() for tag in values):
            flags.append('whole_second_precision')
        last[color] = current
        first.discard(color)
        yield tags, elapsed, ','.join(flags)


class PGNBuilder(chess.pgn.GameBuilder):
    def begin_game(self):
        super().begin_game()
        self.movetext_result = None

    def visit_result(self, result):
        self.movetext_result = result
        super().visit_result(result)

    def result(self):
        game = super().result()
        game.movetext_result = self.movetext_result
        return game

    def handle_error(self, error):
        self.game.errors.append(error)


def import_pgn(conn, pgn, learner, source='manual', metadata=None, unaided=False):
    from .motifs import RULES, detect

    if not learner.strip():
        raise ValueError('Enter the player name as written in the PGN.')
    stream = io.StringIO(pgn.lstrip('\ufeff'))
    summary = dict(imported=0, duplicates=0, rejected=0, games=[])
    entry = 0
    while True:
        start = stream.tell()
        game = chess.pgn.read_game(stream, Visitor=PGNBuilder)
        if game is None:
            break
        entry += 1
        raw = stream.getvalue()[start:stream.tell()].strip()
        headers = game.headers
        details = (metadata or {}).get(headers.get('Site'), {})
        names = [headers[key].strip().casefold() for key in ('White', 'Black')]
        matches = [index for index, name in enumerate(names) if name == learner.strip().casefold()]
        reason = None
        if game.errors or not game.board().is_valid():
            reason = 'Invalid PGN or starting board'
        elif (headers.get('Variant', 'Standard').casefold() not in ('standard', 'chess', 'normal')
              or game.board().chess960):
            reason = 'Unsupported variant'
        elif headers['Result'] not in ('1-0', '0-1', '1/2-1/2') or (
            game.movetext_result != headers['Result'] or not game.variations
            or 'abort' in headers.get('Termination', '').casefold()
        ):
            reason = 'Game is unfinished, aborted or has an inconsistent result'
        elif len(matches) != 1:
            reason = 'Player identity is unresolved'
        if reason:
            conn.execute('INSERT INTO rejections(source,entry,reason) VALUES (?,?,?)',
                         (source, entry, reason))
            summary['rejected'] += 1
            continue
        nodes = list(game.mainline())
        initial = game.board().fen(en_passant='fen')
        moves = [node.move.uci() for node in nodes]
        identity = dump([initial, moves, names, headers['Date']])
        if source == 'demo':
            identity = 'demo:' + identity
        fingerprint = hashlib.sha256(identity.encode()).hexdigest()
        final = game.end().board().outcome()
        site = headers.get('Site', '?')
        source_id = details.get('id')
        if not source_id and site.startswith(('https://www.chess.com/game/', 'https://lichess.org/')):
            source_id = site.split('#')[0].rstrip('/').split('/')[-1]
        event = headers['Event']
        arena = details.get('arena', 1 if 'arena' in event.casefold() else None)
        control = str(details.get('control') or headers.get('TimeControl', '?'))
        cursor = conn.execute(
            """INSERT OR IGNORE INTO games(source,source_id,fingerprint,date,learner,white,
                white_rating,black_rating,control,event,arena,result,pgn,terminal,plies,initial,moves,status,unaided)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (source, source_id, fingerprint, headers['Date'], learner.strip(), int(matches[0] == 0),
             headers.get('WhiteElo'), headers.get('BlackElo'), control, event, arena, headers['Result'],
             raw, final.termination.name if final else details.get('terminal') or headers.get('Termination'), len(nodes),
             initial, dump(moves), 'accepted', 1 if unaided else None))
        if not cursor.rowcount:
            summary['duplicates'] += 1
            continue
        game_id = cursor.lastrowid
        board = game.board()
        for index, (node, timing) in enumerate(zip(nodes, timed_decisions(game, nodes))):
            if board.turn == (matches[0] == 0):
                eligible = board.legal_moves.count() > 1 and not board.is_game_over()
                facts = detect(board) if eligible else None
                conn.execute(
                    """INSERT INTO decisions(game_id,ply,fen,history,clocks,elapsed,clock_flag,
                       move,reply,eligible,motif,rules,facts) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (game_id, index + 1, board.fen(en_passant='fen'), dump(moves[:index]), dump(timing[0]),
                     timing[1], timing[2], moves[index], moves[index + 1] if index + 1 < len(nodes) else None,
                     int(eligible), facts['motif'] if facts else None, RULES, dump(facts)))
            board.push(node.move)
        summary['imported'] += 1
        summary['games'].append(game_id)
    if entry == 0:
        raise ValueError('No games found in the PGN.')
    return summary
