'use strict';

const $ = id => document.getElementById(id);
const pieces = {K:'♚', Q:'♛', R:'♜', B:'♝', N:'♞', P:'♟',
                k:'♚', q:'♛', r:'♜', b:'♝', n:'♞', p:'♟'};
const pieceNames = {k:'king', q:'queen', r:'rook', b:'bishop', n:'knight', p:'pawn'};
const state = {
  home: null, tab: 'review', active: null, item: null, demo: true, physical: false,
  phase: 'move', snapshots: [], index: 0, selected: null, flipped: false,
  busy: false, block: [], blockIndex: 0, reply: null, result: null,
};

function element(tag, value, className) {
  const node = document.createElement(tag);
  if (value !== undefined) node.textContent = value;
  if (className) node.className = className;
  return node;
}

function button(label, fn, className = 'outline') {
  const node = element('button', label, className);
  node.type = 'button';
  node.addEventListener('click', () => perform(fn));
  return node;
}

function link(label, href) {
  const node = element('a', label, 'outline');
  node.href = href;
  return node;
}

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
  };
  const response = await fetch('/api/' + path, options);
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || 'The operation failed.');
  return payload;
}

async function perform(fn) {
  if (state.busy) return;
  state.busy = true;
  $('error').textContent = '';
  try {
    await fn();
  } catch (error) {
    if (state.tab === 'import') $('import-status').textContent = error.message;
    else if (state.tab === 'progress') $('progress-content').prepend(element('p', error.message));
    else if (state.tab === 'practice' && $('workspace').hidden) $('practice-cards').prepend(element('p', error.message));
    else $('error').textContent = error.message;
  } finally {
    state.busy = false;
  }
}

function show(tab, exercise = false) {
  state.tab = tab;
  document.querySelectorAll('nav button').forEach(node => {
    if (node.dataset.tab === tab) node.setAttribute('aria-current', 'page');
    else node.removeAttribute('aria-current');
  });
  $('workspace').hidden = !(tab === 'review' || exercise);
  ['practice', 'progress', 'import'].forEach(name => {
    $(name + '-screen').hidden = name !== tab || exercise;
  });
}

function setBoard(board, history = []) {
  state.snapshots = [...history, board];
  state.index = state.snapshots.length - 1;
  state.selected = null;
  draw();
}

function draw() {
  const board = state.snapshots[state.index];
  if (!board) return;
  const target = $('board');
  target.replaceChildren();
  const live = state.index === state.snapshots.length - 1 && ['move','reply','switch','retry'].includes(state.phase);
  const squares = state.flipped ? [...board.squares].reverse() : board.squares;
  const legal = live ? board.legal : [];
  const targets = legal.filter(move => move.startsWith(state.selected || '__'));
  squares.forEach((cell, index) => {
    const square = element('button', '', 'square' + (cell.dark ? ' dark' : ''));
    square.type = 'button';
    square.dataset.square = cell.square;
    const color = cell.piece && (cell.piece === cell.piece.toUpperCase() ? 'White' : 'Black');
    square.setAttribute('aria-label', cell.square + (color ? ' ' + color + ' ' + pieceNames[cell.piece.toLowerCase()] : ''));
    if (cell.square === state.selected) square.classList.add('selected');
    if (targets.some(move => move.slice(2, 4) === cell.square)) square.classList.add('target');
    if (cell.piece) {
      const glyph = element('span', pieces[cell.piece], 'piece' + (color === 'White' ? ' white' : ''));
      glyph.setAttribute('aria-hidden', 'true');
      square.append(glyph);
    }
    if (index % 8 === 0) square.append(element('span', cell.square[1], 'coord rank'));
    if (index >= 56) square.append(element('span', cell.square[0], 'coord file'));
    square.addEventListener('click', () => {
      if (!live) return;
      if (targets.some(move => move.slice(2, 4) === cell.square)) {
        perform(() => chooseSquares(state.selected, cell.square, legal));
      } else {
        state.selected = legal.some(move => move.startsWith(cell.square)) ? cell.square : null;
        draw();
        [...target.children].find(node => node.dataset.square === cell.square)?.focus();
      }
    });
    if (legal.some(move => move.startsWith(cell.square))) {
      square.draggable = true;
      square.addEventListener('dragstart', event => event.dataTransfer.setData('text/plain', cell.square));
    }
    square.addEventListener('dragover', event => { if (live) event.preventDefault(); });
    square.addEventListener('drop', event => {
      event.preventDefault();
      if (live) perform(() => chooseSquares(event.dataTransfer.getData('text/plain'), cell.square, legal));
    });
    target.append(square);
  });
  $('turn').textContent = board.turn + ' to move';
  $('back').disabled = state.index === 0;
  $('forward').disabled = state.index >= state.snapshots.length - 1;
  $('context-text').textContent = state.snapshots.length > 1 ?
    (state.phase === 'feedback' ? 'Replay the continuation' : 'Replay the preceding moves') : '';
}

