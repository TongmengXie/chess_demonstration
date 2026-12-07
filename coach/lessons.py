import json
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

import chess

from .motifs import PREVENT, TAKE, detect, geometry_key, mate_moves
from .store import board_at, dump, import_pgn

DEMO = Path(__file__).resolve().parents[1] / 'fixtures' / 'demo.pgn'


def now():
    return datetime.now(timezone.utc)


def load_demo(conn):
    if conn.execute("SELECT id FROM games WHERE source='demo'").fetchone() is None:
        text = DEMO.read_text()
        import_pgn(conn, text, 'Learner', 'demo')
        import_pgn(conn, text.replace('Demo', 'Demo Black'), 'Demo Black', 'demo')
    samples = [
        ('companion', 'practice', 'different diagonal', '6k1/5ppp/3b4/8/8/7q/5PPP/5RK1 w - - 0 1'),
        ('contrast', 'practice', 'quiet opening', chess.STARTING_FEN),
        ('retention', 'assessment', 'back rank', 'r5k1/5ppp/8/8/8/8/5PPP/6K1 w - - 0 1'),
        ('quiet-test', 'assessment', 'quiet ending', '6k1/5pp1/8/8/8/8/5PPP/6K1 w - - 0 1'),
    ]
    for item_id, pool, family, fen in samples:
        board = chess.Board(fen)
        facts = detect(board)
        if facts is None:
            facts = dict(motif=None, acceptable=[m.uci() for m in board.legal_moves],
                         refutations={}, verified=True)
        if board.is_valid() and facts['verified']:
            conn.execute('INSERT OR IGNORE INTO items VALUES (?,?,?,?,?,?,?,?,?)',
                         (item_id, pool, family, 'synthetic:' + family, geometry_key(board),
                          fen, '[]', facts['motif'], dump(facts)))


def diagram(board, orientation=None):
    squares = list(chess.SQUARES)
    if orientation is None:
        orientation = board.turn
    ordered = []
    ranks = range(7, -1, -1) if orientation else range(8)
    files = range(8) if orientation else range(7, -1, -1)
    for rank in ranks:
        for file in files:
            square = squares[rank * 8 + file]
            piece = board.piece_at(square)
            ordered.append(dict(square=chess.square_name(square), piece=piece.symbol() if piece else '',
                                dark=(rank + file) % 2 == 0))
    return dict(squares=ordered, turn='White' if board.turn else 'Black',
                orientation='White' if orientation else 'Black',
                legal=[m.uci() for m in board.legal_moves])


def context(conn, item_id):
    if item_id.startswith('decision-'):
        row = conn.execute("""SELECT d.*,g.initial,g.source,g.white FROM decisions d JOIN games g
                            ON g.id=d.game_id WHERE d.id=?""", (item_id[9:],)).fetchone()
        if row:
            data = dict(row)
            data.update(id=item_id, pool='review', family=data['motif'])
            return data
    else:
        row = conn.execute('SELECT * FROM items WHERE id=?', (item_id,)).fetchone()
        if row:
            data = dict(row)
            facts = json.loads(row['facts'])
            if 'original_move' in facts:
                data.update(move=facts['original_move'], reply=facts['original_reply'])
            return data
    raise ValueError('Exercise is no longer available.')


def exercises(conn, demo=False):
    mode = '=' if demo else '!='
    rows = conn.execute(f"""SELECT d.*,g.source,g.white FROM decisions d JOIN games g ON g.id=d.game_id
                           WHERE g.source {mode} 'demo' AND d.motif IS NOT NULL
                           AND NOT EXISTS (SELECT 1 FROM exposures e WHERE e.item_id='trial-decision-' || d.id)
                           ORDER BY g.date DESC,d.ply DESC""").fetchall()
    result = []
    for row in rows:
        facts = json.loads(row['facts'])
        if facts['verified']:
            result.append(dict(id=f"decision-{row['id']}", color='White' if row['white'] else 'Black',
                               success=row['move'] in facts['acceptable'], motif=row['motif'],
                               game=row['game_id']))
    if demo:
        return sorted(result, key=lambda row: row['success'])
    ranking = {}
    for entry in result:
        totals = ranking.setdefault(entry['motif'], [0, 0])
        totals[0] += not entry['success']
        totals[1] += 1
    return sorted(result, key=lambda row: (row['success'],
                  -ranking[row['motif']][0] * (ranking[row['motif']][0] + 1)
                  / (ranking[row['motif']][1] + 2)))


