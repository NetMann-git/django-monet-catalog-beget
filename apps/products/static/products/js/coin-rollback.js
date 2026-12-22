(() => {
  const dialog = document.querySelector('#cr-dialog');
  const form = dialog.querySelector('form');
  const result = form.querySelector('section');
  const submit = form.querySelector('[type=submit]');
  const cancel = form.querySelector('footer [data-close]');
  let busy = false, reload = false;
  const checked = () => [...result.querySelectorAll('input[name=section]:checked')];
  async function send(apply, undo = false) {
    if (busy) return;
    busy = true;
    const data = new FormData(form);
    data.set('mode', 'rollback');
    data.set('stage', (undo ? 'undo_' : 'rollback_') + (apply ? 'apply' : 'preview'));
    if (undo && apply) checked().forEach(box => data.append('section', box.value));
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
      reload ||= !!result.querySelector('[data-done]');
      const reversing = !!result.querySelector('[data-undo-plan]');
      submit.hidden = !result.querySelector('input[name=section]:enabled') && !reversing;
      submit.textContent = reversing ? 'Подтвердить отмену отката' : 'Откатить выбранное';
      submit.disabled = !reversing;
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
  result.onclick = event => {
    if (event.target.closest('[data-undo]')) send(false, true);
  };
  form.onchange = event => {
    const input = event.target;
    if (result.querySelector('[data-linked]') && ['specimens','photos'].includes(input.value)) {
      result.querySelectorAll('[value=specimens],[value=photos]').forEach(box => box.checked = input.checked);
    }
    submit.disabled = !checked().length;
  };
  form.onsubmit = event => {
    event.preventDefault();
    const names = checked().map(box => box.dataset.label);
    const undo = !!result.querySelector('[data-undo-plan]');
    const question = undo ? 'Отменить последний откат на ПК?' : 'Вернуть выбранные разделы на ПК к снимку?';
    if (names.length && confirm(question + '\n' + names.join('\n'))) send(true, undo);
  };
  dialog.oncancel = event => { if (busy) event.preventDefault(); };
  form.querySelectorAll('[data-close]').forEach(button => button.onclick = () => { if (!busy) dialog.close(); });
  dialog.onclose = () => { if (reload) location.reload(); };
})();
