import itertools
import json
import random
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from statistics import mean, median

from .lessons import context, now, position, start
from .motifs import LOOSE, PREVENT, TAKE, geometry_key
from .store import dump

PROTOCOL = 'pilot-v1'


def controls(conn):
    groups = []
    for row in conn.execute("""SELECT source,control,COUNT(*) AS games,
        SUM(CASE WHEN lower(coalesce(terminal,'')) LIKE '%time%' OR lower(coalesce(terminal,'')) LIKE '%flag%' THEN 1 ELSE 0 END) AS timeouts
        FROM games WHERE source!='demo' GROUP BY source,control ORDER BY games DESC,source,control"""):
        item = dict(row)
        try:
            base, increment = map(int, row['control'].split('+'))
            effective = base + 40 * increment
            item['speed'] = ('30-second' if (base, increment) == (30, 0) else
                             'bullet' if effective < 180 else 'blitz' if effective < 600 else
                             'rapid' if effective < 1800 else 'classical')
        except ValueError:
            item['speed'] = 'unknown'
        if row['source'] == 'otb':
            item['speed'] = 'over the board'
        groups.append(item)
    return groups


def dashboard(conn):
    groups = controls(conn)
    personal_count = sum(group['games'] for group in groups)
    clock = conn.execute("""SELECT COUNT(*) AS decisions, COUNT(d.elapsed) AS known,
                            SUM(d.elapsed) AS seconds FROM decisions d JOIN games g ON g.id=d.game_id
                            WHERE g.source!='demo'""").fetchone()
    counts = {}
    for group in groups:
        rows = conn.execute("""SELECT d.* FROM decisions d JOIN games g ON g.id=d.game_id
                            WHERE g.source=? AND g.control=?""", (group['source'], group['control']))
        skills = {motif: {'opportunities': 0, 'errors': 0, 'unverified': 0} for motif in (PREVENT, TAKE, LOOSE)}
        for row in rows:
            if row['motif'] is None:
                continue
            facts = json.loads(row['facts'])
            count = skills[row['motif']]
            if facts['verified']:
                count['opportunities'] += 1
                count['errors'] += row['move'] not in facts['acceptable']
            else:
                count['unverified'] += 1
        counts[group['source'] + ' ' + group['control']] = skills
    chosen = conn.execute("SELECT value FROM settings WHERE key='evaluation_group'").fetchone()
    suggested = next((group for group in groups if group['source'] == 'chesscom' and group['control'] == '600+0'),
                     next((group for group in groups if group['speed'] == 'rapid' and group['games'] >= 20), None))
    due = [dict(row) for row in conn.execute("""SELECT item_id,interval,due FROM schedule WHERE completed IS NULL
                                             ORDER BY due LIMIT 20""")]
    ranking = []
    if suggested or chosen:
        evaluation = json.loads(chosen[0]) if chosen else suggested
        if sum(g['games'] for g in groups if g['source'] == evaluation['source']
               and g['control'] == evaluation['control']) >= 20:
            ranking = rank_skills(conn, evaluation)
    return dict(groups=groups, games=personal_count, clocks=dict(clock), skills=counts,
                fixed_control=json.loads(chosen[0]) if chosen else None, suggested=suggested, due=due,
                rankings=ranking,
                rejections=[dict(row) for row in conn.execute('SELECT * FROM rejections ORDER BY id DESC LIMIT 20')])


