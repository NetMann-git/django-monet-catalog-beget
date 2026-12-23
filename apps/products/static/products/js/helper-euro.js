(() => {
  const records = new Map();
  function options(select, pairs, prompt) {
    select.replaceChildren();
    if (pairs.length > 1) select.add(new Option(prompt, ''));
    for (const [value, label] of pairs) select.add(new Option(label, value));
    select.disabled = pairs.length < 2;
  }
  function setup(box) {
    const rows = JSON.parse(box.querySelector('script').textContent);
    rows.forEach(row => records.set(String(row.id), row));
    const years = [...new Set(rows.map(r => r.year))];
    options(box.querySelector('[data-year]'), years.map(y => [y,y]), 'Выберите год');
    update(box, 'year');
  }
  function update(box, changed) {
    const year = box.querySelector('[data-year]');
    const mint = box.querySelector('[data-mint]');
    const issue = box.querySelector('[data-issue]');
    const button = box.querySelector('button');
    const status = box.querySelector('[role=status]');
    const rows = JSON.parse(box.querySelector('script').textContent).filter(r => r.year === year.value);
    if (changed === 'year') {
      const mints = [...new Set(rows.map(r => r.mint))];
      options(mint, mints.map(m => [m,m]), 'Выберите двор');
    }
    const matches = rows.filter(r => r.mint === mint.value);
    if (changed) {
      options(issue, matches.map(r => [r.id, (r.detail || 'Выпуск') + ' №' + r.id]), 'Выберите выпуск');
      issue.parentElement.hidden = matches.length < 2;
    }
    const r = records.get(issue.value);
    button.hidden = true;
    status.dataset.needed = 'false';
    if (!r) {
      status.textContent = !year.value ? 'Выберите год' : !mint.value ? 'Выберите двор' : 'Уточните выпуск';
      return;
    }
    const need = r.wanted && (!r.goal || r.total < r.goal);
    status.dataset.needed = String(need);
    status.textContent = !r.wanted ? 'Не нужна' : !need ? 'Уже собрано' :
      r.goal ? 'Нужна · осталось ' + (r.goal-r.total) : 'Нужна · без ограничения';
    if (r.own) status.textContent += '\nВы отложили ' + r.own + ' шт.';
    button.hidden = !need || box.dataset.write !== '1';
    button.textContent = r.own ? 'Отложил ещё одну' : 'Отложил';
  }
  function init() {
    records.clear();
    document.querySelectorAll('.eg').forEach(setup);
    // The photo viewer clones the caption. Restore live selections and totals.
    const info = document.querySelector('.ef-info');
    if (info) new MutationObserver(() => {
      const box = info.querySelector('.eg');
      if (!box) return;
      const source = [...document.querySelectorAll('.ef-card .eg')].find(el =>
        el.querySelector('script').textContent === box.querySelector('script').textContent);
      if (source) box.querySelectorAll('select').forEach((el,i) => el.value = source.querySelectorAll('select')[i].value);
      update(box);
    }).observe(info, {childList:true});
  }
  init();
  document.addEventListener('euro:refresh', init);
  document.addEventListener('change', e => {
    const box = e.target.closest('.eg');
    if (box) update(box, e.target.matches('[data-year]') ? 'year' : e.target.matches('[data-mint]') ? 'mint' : '');
  });
  document.addEventListener('click', async e => {
    const button = e.target.closest('.eg button');
    if (!button || button.disabled) return;
    const box = button.closest('.eg');
    const row = records.get(box.querySelector('[data-issue]').value);
    if (!row) return;
    button.disabled = true;
    const selectors = [...box.querySelectorAll('select:not(:disabled)')];
    selectors.forEach(s => s.disabled = true);
    try {
      const response = await fetch(location.href, {
        method:'POST', redirect:'error',
        headers:{'X-Requested-With':'XMLHttpRequest'},
        body:new URLSearchParams({action:'quantity', issue:row.id, expected:row.own, quantity:row.own+1,
          csrfmiddlewaretoken:document.querySelector('#ef-token input').value})
      });
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (data.id !== row.id || data.quantity !== row.own+1) throw new Error();
      Object.assign(row, {own:data.quantity, total:data.total, goal:data.goal});
      document.querySelectorAll('.eg').forEach(el => {
        if (el.querySelector('[data-issue]').value === String(row.id)) update(el);
      });
    } catch {
      box.querySelector('[role=status]').textContent = 'Запись не подтверждена. Обновите страницу для проверки.';
      button.hidden = true;
    } finally {
      selectors.forEach(s => s.disabled = false);
      button.disabled = false;
    }
  });
})();
