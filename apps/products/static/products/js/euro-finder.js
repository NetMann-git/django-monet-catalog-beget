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
      document.dispatchEvent(new Event('euro:reference'));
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
      if (event.target.matches("input,select")) return;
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
  let pending, timer;
  const panel = document.querySelector('#ef-sort');
  const batch = panel.querySelector('#ef-batch');
  const keep = panel.querySelector('#ef-keep');
  panel.hidden = false;
  try {
    batch.checked = sessionStorage.getItem('ef.batch') === '1';
    keep.checked = sessionStorage.getItem('ef.keep') !== '0';
  } catch {}
  const unit = document.querySelector('#em-unit');
  function remember() {
    try {
      if(batch.checked && keep.checked && unit.value) sessionStorage.setItem('ef.unit381',unit.value);
      else sessionStorage.removeItem('ef.unit381');
    } catch {}
  }
  function showChoice() {
    document.querySelectorAll('.ec-choice').forEach(group=>{
      group.hidden=false;
      group.querySelectorAll('[data-euro-unit]').forEach(button=>{
        button.setAttribute('aria-pressed',String(button.dataset.euroUnit===unit.value));
      });
      group.querySelector('small').textContent=unit.value
        ? unit.selectedOptions[0].text+' · Переверните монету и снимите сторону с рисунком.'
        : 'После выбора откроется съёмка.';
    });
    document.querySelectorAll('.ec-actions input,.ec-actions [data-camera],.ec-actions [data-file]')
      .forEach(control=>control.disabled=!unit.value);
  }
  try {
    if(batch.checked && keep.checked)unit.value=sessionStorage.getItem('ef.unit381')||'';
  } catch {}
  document.addEventListener('click',event=>{
    const button=event.target.closest('[data-euro-unit]');
    if(!button || button.dataset.euroUnit===unit.value)return;
    unit.value=button.dataset.euroUnit;
    unit.dispatchEvent(new Event('change'));
    remember();
    sorting();
  });
  document.addEventListener('euro:next',()=>{
    if(!batch.checked || !keep.checked)unit.value='';
    remember();
    sorting();
  });
  document.addEventListener('euro:refresh',showChoice);
  function sorting() {
    showChoice();
    keep.parentElement.hidden = !batch.checked;
    document.querySelectorAll('.ef-next').forEach(button => {
      button.hidden = !batch.checked || !unit.value && !content.querySelector('.ef-filters');
    });
  }
  panel.addEventListener('change', () => {
    sorting();
    remember();
    try {
      sessionStorage.setItem('ef.batch', batch.checked ? '1' : '0');
      sessionStorage.setItem('ef.keep', keep.checked ? '1' : '0');
    } catch {}
  });
  document.addEventListener('click', event => {
    if (!event.target.closest('.ef-next') || !batch.checked ||
        document.querySelector('.eg button:disabled') || content.hasAttribute('aria-busy')) return;
    const url = new URL(location.pathname, location.origin);
    if (new URL(location.href).searchParams.get('mode') === 'euro') url.searchParams.set('mode','euro');
    if (!content.querySelector('.ef-filters')) {
      document.dispatchEvent(new Event('euro:next'));
      document.querySelector('.ec-panel').scrollIntoView({block:'center'});
      return;
    }
    if (keep.checked) {
      url.searchParams.set('value',content.querySelector('[name=value]').value);
      if (content.querySelector('[name=kind]')) url.searchParams.set('kind','jubilee');
    }
    load(url, false, false, true);
  });
  function enhance() {
    sorting();
    const fast = content.querySelector('.ef-fast');
    if (fast) {
      fast.hidden = false;
      content.querySelector('.ef-year-original').hidden = true;
      const active = fast.querySelector('[aria-pressed=true]');
      if (active) fast.querySelector('.ef-years').scrollLeft = active.offsetLeft - 84;
    }
    const submit = content.querySelector('.ef-filters button[type=submit]');
    if (submit) submit.hidden = true;
  }
  enhance();
  async function load(url, back = false, typing = false, advance = false) {
    clearTimeout(timer);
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
      const field = content.querySelector('[name=legend]');
      if (typing && field && next.querySelector('#ef-results')) {
        // Keep the search input attached so the phone keyboard stays open.
        content.querySelector('#ef-results').replaceWith(next.querySelector('#ef-results'));
        content.querySelector('.ef-nav')?.replaceWith(next.querySelector('.ef-nav'));
        field.defaultValue = field.value;
      } else {
        content.replaceChildren(...next.childNodes);
      }
      enhance();
      gallery();
      if (advance) document.dispatchEvent(new Event('euro:next'));
      document.dispatchEvent(new Event('euro:refresh'));
      if (focus) content.querySelector('.ef-filters select[name="'+focus+'"]')?.focus({preventScroll:true});
      message.textContent = '';
      if (advance) {
        window.scrollTo(0,0);
        const first = content.querySelector('.ef-fast input,.ef-pick');
        first?.focus({preventScroll:true});
      }
    } catch (error) {
      if (pending !== controller) return;
      if (back) return location.reload();
      content.querySelector('.ef-filters')?.reset();
      content.querySelector('dialog[open]')?.close();
      const retry = document.createElement('a');
      retry.href = url.href;
      retry.textContent = 'Повторить';
      message.replaceChildren('Не удалось обновить список. ', retry);
      if (grid) grid.inert = false;
    } finally {
      if (pending === controller) content.removeAttribute('aria-busy');
    }
  }
  function filter(form, typing = false) {
    const url = new URL(location.href);
    url.search = new URLSearchParams(new FormData(form));
    for (const key of ['legend', 'motif']) if (!url.searchParams.get(key)) url.searchParams.delete(key);
    load(url, false, typing);
  }
  function setYear(form, value) {
    const year = form.elements.year;
    if (value && !Array.from(year.options).some(o => o.value === value)) year.add(new Option(value,value));
    year.value = value;
    filter(form);
  }
  content.addEventListener('click', event => {
    const button = event.target.closest('[data-quick]');
    if (button) setYear(button.form, button.dataset.quick);
  });
  content.addEventListener('input', event => {
    if (event.target.matches('.ef-fast input')) {
      const field = event.target;
      field.value = field.value.replace(/[^0-9]/g, '');
      field.setCustomValidity('');
      if (!field.value) {
        field.form.elements.year.value = '';
        return;
      }
      if (/^[12][0-9]{3}$/.test(field.value)) setYear(field.form, field.value);
      else field.setCustomValidity('Введите четыре цифры года');
      return;
    }
    if (!event.target.matches('.ef-legend input')) return;
    clearTimeout(timer);
    pending?.abort();
    pending = null;
    if (!event.isComposing) timer = setTimeout(() => filter(event.target.form, true), 300);
  });
  content.addEventListener('change', event => {
    if (event.target.matches('.ef-fast input') && !event.target.value) filter(event.target.form);
    if (event.target.matches('.ef-filters select,.ef-motifs input')) filter(event.target.form);
  });
  content.addEventListener('submit', event => {
    if (!event.target.matches('.ef-filters')) return;
    event.preventDefault();
    filter(event.target);
  });
  content.addEventListener('click', event => {
    const link = event.target.closest('.ef-kind a,.ef-nav a,.ef-filters a,.ef-pick,.ef-back');
    if (!link || event.defaultPrevented || event.button || event.metaKey || event.ctrlKey ||
        event.altKey || event.shiftKey) return;
    const url = new URL(link.href);
    if (url.pathname !== location.pathname || url.searchParams.get('mode') !==
        new URL(location.href).searchParams.get('mode')) return;
    event.preventDefault();
    if (link.matches('.ef-nav a')) {
      const term = content.querySelector('[name=legend]').value;
      if (term) url.searchParams.set('legend', term);
      else url.searchParams.delete('legend');
    }
    load(url);
  });
  document.addEventListener('euro:choose', async event => {
    const row = event.detail;
    const url = new URL(location.pathname, location.origin);
    if (new URL(location.href).searchParams.get('mode') === 'euro') url.searchParams.set('mode','euro');
    url.searchParams.set('value',row.unit);
    url.searchParams.set('country',row.country);
    if (row.matchedYear) url.searchParams.set('year',row.matchedYear);
    if (row.jubilee) url.searchParams.set('kind','jubilee');
    const task = load(url);
    const request = pending;
    await task;
    if (request !== pending || message.textContent) return;
    const link = content.querySelector('[data-type="'+Number(row.id)+'"] .ef-photo') ||
      [...content.querySelectorAll('.ef-photo')].find(a=>a.getAttribute('href')===row.url);
    if (link) link.click();
    else message.textContent = 'Эталон изменился. Проверьте варианты ниже.';
  });
  window.addEventListener('popstate', () => load(new URL(location.href), true));
})();