def start(conn, item_id, *, block=None, medium='screen', assigned=None):
    data = context(conn, item_id)
    facts = json.loads(data['facts'])
    if facts is None or not facts['verified'] or not facts['acceptable']:
        raise ValueError('This exercise is awaiting verification.')
    if data['pool'] == 'assessment' and not block:
        raise ValueError('Open assessment items through a mixed block.')
    token = secrets.token_urlsafe(18)
    conn.execute("""INSERT INTO attempts(id,item_id,pool,started,hints,medium,block,feedback)
                    VALUES (?,?,?,?,0,?,?,?)""",
                 (token, item_id, data['pool'], None if block else now().isoformat(), medium, block, assigned))
    return view(conn, token)


def activate(conn, token):
    stamp = now().isoformat()
    conn.execute('UPDATE attempts SET started=coalesce(started,?) WHERE id=?', (stamp, token))
    attempt = get_attempt(conn, token)
    if attempt['block'] and ':' in attempt['block']:
        trial_id = attempt['block'].rsplit(':', 1)[0]
        conn.execute('UPDATE exposures SET actual=coalesce(actual,?) WHERE experiment=? AND item_id=?',
                     (stamp, trial_id, attempt['item_id']))


def get_attempt(conn, token):
    row = conn.execute('SELECT * FROM attempts WHERE id=?', (token,)).fetchone()
    if row is None:
        raise ValueError('This attempt has expired.')
    return row


def position(data):
    return board_at(data['initial'], json.loads(data['history']))


def view(conn, token):
    attempt = get_attempt(conn, token)
    data = context(conn, attempt['item_id'])
    board = position(data)
    history = json.loads(data['history'])
    return dict(token=token, board=diagram(board), context=[
        dict(diagram(board_at(data['initial'], history[:index]), board.turn), legal=[])
        for index in range(len(history))
    ] if data['pool'] == 'review' else [], pool=data['pool'],
        committed=bool(attempt['committed']))


def legal_move(board, value):
    try:
        move = board.parse_san(value.strip())
    except (ValueError, AttributeError):
        raise ValueError('Enter a legal move in SAN or use the board.') from None
    if not move or move not in board.legal_moves:
        raise ValueError('Enter a legal move in SAN or use the board.')
    return move


def choose(conn, token, value, *, no_tactic=None):
    activate(conn, token)
    attempt = get_attempt(conn, token)
    if attempt['committed'] or attempt['candidate']:
        raise ValueError('The first move has already been saved.')
    data = context(conn, attempt['item_id'])
    board = position(data)
    move = legal_move(board, value)
    conn.execute('UPDATE attempts SET candidate=?,no_tactic=? WHERE id=?',
                 (move.uci(), None if no_tactic is None else int(bool(no_tactic)), token))
    mover = board.turn
    board.push(move)
    if attempt['pool'] == 'assessment':
        commit(conn, token)
        return {'recorded': True}
    return dict(board=diagram(board, mover), candidate=move.uci(),
                terminal=board.is_game_over())


def names(board, moves):
    board = board.copy()
    line = []
    for uci in moves:
        if uci:
            move = board.parse_uci(uci)
            line.append(board.san(move))
            board.push(move)
    return dict(san=' '.join(line), moves=[uci for uci in moves if uci])


def feedback(conn, token):
    attempt = get_attempt(conn, token)
    if not attempt['committed']:
        raise ValueError('Save your move before opening feedback.')
    if attempt['pool'] == 'assessment' and attempt['block'] and conn.execute(
        'SELECT 1 FROM attempts WHERE block=? AND committed IS NULL', (attempt['block'],)
    ).fetchone():
        raise ValueError('Complete the mixed block before opening feedback.')
    data = context(conn, attempt['item_id'])
    facts = json.loads(data['facts'])
    board = position(data)
    candidate = attempt['candidate']
    punishes = facts['refutations'].get(candidate, [])
    played = data.get('move')
    branch_move = candidate if punishes else played
    refutations = facts['refutations'].get(branch_move, [])
    ref_board = board.copy()
    if refutations:
        ref_board.push_uci(branch_move)
    acceptable = sorted(board.san(board.parse_uci(uci)) for uci in facts['acceptable'])
    original = names(board, [played, data.get('reply')]) if played else None
    predicted = names(board, [candidate, attempt['reply']])
    strongest = names(board, [branch_move, refutations[0]]) if refutations else None
    if attempt['feedback'] == 'A':
        explanation = (f'Verified continuation: {strongest["san"]}. Replay the line.'
                       if strongest else 'Replay a verified acceptable move.')
    elif strongest and strongest['san'] == 'g4 Qh4#':
        explanation = ('The f-pawn cleared f2, and g4 cleared g3. Qh4# attacks e1 along '
                       'h4–g3–f2–e1. After my move, what checks does my opponent gain?')
    elif facts['motif'] == PREVENT:
        explanation = (f'{strongest["san"]} permits immediate checkmate. '
                       'After my move, what checks does my opponent gain?'
                       if strongest else 'This move prevents immediate mate. Which checks did you rule out?')
    elif facts['motif'] == TAKE:
        explanation = 'Look for a check that leaves no legal reply. Can the king move, block or capture?'
    elif facts['motif']:
        explanation = 'Check what the opponent can capture and count the exchanges on that square.'
    else:
        explanation = 'This board has no target tactic under the current rules. Make a normal improving move.'
    if attempt['feedback'] != 'A' and attempt['reply'] and punishes and not attempt['reply_correct']:
        explanation = f'You expected {predicted["san"].split()[-1]}. ' + explanation
    return dict(motif=facts['motif'], acceptable=acceptable, outcome=None if attempt['outcome'] is None else bool(attempt['outcome']),
                predicted=predicted, original=original, strongest=strongest, explanation=explanation,
                refutation=diagram(ref_board) if refutations and attempt['feedback'] != 'A' else None,
                replay=[diagram(board_at(data['initial'], json.loads(data['history']) + strongest['moves'][:i]), board.turn)
                        for i in range(len(strongest['moves']) + 1)] if strongest else [],
                reply_correct=attempt['reply_correct'], quiet=not facts['motif'])


