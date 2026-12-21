(() => {
  if (document.body.classList.contains('mh-guest')) {
    // A replacement invitation may differ only by its fragment. Force a GET
    // even on the result page of an old POST, without sending the key in URLs.
    window.addEventListener('hashchange', () => {
      if (/^#[A-Za-z0-9_-]{43}$/.test(location.hash)) {
        const query = location.search ? '' : '?open=1';
        location.replace(location.pathname + query + location.hash);
      }
    });
    if (!document.querySelector('#mh-join') && location.hash) {
      history.replaceState(null, '', location.pathname + location.search);
    }
  }
  const join = document.querySelector('#mh-join');
  if (join) {
    const key = location.hash.slice(1);
    history.replaceState(null, '', location.pathname);
    if (/^[A-Za-z0-9_-]{43}$/.test(key)) {
      join.elements.invite.value = key;
      join.querySelector('button').disabled = false;
    } else {
      join.querySelector('button').textContent = 'Откройте полную ссылку';
    }
    return;
  }
  document.querySelectorAll('[data-confirm]').forEach(button => {
    button.addEventListener('click', event => {
      if (!confirm(button.dataset.confirm)) event.preventDefault();
    });
  });
  const copy = document.querySelector('#mh-copy');
  if (copy) copy.onclick = async () => {
    const url = document.querySelector('#mh-url');
    url.select();
    try {
      await navigator.clipboard.writeText(url.value);
      copy.textContent = 'Скопировано';
    } catch { copy.textContent = 'Скопируйте выделенную ссылку'; }
  };
  const tree = document.querySelector('.mh-tree');
  if (!tree) return;
  const items = el => [...el.querySelectorAll('[name=denominations]')];
  function update(group) {
    const list = items(group);
    const n = list.filter(x => x.checked).length;
    const all = group.querySelector('[data-all]');
    all.checked = n === list.length;
    all.indeterminate = n > 0 && n < list.length;
    group.querySelector('summary small').textContent = n + ' / ' + list.length;
  }
  function refresh() {
    tree.querySelectorAll('details').forEach(update);
    document.querySelector('#mh-count').textContent =
      'Выбрано номиналов · ' + tree.querySelectorAll('[name=denominations]:checked').length;
  }
  tree.onchange = event => {
    if (event.target.matches('[data-all]')) {
      items(event.target.closest('details')).forEach(input => { input.checked = event.target.checked; });
    }
    refresh();
  };
  document.querySelector('#mh-find').oninput = event => {
    const q = event.target.value.trim().toLowerCase();
    tree.querySelectorAll('.mh-country').forEach(el => { el.hidden = !el.dataset.name.toLowerCase().includes(q); });
  };
  refresh();
})();
