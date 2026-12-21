(() => {
  function update() {
    const form = document.getElementById('hb-form');
    if (!form) return;
    const boxes = [...document.querySelectorAll('.hb-choice')];
    const all = form.querySelector('[data-hb-all]');
    all.parentElement.hidden = false;
    let selected = 0, total = 0;
    for (const box of boxes) {
      if (box.checked) selected++;
      const amount = form.elements.namedItem('take_' + box.value);
      if (amount) {
        amount.disabled = !box.checked;
        if (box.checked) total += Number(amount.value) || 0;
      }
    }
    all.checked = selected === boxes.length && selected > 0;
    all.indeterminate = selected > 0 && !all.checked;
    form.querySelector('[data-hb-total]').textContent = 'Выбрано · ' + selected +
      (form.elements.namedItem('quantity') ? '' : '  /  К приёму · ' + total + ' шт.');
    form.querySelectorAll('button').forEach(b => b.disabled = !selected);
  }
  document.addEventListener('change', event => {
    if (event.target.matches('[data-hb-all]')) {
      document.querySelectorAll('.hb-choice').forEach(b => b.checked = event.target.checked);
      update();
    } else if (event.target.matches('.hb-choice')) update();
  });
  document.addEventListener('input', event => {
    if (event.target.matches('.hb-take input')) update();
  });
  window.addEventListener('pageshow', update);
  const panel = document.querySelector('[data-collection-checklist]');
  if (panel) new MutationObserver(update).observe(panel.parentElement, {childList:true});
  update();
})();
