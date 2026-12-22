(() => {
  const dialog = document.querySelector('#cr-dialog');
  const form = dialog.querySelector('form');
  const result = form.querySelector('section');
  const submit = form.querySelector('[type=submit]');
  const cancel = form.querySelector('footer [data-close]');
  let busy = false, reload = false;
  const checked = () => [...result.querySelectorAll('input[name=section]:checked')];
  async function send(apply) {
    if (busy) return;
    busy = true;
    const data = new FormData(form);
    data.set('mode', 'rollback');
    data.set('stage', apply ? 'rollback_apply' : 'rollback_preview');
    if (apply) data.set('confirm', 'yes');
    submit.hidden = true;
    result.textContent = apply ? 'Создаём резервную копию и проверяем данные…' : 'Сравниваем со снимком на ПК…';
    try {
      const response = await fetch(form.action, {method:'POST', body:data, redirect:'error'});
      if (!response.ok) throw Error();
      const template = document.createElement('template');
      template.innerHTML = await response.text();
      result.replaceChildren(template.content);
      result.scrollTop = 0;
      reload = !!result.querySelector('[data-done]');
      submit.hidden = !result.querySelector('input[name=section]:enabled');
      submit.disabled = true;
      cancel.textContent = submit.hidden ? 'Закрыть' : 'Отмена';
    } catch {
      result.textContent = apply ? 'Нет подтверждения. Обновите страницу и проверьте состояние разделов.' : 'Не удалось получить предпросмотр. Откройте окно заново.';
    } finally { busy = false; }
  }
  document.querySelector('#cr-open').onclick = () => {
    result.replaceChildren();
    dialog.showModal();
    send(false);
  };
  form.onchange = () => { submit.disabled = !checked().length; };
  form.onsubmit = event => {
    event.preventDefault();
    const names = checked().map(box => box.dataset.label);
    if (names.length && confirm('Вернуть выбранные разделы на ПК к снимку?\n' + names.join('\n'))) send(true);
  };
  dialog.oncancel = event => { if (busy) event.preventDefault(); };
  form.querySelectorAll('[data-close]').forEach(button => button.onclick = () => { if (!busy) dialog.close(); });
  dialog.onclose = () => { if (reload) location.reload(); };
})();