async function chooseSquares(from, to, legal) {
  const moves = legal.filter(move => move.slice(0,4) === from + to);
  if (!moves.length) return;
  if (moves.length === 1) return play(moves[0]);
  const dialog = $('promotion');
  const options = $('promotion-options');
  options.replaceChildren();
  for (const move of moves) {
    const node = element('button', pieceNames[move[4]]);
    node.value = move;
    options.append(node);
  }
  dialog.returnValue = '';
  const choice = await new Promise(resolve => {
    dialog.addEventListener('close', () => resolve(dialog.returnValue), {once:true});
    dialog.showModal();
  });
  if (choice) await play(choice);
}

function prompt(title, description, phase) {
  $('prompt').replaceChildren(element('h2', title), element('p', description));
  $('lesson-actions').replaceChildren();
  $('move-form').hidden = !['move', 'reply', 'switch', 'retry'].includes(phase);
  $('move-label').textContent = phase === 'reply' ? 'Enter their reply' : 'Enter a move';
  $('san').value = '';
  $('steps').hidden = state.active?.pool === 'assessment';
  [...$('steps').children].forEach((node, index) =>
    node.classList.toggle('active', index === (phase === 'move' ? 0 : ['reply','confidence'].includes(phase) ? 1 : 2)));
}

function renderPicker() {
  const picker = $('lesson-picker');
  picker.replaceChildren();
  picker.hidden = state.tab !== 'review' || state.block.length > 0;
  if (picker.hidden) return;
  const demo = state.home.demo;
  const personal = state.home.personal;
  picker.append(element('h3', state.demo ? 'Demo lessons' : 'Your lessons'));
  const actions = element('div', undefined, 'actions');
  if (state.demo) {
    for (const row of demo) actions.append(button('Review as ' + row.color, () => launch(row.id, true),
      row.id === state.item ? 'secondary' : 'outline'));
    if (personal.length) actions.append(button('My games', () => launch(personal[0].id, false)));
  } else {
    const turningPoints = personal.filter(row => !row.success).slice(0, 5);
    const goodDecisions = personal.filter(row => row.success).slice(0, 3);
    for (const [label, rows] of [['Turning point', turningPoints], ['Good decision', goodDecisions]]) {
      rows.forEach((row, i) => actions.append(button(label + (rows.length === 1 ? '' : ' ' + (i + 1)),
        () => launch(row.id, false), row.id === state.item ? 'secondary' : 'outline')));
    }
    actions.append(button('Demo', () => launch(demo[0].id, true)));
  }
  picker.append(actions);
}

async function displayExercise(active) {
  if (state.block.length) await api('activate', {token:active.token});
  state.active = active;
  state.phase = 'move';
  state.flipped = false;
  state.reply = null;
  state.result = null;
  $('board-caption').textContent = active.pool === 'review' ? 'Review position' : 'Position';
  setBoard(active.board, active.context);
  prompt('What would you play?', state.physical ? 'Enter the move you wrote down on the physical board.' :
    'Select a piece and its destination, drag it, or enter a move below.', state.phase);
  if (active.pool === 'assessment') {
    const choice = element('select');
    choice.id = 'tactic-choice';
    choice.setAttribute('aria-label', 'Optional tactic judgement');
    for (const [value, text] of [['','Optional tactic judgement'],['no','I see no tactic'],['yes','I see a tactic']]) {
      const option = element('option', text);
      option.value = value;
      choice.append(option);
    }
    $('lesson-actions').append(choice);
  } else if (!state.reduced && !state.block.length) {
    $('lesson-actions').append(button('Show a hint', async () => {
      const hint = await api('hint', {token: state.active.token});
      $('lesson-actions').replaceChildren(element('p', hint.hint));
    }));
  }
  renderPicker();
}