def commit(conn, token, reply=None, confidence=None, recall=None):
    conn.execute('UPDATE attempts SET hints=hints WHERE id=?', (token,))
    attempt = get_attempt(conn, token)
    if attempt['committed']:
        return {'recorded': True} if attempt['pool'] == 'assessment' else feedback(conn, token)
    if not attempt['candidate']:
        raise ValueError('Play a candidate move first.')
    if attempt['pool'] != 'assessment' and confidence not in ('low', 'medium', 'high'):
        raise ValueError('Choose a confidence level.')
    data = context(conn, attempt['item_id'])
    board = position(data)
    board.push_uci(attempt['candidate'])
    reply = legal_move(board, reply).uci() if reply else None
    facts = json.loads(data['facts'])
    punishments = facts['refutations'].get(attempt['candidate'], [])
    reply_correct = int(reply in punishments) if reply and punishments else None
    first = not conn.execute("""SELECT 1 FROM attempts WHERE item_id=? AND committed IS NOT NULL
                              AND medium=?""", (attempt['item_id'], attempt['medium'])).fetchone()
    stamp = now()
    duration = (stamp - datetime.fromisoformat(attempt['started'])).total_seconds()
    success = int(attempt['candidate'] in facts['acceptable'])
    if facts.get('partial_denominator') and not success and not punishments:
        success = None
    conn.execute("""UPDATE attempts SET committed=?,reply=?,confidence=?,recall=?,duration=?,
                    first=?,outcome=?,reply_correct=? WHERE id=?""",
                 (stamp.isoformat(), reply, confidence, (recall or '')[:500], duration, int(first),
                  int(success), reply_correct, token))
    if attempt['pool'] == 'review' and first:
        for interval in (1, 3, 7, 14):
            conn.execute('INSERT OR IGNORE INTO schedule VALUES (?,?,?,NULL)',
                         (attempt['item_id'], interval, (stamp + timedelta(days=interval)).isoformat()))
    if attempt['block'] and ':' in attempt['block']:
        trial_id = attempt['block'].rsplit(':', 1)[0]
        conn.execute('UPDATE exposures SET actual=coalesce(actual,?),seconds=? WHERE experiment=? AND item_id=?',
                     (stamp.isoformat(), duration, trial_id, attempt['item_id']))
    due = conn.execute("""SELECT interval FROM schedule WHERE item_id=? AND completed IS NULL AND due<=?
                          ORDER BY interval LIMIT 1""", (attempt['item_id'], stamp.isoformat())).fetchone()
    if due:
        conn.execute('UPDATE schedule SET completed=? WHERE item_id=? AND interval=?',
                     (stamp.isoformat(), attempt['item_id'], due['interval']))
    return {'recorded': True} if attempt['pool'] == 'assessment' else feedback(conn, token)


def switch_sides(conn, token, value):
    attempt = get_attempt(conn, token)
    result = feedback(conn, token)
    if not result['refutation']:
        raise ValueError('This exercise has no side-switch branch.')
    data = context(conn, attempt['item_id'])
    board = position(data)
    branch = result['strongest']['moves'][0]
    board.push_uci(branch)
    move = legal_move(board, value)
    accepted = move.uci() in json.loads(data['facts'])['refutations'][branch]
    orientation = board.turn
    board.push(move)
    return dict(accepted=accepted, board=diagram(board, orientation), mate=board.is_checkmate())
