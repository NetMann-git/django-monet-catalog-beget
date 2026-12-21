(() => {
  window.addEventListener('pageshow', event => {
    if (event.persisted) location.reload();
  });
  const form = document.querySelector('#hc-action');
  if (!form) return;
  const notice = document.querySelector('#hc-notice');
  const undo = notice.querySelector('button');
  let busy = false;
  function show(text, button) {
    notice.hidden = false;
    notice.querySelector('span').textContent = text;
    undo.hidden = !button;
    undo.onclick = button ? () => change(button, -1) : null;
    if (notice.getBoundingClientRect().top >= innerHeight) notice.scrollIntoView();
  }
  async function change(button, delta) {
    if (busy) return;
    const row = button.closest('.hc-row');
    const output = row.querySelector('output');
    const old = Number(output.value);
    const data = new FormData(form);
    data.set('action', 'quantity');
    data.set('issue', button.dataset.issue);
    data.set('expected', old);
    data.set('quantity', old + delta);
    busy = true;
    form.setAttribute('aria-busy', 'true');
    try {
      const response = await fetch(location.href, {method:'POST', body:data,
        redirect:'error', headers:{'X-Requested-With':'XMLHttpRequest'}});
      if (!response.ok) {
        show(response.status === 409 ? await response.text() : 'Проверьте доступ и обновите список.');
        return;
      }
      const result = await response.json();
      if (String(result.id) !== button.dataset.issue || result.quantity !== old + delta) throw Error();
      const left = result.goal - result.total;
      const full = result.goal > 0 && left <= 0;
      output.value = result.quantity;
      row.classList.toggle('hc-s2', !full);
      row.classList.toggle('hc-s1', full);
      button.disabled = full;
      row.querySelector('.hc-status').textContent = !result.goal ? 'Без ограничений' :
        full ? 'Уже отложено' : 'Нужно ещё ' + left + ' шт.';
      show((delta === 1 ? 'Отложено · ' : 'Отменено · ') + row.querySelector('b').textContent,
           delta === 1 ? button : null);
    } catch {
      show('Нет подтверждения. Обновите страницу для проверки.');
    } finally {
      busy = false;
      form.removeAttribute('aria-busy');
    }
  }
  document.querySelectorAll('#hc [data-issue]').forEach(button => {
    button.onclick = () => change(button, 1);
  });
})();
