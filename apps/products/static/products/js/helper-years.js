(() => {
  const root = document.querySelector('#hy');
  const period = document.querySelector('#hy-period');
  if (!root || !period) return;
  if (!period.elements.period) return;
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
    undo.onclick = button ? () => change(button.closest(".hy-slot"), -Number(button.dataset.step)) : null;
    feedback.hidden = false;
    timer = setTimeout(() => { feedback.hidden = true; }, button ? 4000 : 7000);
  }
  function adjust(el, diff) {
    el.textContent = Math.max(0, Number(el.textContent) + diff);
  }
  async function change(slot, step) {
    if (slot.dataset.busy) return;
    const old = Number(slot.dataset.own);
    const before = Number(slot.dataset.total);
    const limit = Number(slot.dataset.goal);
    const buttons = slot.querySelectorAll('button');
    if (old + step < 0 || (step > 0 && limit && before >= limit)) return;
    slot.dataset.busy = '1';
    buttons.forEach(b => b.disabled = true);
    feedback.hidden = true;
    const data = new FormData(form);
    data.set('action', 'quantity');
    data.set('issue', slot.dataset.id);
    data.set('expected', old);
    data.set('quantity', old + step);
    try {
      const response = await fetch(location.href, {
        method: 'POST', body: data, redirect: 'error',
        headers: {'X-Requested-With': 'XMLHttpRequest'}
      });
      if (!response.ok) {
        notify(response.status === 409 ? await response.text() : 'Список изменился. Обновите страницу.');
        return;
      }
      const result = await response.json();
      if (String(result.id) !== slot.dataset.id || result.quantity !== old + step) throw Error();
      const {quantity, total, goal} = result;
      Object.assign(slot.dataset, {own: quantity, total, goal});
      slot.querySelector('output').textContent = quantity;
      const full = goal && total >= goal;
      slot.querySelector('.hy-rest').textContent = !goal ? 'Без ограничений' :
        full ? 'Уже отложено' : 'Осталось ' + (goal - total);
      adjust(needCount, Number(!full) - Number(!limit || before < limit));
      adjust(savedCount, step);
      const oldHidden = limit && before >= limit;
      adjust(activeCount, saved ? Number(quantity > 0) - Number(old > 0) :
        Number(!!oldHidden) - Number(!!full));
      const info = slot.closest('[data-year]').dataset.year + ' · ' + slot.querySelector('b').textContent;
      notify(info + ' · Отложил ' + quantity, buttons[step > 0 ? 1 : 0]);
    } catch {
      notify('Нет подтверждения. Обновите страницу для проверки.');
    } finally {
      buttons[0].disabled = !Number(slot.dataset.own);
      buttons[1].disabled = Number(slot.dataset.goal) > 0 && Number(slot.dataset.total) >= Number(slot.dataset.goal);
      delete slot.dataset.busy;
    }
  }
  form.addEventListener('click', event => {
    const button = event.target.closest('[data-step]');
    if (button) change(button.closest('.hy-slot'), Number(button.dataset.step));
  });
})();