async function launch(item, demo, physical = false, reduced = false) {
  const active = await api('start', {item, physical});
  state.demo = demo;
  state.item = item;
  state.block = [];
  state.physical = physical;
  state.reduced = reduced;
  show(active.pool === 'review' ? 'review' : 'practice', true);
  $('workspace-title').textContent = active.pool === 'review' ? 'Game review' : 'Practice position';
  $('workspace-description').textContent = active.pool === 'review' ?
    'Return to a decision from a completed game.' : 'Make a move, then consider the opponent’s reply.';
  $('profile-badge').textContent = demo ? 'Synthetic demo' : 'Personal profile';
  await displayExercise(active);
}

async function startBlock(path, args, demo) {
  const block = await api(path, args);
  state.block = block;
  state.blockIndex = 0;
  state.demo = demo;
  state.physical = false;
  show('practice', true);
  $('workspace-title').textContent = 'Practice';
  $('workspace-description').textContent = 'Choose one move for each position.';
  $('profile-badge').textContent = demo ? 'Synthetic demo' : 'Personal profile';
  await displayExercise(block[0]);
}

async function nextInBlock() {
  state.blockIndex += 1;
  if (state.blockIndex < state.block.length) {
    await displayExercise(state.block[state.blockIndex]);
    return;
  }
  if (state.active.pool !== 'assessment') {
    show('practice');
    renderPractice();
    return;
  }
  const scores = await Promise.all(state.block.map(item => api('feedback', {token:item.token})));
  state.phase = 'feedback';
  prompt('Block complete', 'Your first moves have been recorded.', state.phase);
  scores.forEach((score, i) => $('lesson-actions').append(element('div',
    `Position ${i+1} · ${score.quiet ? 'Quiet position' : score.outcome ? 'Acceptable move' : 'Review suggested'} · ${score.predicted.san}`, 'line')));
  $('lesson-actions').append(button('Back to practice', () => {show('practice'); renderPractice();}));
}

async function play(move) {
  if (!move.trim()) throw new Error('Enter a move or use the board.');
  if (state.index !== state.snapshots.length - 1) throw new Error('Return to the decision position first.');
  if (state.phase === 'move') {
    const tactic = $('tactic-choice')?.value;
    const result = await api('move', {token:state.active.token, move, no_tactic:tactic ? tactic === 'no' : null});
    if (state.active.pool === 'assessment') return nextInBlock();
    state.phase = 'reply';
    setBoard(result.board);
    if (result.terminal) return askConfidence(null);
    prompt('What would they play back?', 'Play the opponent’s move from this position.', state.phase);
    $('lesson-actions').append(button('Unsure', () => askConfidence(null)));
  } else if (state.phase === 'reply') {
    const prediction = await api('predict', {token:state.active.token, reply:move});
    askConfidence(prediction.reply);
  } else if (state.phase === 'switch') {
    const result = await api('switch', {token:state.active.token, move});
    if (!result.accepted) throw new Error('That move misses the verified continuation. Try again.');
    state.phase = 'feedback';
    showFeedback(state.result, result.mate ? 'Checkmate delivered.' : 'Verified reply played.');
    setBoard(result.board);
  } else if (state.phase === 'retry') {
    await playRetry(move);
  }
}

function askConfidence(reply) {
  state.reply = reply;
  state.phase = 'confidence';
  draw();
  prompt('How confident are you?', 'Rate this prediction before you see feedback.', state.phase);
  const recall = element('input');
  recall.id = 'recall';
  recall.maxLength = 500;
  recall.placeholder = 'Optional, e.g. “don’t remember”';
  const label = element('label', 'What do you recall from the game?');
  label.htmlFor = 'recall';
  if (state.active.pool === 'review') $('lesson-actions').append(label, recall);
  const levels = element('div', undefined, 'actions');
  for (const level of ['low','medium','high']) {
    levels.append(button(level[0].toUpperCase()+level.slice(1), async () => {
      const result = await api('commit', {token:state.active.token, reply:state.reply, confidence:level, recall:recall.value});
      showFeedback(result);
    }, 'secondary'));
  }
  $('lesson-actions').append(levels);
}

