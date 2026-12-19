(() => {
  const dialog = document.querySelector('#cs-dialog');
  const form = dialog.querySelector('form');
  const result = form.querySelector('#cs-result');
  const auth = form.querySelector('#cs-auth');
  const submit = form.querySelector('[type=submit]');
  const close = form.querySelector('header button');
  const status = form.querySelector('[role=status]');
  const labels = {photos: 'Подтвердить передачу', preview: 'Проверить изменения', resolve: 'Проверить решения',
    apply: 'Подтвердить запись', refresh: 'Обновить коллекцию', '': 'Закрыть'};
  const vault = form.querySelector('#cs-vault');
  const change = form.querySelector('#cs-change');
  const forget = form.querySelector('#cs-forget');
  const device = form.elements.device;
  const remember = form.elements.remember;
  let saved = !vault.hidden;
  let useSaved = saved;
  let stage;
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
    auth.hidden = next !== 'preview' || useSaved;
    vault.hidden = !saved;
    form.elements.device.required = !auth.hidden;
    if (!next || next === 'refresh' || next === 'preview') form.elements.device.value = '';
    submit.textContent = labels[next];
    form.querySelector('section').scrollTop = 0;
  }
  let photos = false;
  const intro = auth.querySelector('p');
  const normal = intro.textContent;
  document.querySelector('#cs-open').onclick = () => openSync(false);
  document.querySelector('#cs-photos').onclick = () => openSync(true);
  result.onclick = event => {
    const page = event.target.dataset.page;
    if (page !== undefined && !submit.disabled) send('preview', page);
  };
  function openSync(photoMode) {
    photos = photoMode;
    form.querySelector('#cs-title').textContent = photos ? 'Синхронизация фото' : 'Синхронизация коллекции';
    intro.textContent = photos ? 'Сравним аверс, реверс и гурт по содержимому. Запись после подтверждения.' : normal;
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
    if (stage === 'refresh') window.location.reload();
  };
  form.onsubmit = async event => {
    event.preventDefault();
    if (submit.disabled) return;
    if (!stage || stage === 'refresh') return dialog.close();
    send(stage);
  };
  async function send(action, page = '0') {
    const data = new FormData(form);
    if (useSaved || action === 'forget') {
      data.delete('device');
      data.delete('remember');
      data.set('saved', '1');
    }
    if (photos) {
      data.set('mode', 'photos');
      data.set('page', page);
    }
    data.set('stage', action);
    result.inert = true;
    change.disabled = forget.disabled = close.disabled = submit.disabled = true;
    device.disabled = true;
    if (remember) remember.disabled = true;
    status.textContent = ['apply', 'photos'].includes(action) ? 'Сохраняем…' : 'Проверяем…';
    try {
      const response = await fetch(form.action, {method: 'POST', body: data, redirect: 'error'});
      if (!response.ok) throw Error();
      const template = document.createElement('template');
      template.innerHTML = await response.text();
      const token = template.content.querySelector('input[name=token]');
      if (!token) throw Error();
      result.replaceChildren(template.content);
      const state = response.headers.get('X-Credential');
      if (state) {
        useSaved = saved = state === 'saved';
        device.value = '';
        if (remember) remember.checked = false;
      }
      const time = response.headers.get('X-Checkpoint');
      if (time) form.querySelector('#cs-time').textContent = time;
      show(action === 'forget' ? 'preview' : token.dataset.next);
      if (state === 'saved') status.textContent = 'Ключ сохранён';
    } catch {
      result.textContent = 'Нет подтверждения. Проверьте подключение и повторите сверку.';
      show('preview');
    } finally {
      result.inert = false;
      change.disabled = forget.disabled = close.disabled = submit.disabled = false;
      device.disabled = false;
      if (remember) remember.disabled = false;
      if (status.textContent !== 'Ключ сохранён') status.textContent = '';
    }
  };
})();