def rank_skills(conn, evaluation):
    counts = defaultdict(lambda: {'opportunities': 0, 'errors': 0, 'losses': []})
    settings = (evaluation['source'], evaluation['control'])
    rows = conn.execute('''SELECT d.*,g.date,(SELECT results FROM analysis a WHERE a.decision_id=d.id
        ORDER BY a.rowid DESC LIMIT 1) AS analysis FROM decisions d JOIN games g ON g.id=d.game_id
        WHERE g.source=? AND g.control=? AND d.motif IN (?,?)''', (*settings, PREVENT, TAKE))
    for row in rows:
        try:
            date = datetime.strptime(row['date'], '%Y.%m.%d').date()
        except ValueError:
            continue
        if not 0 <= (now().date() - date).days <= 56:
            continue
        facts = json.loads(row['facts'])
        entry = counts[row['motif']]
        entry['opportunities'] += 1
        if row['move'] not in facts['acceptable']:
            entry['errors'] += 1
            computed = json.loads(row['analysis'] or '{}')
            if computed.get('stable') is True and computed.get('loss') is not None:
                entry['losses'].append(max(0, computed['loss']))
    results = []
    for motif, entry in counts.items():
        opportunities, errors = entry['opportunities'], entry['errors']
        if errors < 2 or not entry['losses']:
            continue
        score = (errors + 1) / (opportunities + 2) * (opportunities / 8) * median(entry['losses'])
        results.append(dict(motif=motif, errors=errors, opportunities=opportunities, priority=score))
    return sorted(results, key=lambda row: -row['priority'])


def freeze_control(conn, source, control):
    profile = dashboard(conn)
    if profile['fixed_control']:
        raise ValueError('The evaluation pool is already frozen.')
    match = next((g for g in profile['groups'] if g['source'] == source and g['control'] == control
                  and g['speed'] == 'rapid'), None)
    if match is None:
        raise ValueError('Choose an imported rapid control.')
    data = dict(source=source, control=control, frozen=now().isoformat())
    conn.execute("INSERT INTO settings VALUES ('evaluation_group',?)", (dump(data),))
    return data


def add_personal_item(conn, item_id, family):
    data = context(conn, item_id)
    facts = json.loads(data['facts'])
    if data['source'] == 'demo' or not facts or not facts['verified'] or (
        data['move'] in facts['acceptable']
    ):
        raise ValueError('Trial review items must be verified errors from personal completed games.')
    key = geometry_key(position(data))
    alias = 'trial-' + item_id
    facts.update(original_move=data['move'], original_reply=data['reply'])
    conn.execute('INSERT OR IGNORE INTO items VALUES (?,?,?,?,?,?,?,?,?)',
                 (alias, 'practice', family, f'personal-{data["game_id"]}', key, data['initial'],
                  data['history'], data['motif'], dump(facts)))
    return alias


