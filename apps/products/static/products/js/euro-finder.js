(() => {
  function gallery() {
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
  }
  gallery();
  const content = document.querySelector('#ef-content');
  if (!content || !window.fetch || !window.AbortController) return;
  const message = document.querySelector('#ef-message');
  let pending;
  function enhance() {
    const submit = content.querySelector('.ef-filters button');
    if (submit) submit.hidden = true;
  }
  enhance();
  async function load(url, back = false) {
    pending?.abort();
    const controller = pending = new AbortController();
    content.setAttribute('aria-busy', 'true');
    message.textContent = 'Обновляем список…';
    const grid = content.querySelector('.ef-grid');
    if (grid) grid.inert = true;
    try {
      const response = await fetch(url, {signal: controller.signal, cache: 'no-store'});
      if (!response.ok || response.redirected) throw new Error();
      const page = new DOMParser().parseFromString(await response.text(), 'text/html');
      const next = page.querySelector('#ef-content');
      if (!next) throw new Error();
      if (pending !== controller) return;
      const focus = document.activeElement.closest('.ef-filters select')?.name;
      if (!back && url.href !== location.href) history.pushState(null, '', url);
      document.title = page.title;
      content.replaceChildren(...next.childNodes);
      enhance();
      gallery();
      document.dispatchEvent(new Event('euro:refresh'));
      if (focus) content.querySelector('.ef-filters select[name="'+focus+'"]')?.focus({preventScroll:true});
      message.textContent = '';
    } catch (error) {
      if (pending !== controller) return;
      if (back) return location.reload();
      content.querySelector('.ef-filters')?.reset();
      const retry = document.createElement('a');
      retry.href = url.href;
      retry.textContent = 'Повторить';
      message.replaceChildren('Не удалось обновить список. ', retry);
      if (grid) grid.inert = false;
    } finally {
      if (pending === controller) content.removeAttribute('aria-busy');
    }
  }
  function filter(form) {
    const url = new URL(location.href);
    url.search = new URLSearchParams(new FormData(form));
    load(url);
  }
  content.addEventListener('change', event => {
    if (event.target.matches('.ef-filters select')) filter(event.target.form);
  });
  content.addEventListener('submit', event => {
    if (!event.target.matches('.ef-filters')) return;
    event.preventDefault();
    filter(event.target);
  });
  content.addEventListener('click', event => {
    const link = event.target.closest('.ef-nav a,.ef-filters a,.ef-pick,.ef-back');
    if (!link || event.defaultPrevented || event.button || event.metaKey || event.ctrlKey ||
        event.altKey || event.shiftKey) return;
    const url = new URL(link.href);
    if (url.pathname !== location.pathname || url.searchParams.get('mode') !==
        new URL(location.href).searchParams.get('mode')) return;
    event.preventDefault();
    load(url);
  });
  window.addEventListener('popstate', () => load(new URL(location.href), true));
})();
