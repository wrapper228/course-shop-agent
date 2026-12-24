const ask = document.querySelector('#ask');
const question = document.querySelector('#question');
const messages = document.querySelector('#messages');
const conversation = document.querySelector('#conversation');
const reset = document.querySelector('#reset');
const welcome = messages.firstElementChild.cloneNode(true);
let busy = false;

function node(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text) element.textContent = text;
  return element;
}

function show(role, text) {
  const row = node('article', `message ${role}`);
  if (role === 'assistant') {
    const avatar = node('div', 'avatar', 'К');
    avatar.setAttribute('aria-hidden', 'true');
    row.append(avatar);
  }
  const body = node('div', 'message-body');
  body.append(node('span', 'author', role === 'assistant' ? 'Поддержка' : 'Вы'));
  body.append(node('p', '', text));
  row.append(body);
  messages.append(row);
  scrollToLatest();
  return body;
}

function scrollToLatest() {
  conversation.scrollTop = conversation.scrollHeight;
}

function setBusy(next) {
  busy = next;
  for (const button of document.querySelectorAll('#send, #reset, .decision button')) {
    button.disabled = next;
  }
}

async function post(path, body) {
  const reply = await fetch(`/api/${path}`, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
  });
  const data = await reply.json();
  if (!reply.ok) throw new Error(data.text);
  return data;
}

function renderTrace(trace) {
  const block = node('details');
  block.append(node('summary', '', `Трасса · ${trace.elapsed_ms} мс`));
  const lines = trace.events.map(event => {
    if (event.event === 'model') {
      return `Модель · ${event.ms} мс · токены ${event.input_tokens ?? '—'} + ${event.output_tokens ?? '—'}`;
    }
    if (event.event === 'tool') return `Инструмент · ${event.name}${event.code ? ` (${event.code})` : ''}`;
    return `${event.event} · ${event.code ?? event.source ?? event.reason ?? event.decision ?? event.detail ?? ''}`;
  });
  block.append(node('pre', '', lines.join('\n')));
  return block;
}

function showResult(result) {
  const body = show('assistant', result.text);
  for (const source of result.sources ?? []) {
    body.append(node('div', 'source', `Источник · ${source.file} / ${source.title}`));
  }
  if (result.pending) {
    document.querySelectorAll('.decision').forEach(element => element.remove());
    const actions = node('div', 'decision');
    const label = result.pending.kind === 'refund' ? 'Подтвердить возврат' : 'Выдать сертификат';
    const approve = node('button', '', label);
    const cancel = node('button', 'cancel', 'Отмена');
    approve.addEventListener('click', () => decide(result.pending.token, true, actions));
    cancel.addEventListener('click', () => decide(result.pending.token, false, actions));
    actions.append(approve, cancel);
    body.append(actions);
  }
  if (result.trace) body.append(renderTrace(result.trace));
  scrollToLatest();
}

async function decide(token, approve, actions) {
  if (busy) return;
  setBusy(true);
  try {
    const result = await post('decision', {token, approve});
    actions.remove();
    showResult(result);
  } catch (error) {
    show('assistant', error.message);
  } finally {
    setBusy(false);
  }
}

ask.addEventListener('submit', async event => {
  event.preventDefault();
  const text = question.value.trim();
  if (!text || busy) return;
  question.value = '';
  show('user', text);
  setBusy(true);
  const pending = show('assistant', 'Проверяю…').closest('article');
  try {
    const result = await post('ask', {question: text});
    pending.remove();
    showResult(result);
  } catch (error) {
    pending.remove();
    show('assistant', error.message);
  } finally {
    setBusy(false);
    question.focus();
  }
});

for (const example of document.querySelectorAll('.example')) {
  example.addEventListener('click', () => {
    question.value = example.dataset.question;
    question.focus();
  });
}

reset.addEventListener('click', async () => {
  if (busy) return;
  setBusy(true);
  try {
    await post('reset', {});
    messages.replaceChildren(welcome.cloneNode(true));
    question.value = '';
    question.focus();
  } catch (error) {
    show('assistant', error.message);
  } finally {
    setBusy(false);
  }
});
