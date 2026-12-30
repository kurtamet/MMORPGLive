'use strict';
const $ = id => document.getElementById(id);
if (location.hash.length > 1) {
  sessionStorage.setItem('key', location.hash.slice(1));
  history.replaceState(null, '', location.pathname);
}
const key = sessionStorage.getItem('key') || '';
let state = null, tab = 'you', shown = '', toastTimer;

function h(tag, props = {}, ...children) {
  const el = Object.assign(document.createElement(tag), props);
  el.append(...children.flat().filter(c => c !== null && c !== undefined && c !== false));
  return el;
}
async function api(path, body) {
  const response = await fetch(path, {
    method: body ? 'POST' : 'GET',
    headers: { Authorization: 'Bearer ' + key, ...(body && { 'Content-Type': 'application/json' }) },
    body: body && JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}
function toast(text) {
  $('toast').textContent = text; $('toast').hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { $('toast').hidden = true; }, 6000);
}
async function send(command, data = {}) {
  try { await api('/api/command', { command, ...data }); await refresh(); return true; }
  catch (e) { toast('Не получилось: ' + e.message); return false; }
}

// --- окна ---
function ask(title, fields, action, run, danger = false) {
  const form = $('form');
  form.replaceChildren(h('h3', { textContent: title }), ...fields.map(f => h('label', {}, f.label, f.options
    ? h('select', { name: f.name }, f.options.map(([value, text]) => h('option', { value, textContent: text })))
    : h(f.line ? 'input' : 'textarea', { name: f.name, required: !f.optional, ...(f.type && { type: f.type, min: 0, step: 'any' }) }))),
  h('div', { className: 'actions' }, h('button', { type: 'button', textContent: 'Отмена', onclick: () => $('dialog').close() }),
    h('button', { className: danger ? 'no' : 'go', textContent: action })));
  form.onsubmit = async event => {
    event.preventDefault();
    if (await run(Object.fromEntries(new FormData(form)))) $('dialog').close();
  };
  $('dialog').showModal();
}
async function openFile(project, name) {
  try {
    const { text } = await api(`/api/file?project=${project}&name=${encodeURIComponent(name)}`);
    $('form').onsubmit = null;
    $('form').replaceChildren(h('h3', { textContent: name }), h('pre', { textContent: text }),
      h('div', { className: 'actions' }, h('button', { textContent: 'Закрыть' })));
    $('dialog').showModal();
  } catch (e) { toast(e.message); }
}

// --- кусочки ---
const who = id => state.chars.find(c => c.id === id)?.name || id;
const btn = (text, onclick, className = '') => h('button', { type: 'button', textContent: text, onclick, className });
const p = (text, className = '') => h('p', { textContent: text, className });
const more = (id, title, ...inside) => h('details', { id: 'd-' + id }, h('summary', { textContent: title }), ...inside);
const rows = pairs => h('dl', {}, pairs.filter(x => x[1]).flatMap(([a, b]) => [h('dt', { textContent: a }), h('dd', { textContent: b })]));
const empty = text => h('p', { className: 'item dim', textContent: text });
const item = (title, ...rest) => h('article', { className: 'item' }, h('h3', { textContent: title }), ...rest);
const actions = (...list) => h('div', { className: 'actions' }, list.filter(Boolean));

const IDEA = { new: 'на рынке', picked: 'у аналитика', analyzed: 'разобрана', voting: 'голосование', project: 'стала проектом', rejected: 'отклонена', archived: 'в архиве' };
const TASK = { todo: 'в работе', review: 'на проверке', done: 'принята', stuck: 'нужен человек', cancelled: 'отменена' };
const PROJECT = { active: 'идёт', waiting: 'ждёт очереди', paused: 'на паузе', closed: 'закрыт', graduated: 'выпустился' };
const MOTION = { open: 'идёт', passed: 'принято', failed: 'отклонено', cancelled: 'отменено' };
const VOTE = { yes: 'за', no: 'против', abstain: 'воздерживается' };
const REQUEST = { done: 'сделано', declined: 'отказ', cancelled: 'отменена', open: 'ждёт' };

const EXPERT = { helper: 'поиск и советы', judge: 'проверка идей', demand: 'число запросов' };
const link = s => h('li', {}, h('a', { href: s.url, target: '_blank', rel: 'noreferrer noopener', textContent: s.title }));
const canVerify = () => state.experts.some(e => e.name === 'judge' && e.ready);
const verify = id => canVerify() && btn('Проверить сильной моделью', async () => { if (await send('idea_verify', { id })) toast('Проверим в конце такта, результат появится у идеи.'); });

function ideaView(i) {
  const a = i.analysis;
  const money = r => `через год клиентов ${r.clients_12m}, на счёте ${r.cash_12m} USD, вложить ${r.need_money} USD, ` +
    (r.ltv_cac === null ? 'привлечение бесплатное' : `LTV/CAC ${r.ltv_cac}`);
  const open = i.status !== 'project', c = i.check;
  const live = ['new', 'picked', 'analyzed', 'voting'].includes(i.status);
  return item(i.title, p(`${who(i.author)}, ${IDEA[i.status]}` + (i.coordinator ? `, ведёт ${who(i.coordinator)}` : ''), 'dim'),
    rows([['Клиент', i.customer], ['Боль', i.pain], ['Решение', i.solution], ['Что это', i.form], ['Чем лучше ChatGPT и других', i.edge], ['Проверка', i.test], ['Причина', i.reason]]),
    a && more('idea' + i.id, `Разбор: ${a.verdict}`, rows([['Вывод', a.summary], ['Аналоги', a.rivals], ['Рынок', a.market], ['Чем мы лучше', a.edge], ['Против большой модели', a.vs_llm], ['Главный риск', a.risk], ['Откуда числа', a.basis],
      ['Базовый расчёт', money(a.result.base)], ['Если хуже', money(a.result.worse)]])),
    c && more('check' + i.id, `Проверка сильной моделью: ${c.verdict}, ${c.score} из 10`, rows([['Сила', c.body.strongest], ['Слабость', c.body.weakest], ['Аналоги', c.body.rivals],
      ['Рынок', c.body.market], ['Против большой модели', c.body.vs_llm], ['Совет', c.body.advice], ['Дешёвый тест', c.body.test]]), h('ul', {}, c.sources.map(link))),
    i.research.length > 0 && more('research' + i.id, `Исследование (${i.research.length})`, i.research.map(r => rows([[`${r.kind}: ${r.query}`, r.result]]))),
    i.sources.length > 0 && more('src' + i.id, 'Откуда идея', h('ul', {}, i.sources.map(link))),
    !open && canVerify() && actions(verify(i.id)),
    open && actions(
      verify(i.id),
      btn('Запустить проект', () => ask(`Запустить «${i.title}» без голосования?`, [{ name: 'reason', label: 'Почему она вам нравится (жрец это запишет)', optional: true }],
        'Запустить', f => send('idea_approve', { id: i.id, ...f })), 'go'),
      live && btn('Отклонить', () => ask(`Отклонить «${i.title}»`, [{ name: 'reason', label: 'Причина, её увидят жители' }],
        'Отклонить', f => send('idea_reject', { id: i.id, ...f }), true), 'no')));
}
function motionView(m) {
  const open = m.status === 'open';
  return item(m.title, p(`${who(m.author)}: ${m.reason}`),
    p((open ? `Проголосовали ${m.votes.length} из ${m.voters}` : `${MOTION[m.status]}: ${m.outcome}`) + (m.round === 2 ? ', второй тур' : ''), 'dim'),
    m.votes.length > 0 && more('motion' + m.id, 'Голоса', h('ul', {}, m.votes.map(v => h('li', { textContent: `${who(v.char)} ${VOTE[v.choice]}: ${v.reason}` })))),
    open && actions(...[[true, 'Решить: да', 'go'], [false, 'Решить: нет', 'no']].map(([passed, text, cls]) =>
      btn(text, () => ask(`${text}. ${m.title}`, [{ name: 'reason', label: 'Почему', optional: true }], 'Решить', f => send('motion', { id: m.id, passed, ...f })), cls))));
}
function requestView(r) {
  const project = state.projects.find(x => x.id === r.project_id);
  const reply = done => ask(done ? 'Что сделано' : 'Почему нет', [{ name: 'answer', label: 'Ответ увидит команда. Пароли и ключи сюда не пишите.' }],
    'Отправить', f => send('request', { id: r.id, done, ...f }));
  return item(r.what, p(`${who(r.char)}, ${r.kind}, ${project ? project.name : ''}`, 'dim'),
    rows([['Зачем', r.why], ['Цена', r.cost], ['Если нет', r.without], ['Ответ', r.answer && `${REQUEST[r.status]}. ${r.answer}`]]),
    r.status === 'open' && actions(btn('Сделано', () => reply(true), 'go'), btn('Отказать', () => reply(false), 'no')));
}
function projectView(x) {
  const n = state.stages.findIndex(s => s.id === x.stage), stage = state.stages[n];
  const works = ['active', 'paused', 'waiting'].includes(x.status);
  return item(x.name, p(`${PROJECT[x.status]}, этап ${n + 1} из ${state.stages.length}: ${stage.name}`, 'dim'),
    works && h('div', {}, p(`${stage.metric_name}: ${x.value} из ${stage.target}`),
      h('progress', { max: stage.target, value: x.value, ariaLabel: stage.metric_name })),
    p('Команда: ' + x.team.filter(t => t.status === 'in').map(t => who(t.char)).join(', ')),
    x.tasks.length > 0 && more('tasks' + x.id, `Задачи (${x.tasks.length})`, x.tasks.map(t => h('div', {},
      p(`${t.title}\n${who(t.assignee)}, ${TASK[t.status]}`), rows([['Готово, когда', t.criteria], ['Результат', t.result], [t.reviewer ? 'Проверка, ' + who(t.reviewer) : t.review ? 'Причина' : '', t.review]]),
      works && ['todo', 'review', 'stuck'].includes(t.status) && actions(btn('Отменить задачу', () => ask(`Отменить «${t.title}»`, [{ name: 'reason', label: 'Причина, её увидит команда' }], 'Отменить задачу', f => send('task_cancel', { id: t.id, ...f }), true), 'no'))))),
    x.improvements.length > 0 && more('better' + x.id, `Как усилить (${x.improvements.length})`, x.improvements.map(m =>
      rows([[`${m.title} (${m.kind}, ${who(m.author)})`, `${m.what}\nПочему: ${m.why}\n${m.status === 'new' ? 'Ждёт решения координатора' : (m.status === 'taken' ? 'Взяли: ' : 'Не взяли: ') + m.reason}`]]))),
    x.files.length > 0 && more('files' + x.id, `Файлы (${x.files.length})`, h('div', { className: 'actions' }, x.files.map(f => btn(f, () => openFile(x.id, f))))),
    x.meetings.length > 0 && more('meet' + x.id, 'Собрания', x.meetings.map(m => p(`Такт ${m.tick}. ${m.topic}\n${m.summary}`))),
    x.facts.length > 0 && more('facts' + x.id, 'Факты', h('ul', {}, x.facts.map(f => h('li', { textContent: `${state.stages.find(s => s.metric === f.metric)?.metric_name}: ${f.value}. ${f.note}` })))),
    works && actions(
      btn('Внести факт', () => ask('Внести факт', [
        { name: 'metric', label: 'Показатель', options: [[stage.metric, stage.metric_name], ...state.stages.filter((s, i, all) => s.metric !== stage.metric && all.findIndex(o => o.metric === s.metric) === i).map(s => [s.metric, s.metric_name])] },
        { name: 'value', label: 'Сколько всего на сегодня', line: true, type: 'number' }, { name: 'note', label: 'Чем подтверждается' }],
      'Записать', f => send('fact', { project_id: x.id, ...f })), 'go'),
      x.status === 'waiting' && btn('Взять в работу сейчас', () => ask(`Сделать «${x.name}» главным?`, [], 'Взять в работу', () => send('project_focus', { id: x.id })), 'go'),
      x.status === 'waiting' ? null : x.status === 'active' ? btn('Пауза', () => send('project_pause', { id: x.id })) : btn('Продолжить', () => send('project_resume', { id: x.id })),
      x.status === 'active' && btn('Следующий этап', () => ask('Перевести на следующий этап без голосования?', [], 'Перевести', () => send('project_advance', { id: x.id }))),
      btn('Переголосовать', () => ask(`Закрыть «${x.name}» и проголосовать за идею заново?`, [{ name: 'reason', label: 'Что жителям стоит учесть', optional: true }], 'Голосовать заново', f => send('project_revote', { id: x.id, ...f }))),
      btn('Закрыть', () => ask(`Закрыть «${x.name}»`, [{ name: 'reason', label: 'Причина, её увидит команда' }], 'Закрыть проект', f => send('project_close', { id: x.id, ...f }), true), 'no')));
}
function newIdea() {
  ask('Ваша идея', [{ name: 'title', label: 'Название', line: true }, { name: 'customer', label: 'Кто заплатит' }, { name: 'pain', label: 'Что у него болит' },
    { name: 'solution', label: 'Что делаем' }, { name: 'test', label: 'Как быстро проверить', optional: true }], 'На рынок идей', f => send('idea_add', f));
}

// --- вкладки ---
const TABS = {
  you: ['Нужны вы', () => {
    const requests = state.requests.filter(r => r.status === 'open'), motions = state.motions.filter(m => m.status === 'open');
    const list = [];
    if (requests.length) list.push(h('h2', { textContent: 'Просят о помощи' }), ...requests.map(requestView));
    if (motions.length) list.push(h('h2', { textContent: 'Голосуют сейчас' }), p('Можно не вмешиваться, жители решат сами.', 'dim'), ...motions.map(motionView));
    if (state.letters.length) list.push(h('h2', { textContent: 'Ваши письма' }), ...state.letters.map(l => item(l.text, p(`${l.target === 'all' ? 'Всем' : who(l.target)}, такт ${l.tick}`, 'dim'),
      l.replies.length ? h('div', {}, l.replies.map(r => p(`${who(r.char)}: ${r.text}`))) : p('Ответов пока нет, жители отвечают в свой ход.', 'dim'))));
    return list.length ? list : [empty('Сейчас от вас ничего не нужно. Можно посмотреть идеи и запустить понравившуюся.')];
  }],
  ideas: ['Идеи', () => [actions(btn('Предложить свою', newIdea)), p('Помощь извне: ' + state.experts.map(e => `${EXPERT[e.name]} ${e.ready ? `${e.today.toFixed(2)} из ${e.limit} USD сегодня` : 'не подключено'}`).join(', ') + `. За месяц ${state.month.spent.toFixed(2)} из ${state.month.limit} USD.`, 'dim'), ...(state.ideas.length ? state.ideas.map(ideaView) : [empty('Рынок пока пуст.')])]],
  projects: ['Проекты', () => state.projects.length ? state.projects.map(projectView) : [empty('Проектов ещё нет. Они появятся после первого голосования.')]],
  votes: ['Решения', () => {
    const past = [...state.motions.filter(m => m.status !== 'open').map(motionView), ...state.requests.filter(r => r.status !== 'open').map(requestView)];
    return past.length ? past : [empty('Решений ещё не было.')];
  }],
  temple: ['Опыт', () => [
    ...(state.lessons.length ? state.lessons.map(l => item(l.title, rows([['Ситуация', l.situation], ['Действие', l.action], ['Итог', l.result]]),
      actions(btn('Убрать, это неверно', () => send('lesson_drop', { id: l.id }), 'no')))) : [empty('Жрец ещё ничего не записал.')]),
    h('h2', { textContent: `Примеры для обучения, одобрено ${state.approved}` }), p('Одобряйте только те ответы, которым стоит подражать.', 'dim'),
    ...state.examples.map(x => item(`${who(x.char)}, ${x.source}`, more('ex' + x.id, 'Ответ', p(x.answer)),
      actions(btn('Подходит', () => send('example', { id: x.id, ok: true }), 'go'), btn('Не подходит', () => send('example', { id: x.id, ok: false }), 'no'))))]],
};
function render() {
  const waiting = state.requests.filter(r => r.status === 'open').length;
  $('tabs').replaceChildren(...Object.entries(TABS).map(([id, [name]]) => {
    const b = btn(name, () => { tab = id; shown = ''; render(); });
    b.setAttribute('aria-current', id === tab);
    if (id === 'you' && waiting) b.append(h('b', { textContent: waiting }));
    return b;
  }));
  const opened = new Set([...document.querySelectorAll('#panel details[open]')].map(d => d.id));
  $('panel').replaceChildren(...TABS[tab][1]());
  opened.forEach(id => { if ($(id)) $(id).open = true; });
  $('log').replaceChildren(...state.events.map(e => h('li', {}, h('time', { textContent: `${e.tick} ` }), h('strong', { textContent: who(e.actor) + ' ' }), e.text)));
}
async function refresh() {
  try { state = await api('/api/state'); }
  catch (e) { $('status').textContent = e.message === 'Failed to fetch' ? 'Мир не отвечает, он запущен?' : e.message; return; }
  const now = state.now ? `, ходит ${who(state.now)}` : '';
  $('status').textContent = state.paused ? `Такт ${state.tick}, пауза` : `Такт ${state.tick}${now}` +
    (state.calls.sec ? `, ответ модели в среднем ${Math.round(state.calls.sec)} с` : '');
  $('pause').textContent = state.paused ? 'Продолжить' : 'Пауза';
  $('step').hidden = !state.paused;
  const banner = state.trouble ? 'Мир ждёт: ' + state.trouble : state.demo ? 'Демо: вместо модели работает заглушка, тексты ненастоящие.' : '';
  $('banner').textContent = banner; $('banner').hidden = !banner;
  const { calls, now: _, ...rest } = state, print = tab + JSON.stringify(rest);
  if (print !== shown) { shown = print; render(); }
  drawCity($('map'), state);
}
$('pause').onclick = () => state && send(state.paused ? 'resume' : 'pause');
$('step').onclick = () => send('step');
$('letter').onclick = () => state && ask('Письмо', [{ name: 'to', label: 'Кому', options: [['all', 'Всем'], ...state.chars.map(c => [c.id, c.name])] },
  { name: 'text', label: 'Текст' }], 'Отправить', f => send('letter', f));
new ResizeObserver(() => state && drawCity($('map'), state)).observe($('map'));
(async function loop() { if (!document.hidden) await refresh(); setTimeout(loop, 3000); })();
