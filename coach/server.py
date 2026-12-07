import csv
import html
import io
import json
import logging
import random
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import lessons, study
from .sources import LIMIT, public_import
from .store import TABLES, board_at, database, import_pgn

STATIC = Path(__file__).with_name('static')
PIECES = dict(zip('KQRBNPkqrbnp', '♔♕♖♗♘♙♚♛♜♝♞♟'))


def export(conn, table=None):
    if table is None:
        return {name: [dict(row) for row in conn.execute(f'SELECT * FROM {name}')]
                for name in TABLES if name != 'downloads'}
    if table not in TABLES or table == 'downloads':
        raise ValueError('Unknown export table.')
    cursor = conn.execute(f'SELECT * FROM {table}')
    result = io.StringIO(newline='')
    writer = csv.writer(result)
    writer.writerow(field[0] for field in cursor.description)
    for row in cursor:
        writer.writerow(["'" + cell if isinstance(cell, str) and cell.lstrip().startswith(
            ('=', '+', '-', '@')) else cell for cell in row])
    return result.getvalue()


def items(conn, pool):
    return [dict(row) for row in conn.execute("""SELECT id,family,source_game FROM items WHERE pool=?
        AND NOT EXISTS (SELECT 1 FROM exposures e WHERE e.item_id=items.id)
        ORDER BY id""", (pool,))]


def mixed(conn, demo=False):
    prior = conn.execute('''SELECT a.block FROM attempts a JOIN items i ON a.item_id=i.id
        WHERE a.pool='assessment' AND a.block NOT LIKE '%:%' AND a.committed IS NULL
        AND (i.source_game LIKE 'synthetic:%')=? ORDER BY a.rowid DESC LIMIT 1''', (int(demo),)).fetchone()
    if prior:
        return [lessons.view(conn, row['id']) for row in conn.execute(
            'SELECT id FROM attempts WHERE block=? AND committed IS NULL ORDER BY rowid',
            (prior['block'],))]
    available = [row['id'] for row in items(conn, 'assessment') if
                 row['source_game'].startswith('synthetic:') == demo and not conn.execute(
        'SELECT 1 FROM attempts WHERE item_id=? AND started IS NOT NULL', (row['id'],)).fetchone()]
    if not available:
        raise ValueError('No unexposed assessment positions are available.')
    random.SystemRandom().shuffle(available)
    block = secrets.token_urlsafe(16)
    return [lessons.start(conn, item_id, block=block) for item_id in available[:6]]


def print_selection(conn, personal):
    if not personal:
        return [item for item in ('companion', 'contrast') if conn.execute(
            'SELECT 1 FROM items WHERE id=?', (item,)).fetchone()]
    candidates = [row for row in items(conn, 'practice') if not row['source_game'].startswith('synthetic:')]
    return [row['id'] for row in candidates[:2]]


def print_page(conn, key, personal=False):
    visible_items = print_selection(conn, personal)
    parts = ['<!doctype html><html lang="en"><meta charset="utf-8"><title>Boardroom · Printed session</title>',
             '<link rel="stylesheet" href="/print.css"><main>',
             '<h1>' + ('Answer key' if key else 'Physical-board session') + '</h1>',
             '<p>' + ('Imported practice' if personal else 'Synthetic practice') + ' · Boardroom</p>']
    if not visible_items:
        parts.append('<p>Import verified practice positions to print a set of cards.</p>')
    for number, item_id in enumerate(visible_items, 1):
        data = lessons.context(conn, item_id)
        board = lessons.position(data)
        parts.append(f'<section><h2>Card {number}</h2>')
        if key:
            facts = json.loads(data['facts'])
            moves = ', '.join(sorted(board.san(board.parse_uci(uci)) for uci in facts['acceptable']))
            parts.append('<p>' + html.escape(facts['motif'] or 'Quiet position') + '</p>')
            parts.append('<p>Acceptable under the card rule · ' + html.escape(moves) + '</p>')
            for move, replies in facts['refutations'].items():
                line = lessons.names(board, [move, replies[0]])['san']
                parts.append('<p>' + html.escape(line) + '</p>')
        else:
            diagram = lessons.diagram(board)
            parts.append('<p>' + diagram['turn'] + ' to move</p><div class="diagram">')
            for cell in diagram['squares']:
                shade = 'dark' if cell['dark'] else ''
                parts.append(f'<span class="{shade}"><small>{cell["square"]}</small>{PIECES.get(cell["piece"], "")}</span>')
            parts.append('</div><p>My move ____________________ Expected reply ____________________</p>')
        parts.append('</section>')
    parts.append('</main></html>')
    return ''.join(parts)