def freeze_trial(conn, manifest, seed, trial_id):
    """Freeze paired families and completely reserved item pools."""
    if not manifest['pairs']:
        raise ValueError('Provide at least one pair of distinct families.')
    rng = random.Random(seed)
    used, families, source_games = set(), set(), set()
    assignment = []
    start_date = datetime.fromisoformat(manifest['training_start']).replace(tzinfo=timezone.utc)
    for pair in manifest['pairs']:
        if len(pair) != 2:
            raise ValueError('Each matched pair must contain two families.')
        arms = ['A', 'B']
        rng.shuffle(arms)
        for family, arm in zip(pair, arms):
            if family['family'] in families:
                raise ValueError('Families must be unique.')
            families.add(family['family'])
            scheduled = {}
            for group in ('practice', 'day7', 'day14'):
                pool = 'practice' if group == 'practice' else 'assessment'
                items = [add_personal_item(conn, item, family['family'])
                         if group == 'practice' and item.startswith('decision-') else item
                         for item in family[group]]
                if not items:
                    raise ValueError('Each family needs practice, day-7 and day-14 items.')
                for item in items:
                    row = conn.execute('SELECT * FROM items WHERE id=? AND pool=?', (item, pool)).fetchone()
                    if not row or item in used or row['source_game'] in source_games:
                        raise ValueError('Use distinct items from distinct source games in the matching pool.')
                    original = item.removeprefix('trial-')
                    if conn.execute('SELECT 1 FROM attempts WHERE item_id IN (?,?)', (item, original)).fetchone():
                        raise ValueError('Use only unexposed items.')
                    used.add(item)
                    source_games.add(row['source_game'])
                scheduled[group] = items
            assignment.append(dict(family=family['family'], condition=arm, pair=len(assignment) // 2,
                                   budget_seconds=240, **scheduled))
        if any(len(assignment[-1][group]) != len(assignment[-2][group])
               for group in ('practice', 'day7', 'day14')):
            raise ValueError('Match the item counts between conditions.')
    for quiet in manifest.get('quiet', []):
        row = conn.execute("SELECT * FROM items WHERE id=? AND pool='assessment' AND motif IS NULL",
                           (quiet,)).fetchone()
        if not row or quiet in used or row['source_game'] in source_games or conn.execute(
            'SELECT 1 FROM attempts WHERE item_id=?', (quiet,)
        ).fetchone():
            raise ValueError('Quiet controls must be unexposed and from distinct games.')
        used.add(quiet)
        source_games.add(row['source_game'])
    snapshot = dict(schedule=assignment, manifest=manifest, rules='board-v1')
    conn.execute('INSERT INTO experiments VALUES (?,?,?,?,?)',
                 (trial_id, now().isoformat(), seed, PROTOCOL, dump(snapshot)))
    for family in assignment:
        for group, days in (('practice', 0), ('day7', 49), ('day14', 56)):
            for item in family[group]:
                conn.execute("""INSERT INTO exposures(experiment,item_id,condition,scheduled)
                                VALUES (?,?,?,?)""",
                             (trial_id, item, family['condition'], (start_date + timedelta(days=days)).isoformat()))
    for index, quiet in enumerate(manifest.get('quiet', [])):
        conn.execute("""INSERT INTO exposures(experiment,item_id,condition,scheduled)
                        VALUES (?,?,?,?)""", (trial_id, quiet, 'quiet',
                                              (start_date + timedelta(days=49 + 7 * (index % 2))).isoformat()))
    return snapshot


def trial_start(conn, trial_id, phase):
    experiment = conn.execute('SELECT * FROM experiments WHERE id=?', (trial_id,)).fetchone()
    if not experiment or phase not in ('practice', 'day7', 'day14'):
        raise ValueError('Unknown trial or phase.')
    snapshot = json.loads(experiment['assignment'])
    rows = [(item, family['condition']) for family in snapshot['schedule'] for item in family[phase]]
    if phase != 'practice':
        parity = int(phase == 'day14')
        rows.extend((item, 'quiet') for item in snapshot['manifest'].get('quiet', [])[parity::2])
    rows = [(item, arm) for item, arm in rows if not conn.execute(
        'SELECT exclusion FROM exposures WHERE experiment=? AND item_id=? AND exclusion IS NOT NULL',
        (trial_id, item)).fetchone()]
    if not rows:
        raise ValueError('No pending items remain in this phase.')
    random.Random(experiment['seed'] + len(phase)).shuffle(rows)
    block = f'{trial_id}:{phase}'
    previous = conn.execute('SELECT id FROM attempts WHERE block=? AND committed IS NULL', (block,)).fetchall()
    if previous:
        from .lessons import view

        return [view(conn, row['id']) for row in previous]
    if conn.execute('SELECT 1 FROM attempts WHERE block=?', (block,)).fetchone():
        raise ValueError('This phase is complete.')
    if any(conn.execute('SELECT scheduled FROM exposures WHERE experiment=? AND item_id=?',
                        (trial_id, item)).fetchone()['scheduled'] > now().isoformat() for item, _ in rows):
        raise ValueError('This trial phase is scheduled for a later date.')
    return [start(conn, item, block=block, assigned=arm) for item, arm in rows]


