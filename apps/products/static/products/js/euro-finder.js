(() => {
  for (const img of document.querySelectorAll('.ef-card img')) {
    function fail() {
      if (img.closest('h2')) { img.hidden = true; return; }
      const note = document.createElement('span');
      note.className = 'ef-placeholder';
      note.textContent = 'Фото недоступно';
      (img.closest('.ef-photo') || img).replaceWith(note);
    }
    if (img.complete && !img.naturalWidth) fail();
    else img.addEventListener('error', fail, {once:true});
  }
  const viewer = document.querySelector('#ef-view');
  if (!viewer?.showModal) return;
  const image = viewer.querySelector('.ef-large');
  const controls = viewer.querySelector('.ef-controls');
  let active;
  function show(step) {
    const links = [...document.querySelectorAll('.ef-photo')];
    if (!links.length) return viewer.close();
    const index = (links.indexOf(active) + step + links.length) % links.length;
    active = links[index];
    image.src = active.href;
    image.alt = active.querySelector('img').alt;
    controls.querySelector('span').textContent = (index + 1) + ' / ' + links.length;
    viewer.querySelector('.ef-info').replaceChildren(active.nextElementSibling.cloneNode(true));
    if (!viewer.open) viewer.showModal();
    viewer.scrollTop = 0;
  }
  document.querySelectorAll('.ef-photo').forEach(link => link.onclick = event => {
    event.preventDefault();
    active = link;
    show(0);
  });
  controls.querySelector('[data-close]').onclick = () => viewer.close();
  controls.querySelector('[data-prev]').onclick = () => show(-1);
  controls.querySelector('[data-next]').onclick = () => show(1);
  viewer.onkeydown = event => {
    if (event.key === 'ArrowRight') show(1);
    if (event.key === 'ArrowLeft') show(-1);
  };
  let x;
  image.ontouchstart = e => { x = e.touches.length === 1 ? e.touches[0].clientX : null; };
  image.ontouchend = e => {
    const delta = e.changedTouches[0].clientX - x;
    if (x !== null && Math.abs(delta) > 55) show(delta < 0 ? 1 : -1);
  };
})();
