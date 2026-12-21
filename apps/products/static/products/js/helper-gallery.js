(() => {
  const dialog = document.querySelector('#hg');
  if (!dialog || !dialog.showModal) return;
  const view = dialog.querySelector('#hg-view');
  const img = view.querySelector('img');
  const error = view.querySelector('span');
  const sides = dialog.querySelector('#hg-sides');
  const prev = dialog.querySelector('#hg-prev');
  const next = dialog.querySelector('#hg-next');
  let links = [], index = 0, start, swiped = false;

  function show(n) {
    index = (n + links.length) % links.length;
    const link = links[index];
    view.classList.remove('zoom');
    view.scrollTo(0, 0);
    error.hidden = true;
    img.hidden = false;
    img.alt = link.dataset.face;
    img.src = link.href;
    dialog.querySelector('#hg-credit').textContent = link.querySelector('small')?.textContent.replace(/^ · /, '') || '';
    [...sides.children].forEach((b, i) => b.setAttribute('aria-pressed', String(i === index)));
  }
  img.onerror = () => { img.hidden = true; error.hidden = false; };
  document.addEventListener('click', event => {
    const link = event.target.closest('.hy-faces a[data-face]');
    if (!link || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    links = [...link.parentElement.querySelectorAll('a[data-face]')];
    const group = link.closest('.hy-group');
    dialog.querySelector('#hg-title').textContent = group.closest('.hy-year').querySelector('h2').textContent +
      ' · ' + group.querySelector('.hy-title').textContent.trim();
    sides.replaceChildren();
    links.forEach((face, i) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = face.dataset.face;
      button.onclick = () => show(i);
      sides.append(button);
    });
    prev.hidden = next.hidden = links.length < 2;
    show(links.indexOf(link));
    dialog.showModal();
  });
  prev.onclick = () => show(index - 1);
  next.onclick = () => show(index + 1);
  dialog.querySelector('#hg-close').onclick = () => dialog.close();
  dialog.addEventListener('click', event => {
    if (event.target !== dialog) return;
    const r = dialog.getBoundingClientRect();
    if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) dialog.close();
  });
  dialog.addEventListener('keydown', event => {
    if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
      event.preventDefault();
      show(index + (event.key === 'ArrowLeft' ? -1 : 1));
    }
  });
  img.onclick = () => {
    if (swiped) return;
    if (view.classList.toggle('zoom')) {
      view.scrollTo((view.scrollWidth - view.clientWidth) / 2, (view.scrollHeight - view.clientHeight) / 2);
    }
  };
  view.addEventListener('touchstart', event => {
    swiped = false;
    start = event.touches.length === 1 && !view.classList.contains('zoom') ? event.touches[0] : null;
  }, {passive:true});
  view.addEventListener('touchend', event => {
    if (!start) return;
    const end = event.changedTouches[0];
    const dx = end.clientX - start.clientX;
    if (Math.abs(dx) > 42 && Math.abs(dx) > Math.abs(end.clientY - start.clientY)) {
      swiped = true;
      show(index + (dx < 0 ? 1 : -1));
    }
    start = null;
  }, {passive:true});
  dialog.onclose = () => { start = null; swiped = false; };
})();
