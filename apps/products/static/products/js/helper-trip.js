(() => {
  const form = document.getElementById('trip324');
  let dirty = false;
  form.addEventListener('input', event => {
    dirty = true;
    const row = event.target.closest('section');
    if (!row) return;
    const go = row.querySelector('[name^="go_"]');
    const bag = row.querySelector('[name^="bag_"]');
    if (event.target === go && !go.checked) bag.checked = false;
    if (event.target === bag && bag.checked) go.checked = true;
    if (event.target.type === 'number') {
      go.checked = true;
      bag.checked = false;
    }
  });
  form.addEventListener('submit', () => { dirty = false; });
  window.addEventListener('beforeunload', event => {
    if (dirty) {
      event.preventDefault();
      event.returnValue = true;
    }
  });
})();
