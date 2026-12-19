(() => {
  const dialog = document.querySelector('#cs-dialog');
  const form = dialog.querySelector('form');
  const result = form.querySelector('#cs-result');
  const auth = form.querySelector('#cs-auth');
  const submit = form.querySelector('[type=submit]');
  const close = form.querySelector('header button');
  const status = form.querySelector('[role=status]');
  const labels = {preview: 'Проверить изменения', resolve: 'Проверить решения',
    apply: 'Подтвердить запись', refresh: 'Обновить коллекцию', '': 'Закрыть'};
  let stage;
  function show(next) {
    stage = next;
    auth.hidden = next !== 'preview';
    form.elements.device.required = !auth.hidden;
    if (!next || next === 'refresh' || next === 'preview') form.elements.device.value = '';
    submit.textContent = labels[next];
    form.querySelector('section').scrollTop = 0;
  }
  document.querySelector('#cs-open').onclick = () => {
    result.replaceChildren();
    show('preview');
    dialog.showModal();
  };
  close.onclick = () => dialog.close();
  dialog.oncancel = event => { if (submit.disabled) event.preventDefault(); };
  dialog.onclose = () => {
    form.reset();
    result.replaceChildren();
    if (stage === 'refresh') window.location.reload();
  };
  form.onsubmit = async event => {
    event.preventDefault();
    if (submit.disabled) return;
    if (!stage || stage === 'refresh') return dialog.close();
    const data = new FormData(form);
    data.set('stage', stage);
    close.disabled = submit.disabled = true;
    status.textContent = stage === 'apply' ? 'Сохраняем…' : 'Проверяем…';
    try {
      const response = await fetch(form.action, {method: 'POST', body: data, redirect: 'error'});
      if (!response.ok) throw Error();
      const template = document.createElement('template');
      template.innerHTML = await response.text();
      const token = template.content.querySelector('input[name=token]');
      if (!token) throw Error();
      result.replaceChildren(template.content);
      show(token.dataset.next);
    } catch {
      result.textContent = 'Нет подтверждения. Проверьте подключение и повторите сверку.';
      show('preview');
    } finally {
      close.disabled = submit.disabled = false;
      status.textContent = '';
    }
  };
})();