function showFeedback(result, message) {
  state.result = result;
  state.phase = 'feedback';
  setBoard(state.active.board);
  const title = result.outcome === null ? 'Move assessment uncertain' :
    result.outcome ? 'Acceptable move' : 'Review the continuation';
  prompt(message || title, result.explanation, state.phase);
  const actions = $('lesson-actions');
  for (const [label, branch] of [['Your prediction',result.predicted],['Verified reply',result.strongest],['Played in the game',result.original]]) {
    if (!branch?.san) continue;
    const line = element('div', undefined, 'line');
    line.append(element('strong', label), document.createTextNode(branch.san));
    actions.append(line);
  }
  const controls = element('div', undefined, 'actions');
  if (result.refutation && !message) controls.append(button('Play the other side', () => {
    state.phase = 'switch';
    prompt('Find the forcing reply', 'Play from the opponent’s side of the board.', state.phase);
    setBoard(result.refutation);
  }, 'solid'));
  if (result.replay.length) controls.append(button('Replay line', () => {
    setBoard(result.replay[0], []);
    state.snapshots = result.replay;
    state.index = 0;
    draw();
  }));
  if (!result.quiet && !state.block.length) controls.append(button('Try another move', () => {
    state.phase = 'retry';
    setBoard(state.active.board);
    prompt('Try another move', 'Look for a move that avoids the problem.', state.phase);
  }));
  if (state.block.length) controls.append(button('Next position', nextInBlock, 'solid'));
  else if (state.demo && state.active.pool === 'review') {
    controls.append(button('New position', () => launch('companion', true), 'secondary'));
  } else if (state.item === 'companion') {
    controls.append(button('Quiet contrast', () => launch('contrast', true), 'secondary'));
  }
  if (state.active.pool === 'review') controls.append(button('Engine line', async () => {
    const line = await api('deep', {token:state.active.token});
    actions.append(element('p', line.san, 'line'));
  }));
  actions.append(controls);
  if (!result.quiet) {
    const details = element('details');
    details.append(element('summary', 'Acceptable moves under the exercise rule'),
      element('p', result.acceptable.join(', ')));
    actions.append(details);
  }
}

async function playRetry(move) {
  const previous = state.result;
  const active = await api('start', {item:state.item, physical:state.physical});
  const result = await api('move', {token:active.token, move});
  state.active = active;
  state.phase = 'reply';
  state.result = previous;
  setBoard(result.board);
  if (result.terminal) return askConfidence(null);
  prompt('What would they play back?', 'Play their reply or mark it unsure.', state.phase);
  $('lesson-actions').append(button('Unsure', () => askConfidence(null)));
}

function panel(title, description, buttons = []) {
  const card = element('section', undefined, 'panel');
  card.append(element('h3', title), element('p', description));
  const actions = element('div', undefined, 'actions');
  actions.append(...buttons);
  card.append(actions);
  return card;
}

function renderPractice() {
  const cards = $('practice-cards');
  cards.replaceChildren(
    panel('Synthetic practice', 'Try the same judgement on a different board, then play a quiet contrast.', [
      button('Start practice', () => launch('companion', true), 'solid'),
      button('Mixed demo', () => startBlock('mixed', {demo:true}, true)),
    ]),
    panel('Unseen assessment', 'Commit a move on each board. Feedback appears after the block.', [
      button('Start mixed block', () => startBlock('mixed', {demo:false}, false)),
    ]),
    panel('Physical board', 'Print the cards and write down a move and reply. Check the key afterward.', [
      link('Print cards', '/cards'), link('Answer key', '/key'),
      button('Record card 1', () => launch('companion', true, true)),
      button('Record card 2', () => launch('contrast', true, true)),
    ]),
  );
  if (state.home.physical_cards.length) {
    cards.append(panel('Imported physical-board practice', 'Use cards from the imported practice pool.', [
      link('Print cards', '/cards?profile=personal'), link('Answer key', '/key?profile=personal'),
      ...state.home.physical_cards.map((item, index) =>
        button('Record card ' + (index + 1), () => launch(item, false, true))),
    ]));
  }
  for (const row of state.home.practice.filter(item => item.id.startsWith('lichess-')).slice(0,12)) {
    cards.append(panel('Imported position', 'Solve the board before seeing the exercise rule.', [
      button('Open board', () => launch(row.id, false)),
    ]));
  }
  for (const trial of state.home.trials) {
    cards.append(panel(trial, 'Open the scheduled phase of your frozen trial.', ['practice','day7','day14'].map(phase =>
      button(phase === 'practice' ? 'Training' : phase === 'day7' ? 'Day 7' : 'Day 14',
        () => startBlock('trial', {id:trial,phase}, false)))));
  }
}

