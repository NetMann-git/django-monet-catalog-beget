(() => {
  const dialog = document.querySelector('#cs-dialog');
  const form = dialog.querySelector('form');
  const result = form.querySelector('#cs-result');
  const auth = form.querySelector('#cs-auth');
  const submit = form.querySelector('[type=submit]');
  const close = form.querySelector('header button');
  const status = form.querySelector('[role=status]');
  const mirror = form.querySelector('#cs-mirror');
  mirror.onclick = event => {
    const origin = event.target.dataset.origin;
    if (!origin || submit.disabled || (!useSaved && !device.reportValidity())) return;
    mirror.open = false;
    send('mirror_' + origin);
  };
  const labels = {mirror_apply: 'Подтвердить замену', recheck: 'Начать новую сверку', confirm: 'Синхронизировать всё', preview: 'Проверить изменения', resolve: 'Проверить решения',
    apply: 'Подтвердить запись', refresh: 'Обновить коллекцию', '': 'Закрыть'};
  const vault = form.querySelector('#cs-vault');
  const change = form.querySelector('#cs-change');
  const forget = form.querySelector('#cs-forget');
  const device = form.elements.device;
  const remember = form.elements.remember;
  let saved = !vault.hidden;
  let useSaved = saved;
  let stage;
  const cancel = form.querySelector('#cs-cancel');
  const bar = form.querySelector('#cs-progress');
  const last = document.querySelector('#cs-last');
  const scrollKey = 'mooneta-sync-scroll:' + location.href;
  try {
    const y = sessionStorage.getItem(scrollKey);
    if (y !== null) {
      sessionStorage.removeItem(scrollKey);
      requestAnimationFrame(() => window.scrollTo(0, Number(y)));
    }
  } catch {}
  cancel.onclick = () => dialog.close();
  function manual() {
    useSaved = false;
    result.replaceChildren();
    show('preview');
    if (remember) remember.checked = saved;
    device.focus();
  }
  change.onclick = manual;
  forget.onclick = () => {
    if (confirm('Удалить сохранённый ключ только с этого компьютера?')) send('forget');
  };
  function show(next) {
    stage = next;
    mirror.hidden = !['preview', 'confirm'].includes(next);
    cancel.hidden = !next || next === 'refresh';
    auth.hidden = next !== 'preview' || useSaved;
    vault.hidden = !saved;
    form.elements.device.required = !auth.hidden;
    if (!next || next === 'refresh' || next === 'preview') form.elements.device.value = '';
    submit.textContent = next === 'confirm' && result.querySelector('[data-catalog-skip]')
      ? 'Отложить проблемные и продолжить' : labels[next];
    form.querySelector('section').scrollTop = 0;
  }
  document.querySelector('#cs-open').onclick = () => {
    result.replaceChildren();
    useSaved = saved;
    show('preview');
    dialog.showModal();
    if (saved) send('preview');
  };
  close.onclick = () => dialog.close();
  dialog.oncancel = event => { if (submit.disabled) event.preventDefault(); };
  dialog.onclose = () => {
    status.textContent = '';
    form.reset();
    result.replaceChildren();
    if (stage === 'refresh') {
      try { sessionStorage.setItem(scrollKey, String(window.scrollY)); } catch {}
      window.location.reload();
    }
  };
  function progress() {
    if (stage !== 'confirm') return;
    const pending = [...result.querySelectorAll('select[required]')].filter(s => !s.value);
    status.textContent = pending.length ? 'Осталось решений · ' + pending.length : 'Все решения выбраны';
  }
  result.addEventListener('change', progress);
  form.addEventListener('invalid', event => {
    if (event.target === result.querySelector('select:invalid')) progress();
  }, true);
  form.onsubmit = async event => {
    event.preventDefault();
    if (submit.disabled) return;
    if (!stage || stage === 'refresh') return dialog.close();
    send(stage);
  };
  async function send(action) {
    const data = new FormData();
    for (const input of form.querySelectorAll('input[name]')) {
      if (!input.disabled && (input.type !== 'checkbox' || input.checked)) data.append(input.name, input.value);
    }
    const decisions = {};
    for (const select of result.querySelectorAll('select[name]')) {
      decisions[select.name] = select.value;
    }
    if (action === 'confirm') data.set('decisions', JSON.stringify(decisions));
    data.set('mode', 'all');
    if (useSaved || action === 'forget') {
      data.delete('device');
      data.delete('remember');
      data.set('saved', '1');
    }
    const writing = ['confirm', 'apply', 'mirror_apply'].includes(action);
    result.inert = true;
    cancel.disabled = change.disabled = forget.disabled = close.disabled = submit.disabled = true;
    device.disabled = true;
    if (remember) remember.disabled = true;
    bar.hidden = false;
    bar.removeAttribute('value');
    status.textContent = writing ? 'Экземпляры…' : 'Проверяем…';
    let remembered = false;
    try {
      while (true) {
        data.set('stage', action);
        const response = await fetch(form.action, {method: 'POST', body: data, redirect: 'error'});
        if (!response.ok) throw Error('HTTP ' + response.status);
        const template = document.createElement('template');
        template.innerHTML = await response.text();
        const token = template.content.querySelector('input[name=token]');
        if (!token) throw Error('Ответ без результата. Проверьте вход на ПК.');
        const state = response.headers.get('X-Credential');
        if (state) {
          useSaved = saved = state === 'saved';
          remembered = saved;
          device.value = '';
          if (remember) remember.checked = false;
        }
        const time = response.headers.get('X-Checkpoint');
        if (time) form.querySelector('#cs-time').textContent = time;
        const complete = response.headers.get('X-Last-Sync');
        if (complete) last.textContent = 'Последняя синхронизация · ' + complete;
        const next = token.dataset.next;
        if (!['wishes', 'batch', 'verify', 'mirror_batch'].includes(next)) {
          result.replaceChildren(template.content);
          show(action === 'forget' ? 'preview' : next);
          if (next === 'preview' && result.querySelector('[role=alert]')) {
            result.querySelector('[role=alert]').prepend('Этап ' + action + ' · ');
          }
          if (writing && next === 'preview') {
            result.append(' Часть данных могла сохраниться. Повторите сверку.');
          }
          break;
        }
        const {done, total} = token.dataset;
        bar.max = Number(total) + 3;
        bar.value = next === 'wishes' ? 1 : Number(done) + 2;
        status.textContent = next === 'wishes' ? 'Желания и помощники…' : next === 'verify' ? 'Итоговая проверка…' : 'Фото · ' + done + ' из ' + total;
        data.set('token', token.value);
        data.delete('decisions');
        data.delete('mirror_ok');
        action = next;
      }
    } catch (error) {
      result.textContent = 'Этап ' + action + ' · ' + error.message + '. Нет подтверждения. Повторите сверку для проверки обеих сторон.';
      show('preview');
    } finally {
      bar.hidden = true;
      result.inert = false;
      cancel.disabled = change.disabled = forget.disabled = close.disabled = submit.disabled = false;
      device.disabled = false;
      if (remember) remember.disabled = false;
      status.textContent = remembered ? 'Ключ сохранён' : '';
      progress();
    }
  }
})();
