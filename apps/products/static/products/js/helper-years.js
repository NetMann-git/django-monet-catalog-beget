(() => {
  const root = document.querySelector('#hy');
  const period = document.querySelector('#hy-period');
  if (!root || !period) return;
  period.elements.period.onchange = () => period.requestSubmit();
  const year = root.querySelector('#hy-year');
  const mint = root.querySelector('#hy-mint');
  const empty = root.querySelector('#hy-empty');
  const tools = root.querySelector('.hy-tools');
  const saved = root.dataset.saved === '1';
  const needCount = root.querySelector('#hy-need');
  const savedCount = root.querySelector('#hy-saved');
  const activeCount = root.querySelector('.hy-denoms [aria-current] b');
  const url = new URL(location.href);
  for (const [field, key] of [[year, 'year'], [mint, 'mint']]) {
    const value = url.searchParams.get(key);
    if ([...field.options].some(o => o.value === value)) field.value = value;
  }
  tools.hidden = false;
  function filter() {
    let count = 0;
    for (const section of root.querySelectorAll('.hy-year')) {
      const match = !year.value || year.value === section.dataset.year;
      let shown = 0;
      for (const group of section.querySelectorAll('.hy-group')) {
        let n = 0;
        for (const slot of group.querySelectorAll('.hy-slot')) {
          slot.hidden = !match || !!(mint.value && mint.value !== slot.dataset.mint);
          if (!slot.hidden) n++;
        }
        group.hidden = !n;
        shown += n;
      }
      section.hidden = !shown;
      count += shown;
    }
    empty.hidden = count > 0;
    root.querySelector('#hy-visible').textContent = count;
    for (const [field, key] of [[year, 'year'], [mint, 'mint']]) {
      if (field.value) url.searchParams.set(key, field.value);
      else url.searchParams.delete(key);
    }
    history.replaceState(null, '', url);
  }
  year.onchange = mint.onchange = () => {
    filter();
    if (tools.getBoundingClientRect().top <= 1) tools.scrollIntoView();
  };
  empty.querySelector('button').onclick = () => {
    year.value = mint.value = '';
    filter();
  };
  filter();

  const form = root.querySelector('#hy-actions');
  if (!form) return;
  const feedback = root.querySelector('#hy-feedback');
  const undo = feedback.querySelector('button');
  let timer;
  function notify(text, button) {
    clearTimeout(timer);
    feedback.querySelector('span').textContent = text;
    feedback.classList.toggle('hy-above', !!button && button.getBoundingClientRect().bottom > innerHeight - 110);
    undo.hidden = !button;
    undo.onclick = button ? () => change(button) : null;
    feedback.hidden = false;
    timer = setTimeout(() => { feedback.hidden = true; }, button ? 4000 : 7000);
  }
  function adjust(el, diff) {
    el.textContent = Math.max(0, Number(el.textContent) + diff);
  }
  async function change(button) {
    if (!button || button.disabled) return;
    const was = button.getAttribute('aria-pressed') === 'true';
    const data = new FormData(form);
    data.set('issue', button.value);
    data.set('action', was ? 'undo' : 'reserve');
    button.disabled = true;
    feedback.hidden = true;
    try {
      const response = await fetch(location.href, {
        method: 'POST', body: data, redirect: 'error',
        headers: {'X-Requested-With': 'XMLHttpRequest'}
      });
      if ([403, 404].includes(response.status)) {
        notify('Доступ или список изменился. Обновите страницу.');
        return;
      }
      if (!response.ok) throw Error();
      const result = await response.json();
      if (String(result.id) !== button.value || result.marked !== !was) throw Error();
      button.setAttribute('aria-pressed', String(result.marked));
      button.querySelector('.hy-symbol').textContent = result.marked ? '✓' : '＋';
      const delta = result.marked ? 1 : -1;
      adjust(needCount, -delta);
      adjust(savedCount, delta);
      adjust(activeCount, saved ? delta : -delta);
      const info = button.closest('[data-year]').dataset.year + ' · ' + button.querySelector('b').textContent;
      notify((result.marked ? 'Отложено · ' : 'Отметка снята · ') + info, button);
    } catch {
      notify('Нет подтверждения. Обновите страницу для проверки.');
    } finally {
      button.disabled = false;
    }
  }
  form.addEventListener('submit', event => {
    event.preventDefault();
    change(event.submitter);
  });
})();
