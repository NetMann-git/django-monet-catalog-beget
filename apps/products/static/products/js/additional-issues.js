(() => {
  function reveal() {
    if (!/^#issue-\d+$/.test(location.hash)) return;
    const row = document.getElementById(location.hash.slice(1));
    const box = row?.closest('details[data-additional]');
    if (box) {
      box.open = true;
      row.scrollIntoView({block: 'center'});
    }
  }
  window.addEventListener('hashchange', reveal);
  reveal();
})();