class Server(ThreadingHTTPServer):
    def __init__(self, address, path, worker):
        self.path = path
        self.worker = worker
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def send_body(self, body, content_type='application/json', status=200, download=None):
        data = json.dumps(body).encode() if content_type == 'application/json' else (
            body.encode() if isinstance(body, str) else body)
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        if download:
            self.send_header('Content-Disposition', f'attachment; filename="{download}"')
        self.end_headers()
        self.wfile.write(data)

    def verify_host(self):
        return self.headers.get('Host', '').split(':')[0] in ('localhost', '127.0.0.1')

    def do_GET(self):
        if not self.verify_host():
            self.send_body({'error': 'Use the local app address.'}, status=403)
            return
        url = urlsplit(self.path)
        static = {'/': ('index.html', 'text/html'), '/app.css': ('app.css', 'text/css'),
                  '/print.css': ('print.css', 'text/css'), '/app.js': ('app.js', 'text/javascript')}
        if url.path in static:
            name, content_type = static[url.path]
            self.send_body((STATIC / name).read_bytes(), content_type + '; charset=utf-8')
            return
        try:
            with database(self.server.path) as conn:
                if url.path == '/api/home':
                    payload = dict(demo=lessons.exercises(conn, True), personal=lessons.exercises(conn),
                                   profile=study.dashboard(conn), practice=items(conn, 'practice'),
                                   worker=self.server.worker.state, physical_cards=print_selection(conn, True),
                                   trials=[row['id'] for row in conn.execute('SELECT id FROM experiments')])
                elif url.path == '/api/history':
                    payload = [dict(row) for row in conn.execute(
                        "SELECT id,date,learner,white,control,source,result,plies,unaided FROM games "
                        "WHERE source!='demo' ORDER BY date DESC,id DESC LIMIT 100")]
                elif url.path == '/api/replay':
                    game_id = int(parse_qs(url.query).get('id', ['0'])[0])
                    game = conn.execute("SELECT * FROM games WHERE id=? AND source!='demo'", (game_id,)).fetchone()
                    if game is None:
                        raise ValueError('Completed game is unavailable.')
                    moves = json.loads(game['moves'])
                    initial = board_at(game['initial'], [])
                    snapshots = [dict(lessons.diagram(initial, bool(game['white'])), legal=[])]
                    san = []
                    for move in moves:
                        san.append(initial.san(initial.parse_uci(move)))
                        initial.push_uci(move)
                        snapshots.append(dict(lessons.diagram(initial, bool(game['white'])), legal=[]))
                    payload = dict(snapshots=snapshots, moves=san, result=game['result'])
                elif url.path == '/api/report':
                    payload = study.report(conn)
                elif url.path == '/api/export.json':
                    return self.send_body(export(conn), download='boardroom.json')
                elif url.path == '/api/export.csv':
                    table = parse_qs(url.query).get('table', ['decisions'])[0]
                    return self.send_body(export(conn, table), 'text/csv; charset=utf-8',
                                          download=f'{table}.csv')
                elif url.path in ('/cards', '/key'):
                    personal = parse_qs(url.query).get('profile') == ['personal']
                    return self.send_body(print_page(conn, url.path == '/key', personal),
                                          'text/html; charset=utf-8')
                else:
                    return self.send_body({'error': 'Page not found.'}, status=404)
            self.send_body(payload)
        except ValueError as error:
            self.send_body({'error': str(error)}, status=400)

    def do_POST(self):
        if not self.verify_host() or self.headers.get('Origin', 'http://' + self.headers['Host']) != (
            'http://' + self.headers['Host']
        ) or self.headers.get_content_type() != 'application/json':
            return self.send_body({'error': 'Use the local browser app.'}, status=403)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= LIMIT:
                raise ValueError('The request must be smaller than 16 MiB.')
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError('Send a JSON object.')
            with database(self.server.path) as conn:
                payload = self.action(conn, urlsplit(self.path).path, body)
            self.send_body(payload)
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            self.send_body({'error': str(error)}, status=400)
        except Exception:
            logging.exception('Local request failed')
            self.send_body({'error': 'The local operation could not complete.'}, status=500)

    def action(self, conn, path, body):
        if path == '/api/import':
            source = body.get('source', 'manual')
            if source in ('manual', 'otb'):
                return import_pgn(conn, body['pgn'], body['player'], source, unaided=bool(body.get('unaided')))
            return public_import(conn, source, body['player'], unaided=bool(body.get('unaided')))
        if path == '/api/unaided':
            update = conn.execute("UPDATE games SET unaided=? WHERE id=? AND source!='demo'",
                                  (int(bool(body['confirmed'])), body['game']))
            if not update.rowcount:
                raise ValueError('Completed game is unavailable.')
            return {'updated': True}
        if path == '/api/analyse':
            self.server.worker.start()
            return self.server.worker.state
        if path == '/api/start':
            item = body['item']
            if conn.execute('SELECT 1 FROM exposures WHERE item_id IN (?,?)', (item, 'trial-' + item)).fetchone():
                raise ValueError('Open this item through its assigned trial.')
            return lessons.start(conn, item, medium='physical' if body.get('physical') else 'screen')
        if path == '/api/mixed':
            return mixed(conn, bool(body.get('demo')))
        if path == '/api/trial':
            return study.trial_start(conn, body['id'], body['phase'])
        if path == '/api/activate':
            lessons.activate(conn, body['token'])
            return {'active': True}
        if path == '/api/move':
            return lessons.choose(conn, body['token'], body['move'], no_tactic=body.get('no_tactic'))
        if path == '/api/predict':
            attempt = lessons.get_attempt(conn, body['token'])
            if not attempt['candidate'] or attempt['committed']:
                raise ValueError('Choose a move before predicting the reply.')
            data = lessons.context(conn, attempt['item_id'])
            board = lessons.position(data)
            board.push_uci(attempt['candidate'])
            return {'reply': lessons.legal_move(board, body['reply']).uci()}
        if path == '/api/commit':
            return lessons.commit(conn, body['token'], body.get('reply'), body.get('confidence'),
                                  body.get('recall'))
        if path == '/api/feedback':
            return lessons.feedback(conn, body['token'])
        if path == '/api/deep':
            attempt = lessons.get_attempt(conn, body['token'])
            lessons.feedback(conn, attempt['id'])
            data = lessons.context(conn, attempt['item_id'])
            if data['pool'] != 'review':
                raise ValueError('No cached engine line is available for this position.')
            row = conn.execute('SELECT results FROM analysis WHERE decision_id=? ORDER BY rowid DESC LIMIT 1',
                               (int(attempt['item_id'].split('-')[-1]),)).fetchone()
            if row is None:
                raise ValueError('Run Stockfish from Progress to cache an engine line.')
            result = json.loads(row['results'])
            return lessons.names(lessons.position(data), (result.get('confirm') or result['screen'])[0]['pv'])
        if path == '/api/switch':
            return lessons.switch_sides(conn, body['token'], body['move'])
        if path == '/api/hint':
            row = lessons.get_attempt(conn, body['token'])
            if row['pool'] == 'assessment' or row['committed']:
                raise ValueError('Hints are available during practice.')
            conn.execute('UPDATE attempts SET hints=hints+1 WHERE id=?', (row['id'],))
            return {'hint': 'Check forcing replies. What checks, captures or threats would your move allow?'}
        if path == '/api/freeze':
            return study.freeze_control(conn, body['source'], body['control'])
        if path == '/api/delete':
            if body.get('confirm') != 'DELETE' or self.server.worker.state['status'] == 'running':
                raise ValueError('Confirm DELETE when analysis is idle.')
            conn.execute('PRAGMA secure_delete=ON')
            for table in reversed(TABLES):
                conn.execute(f'DELETE FROM {table}')
            lessons.load_demo(conn)
            return {'deleted': True}
        raise ValueError('Unknown operation.')