def paired_summary(differences, seed=1729):
    if not differences:
        return None
    observed = abs(mean(differences))
    rng = random.Random(seed)
    if len(differences) <= 16:
        signs = list(itertools.product((-1, 1), repeat=len(differences)))
        add = 0
    else:
        signs = [tuple(rng.choice((-1, 1)) for _ in differences) for _ in range(10_000)]
        add = 1
    extreme = sum(abs(mean(sign * diff for sign, diff in zip(vector, differences))) >= observed - 1e-12
                  for vector in signs)
    bootstrap = sorted(mean(rng.choices(differences, k=len(differences))) for _ in range(4_000))
    return dict(pairs=len(differences), difference_pp=100 * mean(differences),
                randomisation_p=(extreme + add) / (len(signs) + add),
                interval_pp=[100 * bootstrap[100], 100 * bootstrap[3899]] if len(differences) > 1 else None)


def report(conn):
    profile = dashboard(conn)
    trials = []
    for experiment in conn.execute('SELECT * FROM experiments'):
        snapshot = json.loads(experiment['assignment'])
        assessment = {}
        for group in ('day7', 'day14'):
            pairs = defaultdict(dict)
            raw = {arm: Counter(correct=0, completed=0, missing=0) for arm in ('A', 'B')}
            for family in snapshot['schedule']:
                scores = []
                for item in family[group]:
                    result = conn.execute("""SELECT outcome FROM attempts WHERE item_id=? AND block=?
                        AND first=1 AND committed IS NOT NULL""",
                        (item, experiment['id'] + ':' + group)).fetchone()
                    arm = raw[family['condition']]
                    if result and result['outcome'] is not None:
                        scores.append(result['outcome'])
                        arm['completed'] += 1
                        arm['correct'] += result['outcome']
                    else:
                        arm['missing'] += 1
                if len(scores) == len(family[group]):
                    pairs[family['pair']][family['condition']] = mean(scores)
            differences = [pair['B'] - pair['A'] for pair in pairs.values() if len(pair) == 2]
            assessment[group] = dict(raw=raw, paired=paired_summary(differences, experiment['seed']),
                                     status='descriptive pilot' if len(differences) < 12 else 'single-player pilot')
        trials.append(dict(id=experiment['id'], assessment=assessment))
    attempts = [dict(row) for row in conn.execute('''SELECT a.*,
        CASE WHEN i.source_game LIKE 'synthetic:%' OR g.source='demo' THEN 1 ELSE 0 END AS demo
        FROM attempts a LEFT JOIN items i ON i.id=a.item_id
        LEFT JOIN decisions d ON a.item_id='decision-' || d.id LEFT JOIN games g ON g.id=d.game_id
        WHERE a.committed IS NOT NULL''')]
    summaries = {}
    for label, medium, demo in (('screen','screen',0), ('physical','physical',0),
                                 ('demo_screen','screen',1), ('demo_physical','physical',1)):
        rows = [row for row in attempts if row['medium'] == medium and row['first'] and row['demo'] == demo]
        replies = [row['reply_correct'] for row in rows if row['reply_correct'] is not None]
        calibration = {}
        for confidence in ('low', 'medium', 'high'):
            scored = [row['reply_correct'] for row in rows if row['confidence'] == confidence
                      and row['reply_correct'] is not None]
            calibration[confidence] = dict(correct=sum(scored), total=len(scored))
        summaries[label] = dict(first_attempts=len(rows),
                                 acceptable=sum(row['outcome'] == 1 for row in rows),
                                 uncertain=sum(row['outcome'] is None for row in rows),
                                 scored_replies=len(replies), correct_replies=sum(replies), calibration=calibration,
                                 minutes=round(sum(row['duration'] for row in rows) / 60, 2))
    quiet = conn.execute("""SELECT COUNT(*) AS attempts,COUNT(a.no_tactic) AS declared,
                          SUM(CASE WHEN a.no_tactic=0 THEN 1 ELSE 0 END) AS false_alarms
                          FROM attempts a JOIN items i ON i.id=a.item_id
                          WHERE a.pool='assessment' AND a.first=1 AND i.motif IS NULL
                          AND i.source_game NOT LIKE 'synthetic:%'""").fetchone()
    return dict(status='Insufficient evidence' if not trials or not any(
        t['assessment']['day7']['paired'] for t in trials) else 'Individual pilot estimates',
        profile=profile, trials=trials, activities=summaries, quiet=dict(quiet), transfer=transfer(conn, profile))