function table(headers, rows) {
  const wrap = element('div', undefined, 'table-wrap');
  const grid = element('table');
  const head = element('thead');
  const header = element('tr');
  headers.forEach(value => header.append(element('th', value)));
  head.append(header);
  const body = element('tbody');
  rows.forEach(values => {
    const row = element('tr');
    values.forEach(value => row.append(element('td', String(value))));
    body.append(row);
  });
  grid.append(head,body);
  wrap.append(grid);
  return wrap;
}

async function renderProgress() {
  const report = await api('report');
  const profile = report.profile;
  const target = $('progress-content');
  target.replaceChildren();
  const overview = panel('Game history', profile.games ?
    `${profile.games} personal games · ${profile.clocks.known}/${profile.clocks.decisions} decisions with elapsed time` :
    'Import completed games to build your personal profile.');
  if (profile.groups.length) {
    overview.append(table(['Source','Clock','Speed','Games','Timeouts'],
      profile.groups.map(row => [row.source,row.control,row.speed,row.games,row.timeouts])));
    const rows = Object.entries(profile.skills).flatMap(([group, skills]) =>
      Object.entries(skills).map(([skill,count]) => [group,skill,count.errors,count.opportunities,count.unverified]));
    overview.append(table(['Group','Skill','Errors','Opportunities','Unverified'],rows));
    if (profile.games < 20) overview.append(element('p', 'Stable rankings require at least 20 games in one pool.'));
    if (profile.rankings.length) overview.append(element('p', 'Weekly focus · ' + profile.rankings[0].motif));
    overview.append(element('p', 'Loose-piece counts use a verified subset of decisions.'));
  }
  if (profile.fixed_control) overview.append(element('p', `Evaluation pool · ${profile.fixed_control.source} ${profile.fixed_control.control}`));
  else if (profile.suggested) overview.append(button('Freeze suggested evaluation pool', async () => {
    await api('freeze', profile.suggested);
    await renderProgress();
  }));
  if (profile.rejections.length) overview.append(table(['Source','Entry','Reason'],
    profile.rejections.map(row => [row.source,row.entry,row.reason])));
  target.append(overview);
  if (profile.games) {
    const history = await api('history');
    const historyPanel = panel('Completed games', 'Open a separate replay to see the full game.');
    for (const game of history.slice(0,12)) {
      historyPanel.append(button(game.date + ' · ' + game.control + ' · ' + game.result, async () => {
        const replay = await api('replay?id=' + game.id);
        show('review', true);
        $('workspace-title').textContent = 'Game replay';
        $('workspace-description').textContent = replay.moves.join(' ') + ' · ' + replay.result;
        $('profile-badge').textContent = 'Completed game';
        $('board-caption').textContent = 'Game history';
        $('lesson-picker').hidden = true;
        state.phase = 'feedback';
        state.active = null;
        state.snapshots = replay.snapshots;
        state.index = 0;
        state.flipped = false;
        prompt('Replay the game', 'Use the arrows below the board to step through the moves.', 'feedback');
        $('steps').hidden = true;
        $('lesson-actions').append(button(game.unaided ? 'Remove unaided confirmation' : 'Confirm game was unaided', async () => {
          await api('unaided', {game:game.id, confirmed:!game.unaided});
          show('progress');
          await renderProgress();
        }));
        $('lesson-actions').append(button('Back to progress', async () => {show('progress'); await renderProgress();}));
        draw();
      }));
    }
    target.append(historyPanel);
  }
  const schedule = panel('This week', 'Four 12-minute sessions and three unaided rapid games. Use a physical board for one session.');
  const routine = element('p','2 min due reviews · 4 min personal replay · 4 min mixed positions · 2 min reflection');
  schedule.append(routine);
  for (const row of profile.due.slice(0,6)) {
    const date = new Date(row.due);
    const isDue = date <= new Date();
    const due = button(`Day ${row.interval} · ${date.toLocaleDateString()}`, () =>
      launch(row.item_id, state.home.demo.some(item => item.id === row.item_id), false, true));
    due.disabled = !isDue;
    schedule.append(due);
  }
  if (state.home.personal.length) schedule.append(button('Open a personal lesson', () => launch(state.home.personal[0].id, false)));
  target.append(schedule);
  const summary = panel('Evaluation', report.status + ' · Transfer: ' + report.transfer.status);
  summary.append(table(['Medium','First attempts','Acceptable','Minutes'],Object.entries(report.activities)
    .map(([medium,row]) => [medium,row.first_attempts,row.acceptable,row.minutes]).map(row => [row[0].replaceAll('_',' '), ...row.slice(1)])));
  for (const trial of report.trials) for (const [day,result] of Object.entries(trial.assessment)) {
    summary.append(element('p', `${trial.id} ${day} · ${result.status} · A ${result.raw.A.correct}/${result.raw.A.completed} · B ${result.raw.B.correct}/${result.raw.B.completed}`));
  }
  if (report.transfer.baseline) {
    const rows = ['baseline','followup'].flatMap(period => Object.entries(report.transfer[period].rates)
      .map(([skill,row]) => [period,skill,report.transfer[period].games,row.errors,row.eligible,
        row.per_100 === null ? '—' : row.per_100.toFixed(1),report.transfer[period].timeouts]));
    summary.append(table(['Period','Skill','Games','Errors','Eligible','Per 100','Timeouts'],rows));
  }
  target.append(summary);
  const tools = panel('Local data', state.home.worker.status, [
    link('Export JSON','/api/export.json'), link('Decisions CSV','/api/export.csv?table=decisions'),
    link('Attempts CSV','/api/export.csv?table=attempts'),
    button('Run Stockfish', async () => {
      const result = await api('analyse', {});
      tools.querySelector('p').textContent = result.status;
      setTimeout(async () => { if (state.tab === 'progress') await refreshProgress(); }, 1200);
    }),
    button('Delete local records', async () => {
      const confirmation = window.prompt('Type DELETE to remove imported games, attempts, trial records and archive cache.');
      if (confirmation === 'DELETE') {
        await api('delete', {confirm:confirmation});
        await refreshProgress();
      }
    }),
  ]);
  target.append(tools);
}

