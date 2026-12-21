(() => {
  const editor = document.querySelector('#cg-editor');
  const box = editor || document.querySelector('#cg-dialog');
  if (!box) return;
  const frame = box.querySelector('.cg-frame');
  const image = frame.querySelector('img');
  const ring = frame.querySelector('.cg-ring');
  const sides = box.querySelector('.cg-sides');
  const info = box.querySelector('.cg-info');
  const kinds = [...box.querySelectorAll('[data-kind]')];
  let photos, points, side, kind;

  function position() {
    const point = points?.[kind];
    ring.hidden = !point || point[0] !== side.key || !image.naturalWidth;
    if (ring.hidden) return;
    const rect = image.getBoundingClientRect();
    const parent = frame.getBoundingClientRect();
    const size = Math.min(rect.width, rect.height);
    ring.style.left = rect.left - parent.left + rect.width * point[1] / 100 + 'px';
    ring.style.top = rect.top - parent.top + rect.height * point[2] / 100 + 'px';
    const split = /km-(285|293|305)-obverse[.]jpg$/.test(side.key);
    const vertical = /(km-339|uc-106|uc-114)-obverse[.]jpg$/.test(side.key);
    const width = split ? .46 : vertical ? .21 : .29;
    ring.style.width = size * (kind === 'year' ? width : .11) + 'px';
    ring.style.height = size * (kind === 'year' ? (vertical ? .3 : .17) : .11) + 'px';
    ring.classList.toggle('mint', kind === 'mint');
  }
  image.onload = position;
  image.onerror = () => {
    ring.hidden = true;
    info.textContent = 'Не удалось загрузить фото. Выберите другую сторону.';
  };
  new ResizeObserver(position).observe(image);

  function render() {
    kinds.forEach(b => b.setAttribute('aria-pressed', String(kind === b.dataset.kind)));
    photos.forEach((p, i) => sides.children[i].setAttribute('aria-pressed', String(p === side)));
    if (image.getAttribute('src') !== side.photo) image.src = side.photo;
    image.alt = side.side;
    box.querySelector('.cg-credit').textContent = side.credit;
    const point = points[kind];
    const label = kind === 'year' ? 'Год выпуска' : 'Знак монетного двора';
    if (point && point[0] === side.key) {
      info.textContent = label + ' · ' + side.side + (kind === 'year' ?
        ' · ищите цифры в зелёной рамке' : ' · ищите букву или символ в оранжевой рамке');
    } else if (editor) {
      info.textContent = 'Отметьте на фото · ' + label;
    } else if (point) {
      info.textContent = label + ' · выберите сторону «' + photos.find(p => p.key === point[0]).side + '»';
    } else {
      info.textContent = label + ' · место на фото пока не отмечено.';
    }
    if (editor) editor.elements.points.value = JSON.stringify(points);
    position();
  }
  function select(key) {
    kind = key;
    side = photos.find(p => p.key === points[kind]?.[0]) || side;
    render();
  }
  function open(source) {
    photos = [...source.querySelectorAll('[data-photo]')].map(el => el.dataset);
    points = {};
    sides.replaceChildren();
    for (const p of photos) {
      for (const key of ['year', 'mint']) {
        if (p[key]) points[key] = [p.key, ...p[key].split(',').map(Number)];
      }
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = p.side;
      button.onclick = () => { side = p; render(); };
      sides.append(button);
    }
    side = photos[0];
    select(!points.year && points.mint ? 'mint' : 'year');
  }
  kinds.forEach(button => button.onclick = () => select(button.dataset.kind));
  if (editor) {
    open(editor);
    box.querySelector('#cg-save').disabled = false;
    image.onclick = event => {
      if (!image.naturalWidth) return;
      const rect = image.getBoundingClientRect();
      points[kind] = [side.key, Math.round(1000 * (event.clientX - rect.left) / rect.width) / 10,
        Math.round(1000 * (event.clientY - rect.top) / rect.height) / 10];
      render();
    };
    box.querySelector('#cg-remove').onclick = () => { delete points[kind]; render(); };
  } else {
    document.querySelectorAll('.cg-open button').forEach(button => {
      button.onclick = () => {
        box.showModal();
        open(button.parentElement);
        box.scrollTop = 0;
      };
    });
    box.querySelector('#cg-close').onclick = () => box.close();
    box.onclick = event => {
      if (event.target !== box) return;
      const r = box.getBoundingClientRect();
      if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) box.close();
    };
  }
})();
