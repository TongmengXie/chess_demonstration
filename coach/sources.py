import csv
import hashlib
import io
import itertools
import json
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import chess

from .motifs import detect, geometry_key, near_identity
from .store import board_at, dump, import_pgn

LIMIT = 16 * 1024 * 1024


def fetch(conn, url, accept='application/json'):
    cached = conn.execute('SELECT fetched,body FROM downloads WHERE url=?', (url,)).fetchone()
    if cached and time.time() - cached['fetched'] < 86_400:
        return cached['body']
    request = Request(url, headers={'User-Agent': 'LocalChessCoach/1.0 (manual public game import)',
                                   'Accept': accept})
    for retry in range(3):
        try:
            with urlopen(request, timeout=20) as response:
                data = response.read(LIMIT + 1)
            if len(data) > LIMIT:
                raise ValueError('Archive exceeds 16 MiB. Import a smaller PGN.')
            conn.execute('INSERT OR REPLACE INTO downloads VALUES (?,?,?)', (url, time.time(), data))
            return data
        except HTTPError as error:
            if error.code == 429 and retry < 2:
                retry_after = error.headers.get('Retry-After', '5')
                try:
                    wait = float(retry_after)
                except ValueError:
                    try:
                        wait = (parsedate_to_datetime(retry_after) - datetime.now(timezone.utc)).total_seconds()
                    except (ValueError, TypeError):
                        wait = 5
                if wait <= 20:
                    time.sleep(max(wait, 2 ** retry))
                    continue
            raise ValueError(f'Public archive HTTP {error.code}. A local PGN can be imported instead.') from None
        except (OSError, URLError):
            raise ValueError('Public archive unavailable. A local PGN can be imported instead.') from None


def public_import(conn, source, username, unaided=False):
    username = username.strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,35}', username):
        raise ValueError('Enter a valid public username.')
    if source == 'lichess':
        url = f'https://lichess.org/api/games/user/{username}?max=200&finished=true&ongoing=false&clocks=true&perfType=rapid%2Cblitz%2Cbullet%2Cclassical%2Ccorrespondence%2CultraBullet'
        return import_pgn(conn, fetch(conn, url, 'application/x-chess-pgn').decode('utf-8-sig'),
                          username, source, unaided=unaided)
    if source != 'chesscom':
        raise ValueError('Choose a supported source.')
    base = f'https://api.chess.com/pub/player/{username.lower()}/games'
    archives = json.loads(fetch(conn, base + '/archives'))['archives']
    selected = [url for url in archives[-6:] if re.fullmatch(re.escape(base) + r'/\d{4}/\d{2}', url)]
    pgn, metadata = [], {}
    for url in reversed(selected):
        for game in reversed(json.loads(fetch(conn, url))['games']):
            if game.get('rules') != 'chess' or not game.get('pgn'):
                continue
            site = game.get('url', '?')
            pgn.append(game['pgn'])
            results = [game.get(color, {}).get('result') for color in ('white', 'black')]
            metadata[site] = dict(id=game.get('uuid') or site.rsplit('/', 1)[-1],
                                  control=game.get('time_control'),
                                  terminal='timeout' if 'timeout' in results else None,
                                  arena=1 if '/arena/' in (game.get('tournament') or '') else None)
            if len(pgn) >= 200:
                break
        if len(pgn) >= 200:
            break
    if not pgn:
        raise ValueError('No completed standard games found in the selected public archives.')
    return import_pgn(conn, '\n\n'.join(pgn), username, source, metadata, unaided=unaided)


def opposite_boards(conn, pool):
    by_material = {}
    for item in conn.execute('SELECT initial,history FROM items WHERE pool<>?', (pool,)):
        board = board_at(item['initial'], json.loads(item['history']))
        key = material_key(board)
        by_material.setdefault(key, []).append(board)
    return by_material


def material_key(board):
    return tuple(sorted(chess.popcount(board.pieces_mask(piece, color))
                        for piece in chess.PIECE_TYPES for color in (chess.WHITE, chess.BLACK)))


def near_opposite(board, reference):
    return any(near_identity(board, other) for other in reference.get(material_key(board), []))