async function refreshProgress() {
  state.home = await api('home');
  await renderProgress();
  if (state.home.worker.status === 'running') setTimeout(() => {
    if (state.tab === 'progress') perform(refreshProgress);
  }, 2000);
}

$('back').addEventListener('click', () => { state.index -= 1; state.selected = null; draw(); });
$('forward').addEventListener('click', () => { state.index += 1; state.selected = null; draw(); });
$('flip').addEventListener('click', () => { state.flipped = !state.flipped; draw(); });
$('move-form').addEventListener('submit', event => {
  event.preventDefault();
  perform(() => play($('san').value));
});
document.querySelectorAll('[data-tab]').forEach(node => node.addEventListener('click', () => perform(async () => {
  const tab = node.dataset.tab;
  show(tab);
  if (tab === 'practice') renderPractice();
  if (tab === 'progress') await refreshProgress();
  if (tab === 'review' && state.active?.pool !== 'review') {
    const personal = state.home.personal[0];
    await launch((personal || state.home.demo[0]).id, !personal);
  }
})));
$('source').addEventListener('change', () => {
  const local = ['manual','otb'].includes($('source').value);
  $('file-field').hidden = !local;
  $('player-label').textContent = local ? 'Player name in PGN' : 'Public username';
});
$('import-form').addEventListener('submit', event => {
  event.preventDefault();
  perform(async () => {
    const source = $('source').value;
    const body = {source, player:$('player').value, unaided:$('unaided').checked};
    if (['manual','otb'].includes(source)) {
      const file = $('pgn').files[0];
      if (!file) throw new Error('Choose a PGN file.');
      if (file.size > 15 * 1024 * 1024) throw new Error('Choose a PGN smaller than 15 MiB.');
      body.pgn = await file.text();
    }
    $('import-status').textContent = 'Importing completed games…';
    const result = await api('import',body);
    $('import-status').textContent = `${result.imported} imported · ${result.duplicates} duplicates · ${result.rejected} rejected`;
    state.home = await api('home');
    const existing = $('import-form').querySelector('.actions');
    if (existing) existing.remove();
    const actions = element('div', undefined, 'actions');
    actions.append(button('Open profile', async () => {show('progress'); await renderProgress();}));
    $('import-form').append(actions);
  });
});

perform(async () => {
  state.home = await api('home');
  const personal = state.home.personal[0];
  await launch((personal || state.home.demo[0]).id, !personal);
});