def transfer(conn, profile):
    frozen = profile['fixed_control']
    if not frozen:
        return {'status': 'Insufficient evidence. Freeze an evaluation pool first.'}
    cutoff = datetime.fromisoformat(frozen['frozen']).date()
    baseline_start = (cutoff - timedelta(days=14)).strftime('%Y.%m.%d')
    boundary = cutoff.strftime('%Y.%m.%d')
    followup_start = (cutoff + timedelta(weeks=6)).strftime('%Y.%m.%d')
    all_rows = conn.execute("""SELECT g.id,g.date,g.initial,g.pgn,g.terminal,g.white,
        SUM(d.elapsed IS NOT NULL) AS clock_known,AVG(d.elapsed) AS average_elapsed
        FROM games g JOIN decisions d ON d.game_id=g.id WHERE g.source=? AND g.control=? AND g.unaided=1
        GROUP BY g.id""", (frozen['source'], frozen['control'])).fetchall()
    periods = {'baseline': {}, 'followup': {}}
    import re
    from io import StringIO
    import chess.pgn

    for row in all_rows:
        if not re.fullmatch(r'\d{4}\.\d{2}\.\d{2}', row['date']):
            continue
        period = 'baseline' if baseline_start <= row['date'] < boundary else (
            'followup' if row['date'] >= followup_start else None)
        if not period:
            continue
        game = chess.pgn.read_game(StringIO(row['pgn']))
        counts = {PREVENT: [0, 0], TAKE: [0, 0]}
        for decision in conn.execute('SELECT * FROM decisions WHERE game_id=? AND motif IS NOT NULL', (row['id'],)):
            if decision['motif'] in counts:
                facts = json.loads(decision['facts'])
                count = counts[decision['motif']]
                count[0] += decision['move'] not in facts['acceptable']
                count[1] += 1
        periods[period][row['id']] = dict(counts=counts, date=row['date'], clock_known=row['clock_known'],
            average_elapsed=row['average_elapsed'], opponent=game.headers['Black' if row['white'] else 'White'],
            timeout=any(word in (row['terminal'] or '').casefold() for word in ('time', 'flag')))

    def totals(rows, motif=None):
        return [sum(count[index] for row in rows for key, count in row['counts'].items()
                    if motif is None or key == motif) for index in (0, 1)]

    def rate(pair):
        return 100 * pair[0] / pair[1] if pair[1] else None

    output = {}
    for label, per_game in periods.items():
        rows = list(per_game.values())
        output[label] = dict(games=len(rows), per_game=per_game, timeouts=sum(row['timeout'] for row in rows),
            rates={name: dict(errors=pair[0], eligible=pair[1], per_100=rate(pair)) for name, pair in
                   [(motif, totals(rows, motif)) for motif in (PREVENT, TAKE)] + [('overall', totals(rows))]})
    before, after = [output[key]['rates']['overall']['per_100'] for key in ('baseline', 'followup')]
    output['status'] = 'Descriptive only' if before is not None and after is not None else 'Insufficient evidence from confirmed unaided games'
    output['difference_per_100'] = after - before if before is not None and after is not None else None
    if all(len(group) >= 5 for group in periods.values()):
        rng = random.Random(1729)
        intervals = []
        for _ in range(4000):
            changes = [rate(totals(rng.choices(list(group.values()), k=len(group)))) for group in periods.values()]
            if None not in changes:
                intervals.append(changes[1] - changes[0])
        if intervals:
            intervals.sort()
            output['game_bootstrap_interval'] = [intervals[int((len(intervals)-1)*p)] for p in (.025, .975)]
    return output