def puzzle_import(conn, handle, pool, limit=10_000):
    if pool not in ('practice', 'assessment'):
        raise ValueError('Choose practice or assessment.')
    accepted = skipped = 0
    reference = opposite_boards(conn, pool)
    for row in itertools.islice(csv.DictReader(handle), limit):
        try:
            fen = row['FEN']
            moves = row['Moves'].split()
            if len(moves) < 2:
                raise ValueError()
            board = chess.Board(fen)
            if not board.is_valid():
                raise ValueError()
            for uci in moves:
                board.push_uci(uci)
            board = chess.Board(fen)
            board.push_uci(moves[0])
            facts = detect(board)
            source_game = row['GameUrl'].split('#')[0].split('/')[3]
            family = geometry_key(board)
            opposing = conn.execute('SELECT 1 FROM items WHERE source_game=? AND pool<>?',
                                     (source_game, pool)).fetchone()
            if (opposing or not facts or not facts['verified']
                    or moves[1] not in facts['acceptable'] or near_opposite(board, reference)):
                raise ValueError()
            key = 'lichess-' + hashlib.sha256(row['PuzzleId'].encode()).hexdigest()[:16]
            cursor = conn.execute('INSERT OR IGNORE INTO items VALUES (?,?,?,?,?,?,?,?,?)',
                                  (key, pool, family, source_game, family, fen, dump(moves[:1]),
                                   facts['motif'], dump(facts)))
            accepted += cursor.rowcount
            skipped += not cursor.rowcount
        except (ValueError, IndexError, KeyError, AttributeError):
            skipped += 1
    return dict(imported=accepted, skipped=skipped)


def quiet_import(conn, handle, engine, pool, limit=24):
    """Use separate finished games, reject recognizable hazards, verify quiet choices."""
    import chess.pgn

    from .engine import CONFIRM, SCREEN, search
    from .store import PGNBuilder

    if pool not in ('practice', 'assessment'):
        raise ValueError('Choose practice or assessment.')
    imported = considered = 0
    reference = opposite_boards(conn, pool)
    personal = conn.execute('SELECT pgn FROM games').fetchall()
    personal_ids = set()
    for own in personal:
        game = chess.pgn.read_game(io.StringIO(own['pgn']))
        if game:
            personal_ids.add(game_key(game))
    for _ in range(limit):
        game = chess.pgn.read_game(handle, Visitor=PGNBuilder)
        if game is None:
            break
        if game.errors or game.headers.get('Result') not in ('1-0','0-1','1/2-1/2') or (
            game.movetext_result != game.headers['Result'] or not game.board().is_valid()
        ):
            continue
        game_id = game_key(game)
        if game_id in personal_ids or conn.execute('SELECT 1 FROM items WHERE source_game=?',
                                                   (game_id,)).fetchone():
            continue
        history = [move.uci() for move in game.mainline_moves()]
        initial = game.board().fen(en_passant='fen')
        for index in range(12, min(len(history), 60), 6):
            board = board_at(initial, history[:index])
            if board.is_check() or board.is_game_over() or board.legal_moves.count() < 4 or (
                detect(board) is not None
            ):
                continue
            if len(list(board.generate_legal_captures())) > 2:
                continue
            key = geometry_key(board)
            if (near_opposite(board, reference)
                    or conn.execute('SELECT 1 FROM items WHERE fingerprint=?', (key,)).fetchone()):
                continue
            considered += 1
            quick = search(engine, board, SCREEN, count=4)
            deep = search(engine, board, CONFIRM, count=4)
            if deep[0]['mate'] is not None or not .1 <= deep[0]['expected'] <= .9:
                continue
            acceptable = [line['move'] for line in deep if deep[0]['expected'] - line['expected'] <= .1
                          and line['mate'] is None]
            if len(acceptable) < 3 or quick[0]['move'] not in acceptable:
                continue
            facts = dict(motif=None, acceptable=acceptable, verified=True, refutations={},
                         engine=dict(quick=quick, confirmed=deep, settings='Stockfish 17.1, 200000 nodes'))
            cursor = conn.execute('INSERT OR IGNORE INTO items VALUES (?,?,?,?,?,?,?,?,?)',
                                  ('quiet-' + key[:16], pool, key, game_id, key, initial,
                                   dump(history[:index]), None, dump(facts)))
            imported += cursor.rowcount
            break
    return dict(imported=imported, considered=considered)


def game_key(game):
    site = game.headers.get('Site', '')
    if site.startswith(('https://www.chess.com/game/', 'https://lichess.org/')):
        return site.split('#')[0].split('/')[3] if 'lichess.org/' in site else site.split('#')[0].split('/')[-1]
    return hashlib.sha256(dump([game.board().fen(), [move.uci() for move in game.mainline_moves()]]).encode()).hexdigest()
