(() => {
  const panel = document.querySelector('.ec-panel');
  if (!panel || !window.URL?.createObjectURL || !window.HTMLDialogElement) return;
  let photo = '', serial = 0, drag;
  let x, y, zoom, angle;
  const viewer = () => document.querySelector('#ef-view');
  function position() {
    const v = viewer();
    if (!v) return;
    document.dispatchEvent(new CustomEvent('euro:position',{detail:{x,y,angle,zoom}}));
    v.querySelector('.ec-frame img').style.transform =
      `translate(${x}%,${y}%) rotate(${angle}deg) scale(${zoom})`;
    v.querySelector('[data-zoom]').value = zoom;
    v.querySelector('[data-angle]').value = angle;
  }
  function reset() {
    drag = null;
    x = y = angle = 0;
    zoom = 1;
    position();
  }
  function status(text) {
    document.querySelectorAll('.ec-actions small').forEach(el => el.textContent = text);
  }
  function render() {
    panel.hidden = false;
    document.querySelectorAll('.ec-actions').forEach(el => {
      el.hidden = false;
      el.querySelector('[data-remove]').hidden = !photo;
    });
    panel.querySelector('.ec-preview').hidden = !photo;
    panel.querySelector('.ec-hint').textContent = photo
      ? 'Нажмите на фото выпуска в каталоге, чтобы сравнить. Отправка для обучения — только по вашему согласию.'
      : 'Снимите сторону с рисунком. Поиск начнётся автоматически. Распознавание выполняется на устройстве.';
    document.querySelectorAll('.ec-preview,.ec-frame img').forEach(img => {
      if (photo) img.src = photo;
      else img.removeAttribute('src');
    });
    const v = viewer();
    if (!v) return;
    v.classList.toggle('ec-ready', !!photo);
    v.querySelectorAll('.ec-local,.ec-reference,.ec-adjust').forEach(el => el.hidden = !photo);
    position();
  }
  function clear() {
    serial++;
    if (photo) URL.revokeObjectURL(photo);
    photo = '';
    document.dispatchEvent(new CustomEvent('euro:photo'));
    status('');
    reset();
    render();
  }
  document.addEventListener('euro:snapshot', e => openPhoto(e.detail));
  document.addEventListener('change', event => {
    const input = event.target;
    if (!input.matches('.ec-actions input[type=file]')) return;
    const file = input.files[0];
    input.value = '';
    if (file) openPhoto(file);
  });
  async function openPhoto(file) {
    const ticket = ++serial;
    if (file.size > 25 * 1024 * 1024) return status('Выберите снимок до 25 МБ.');
    if (file.type === 'image/svg+xml' || (file.type && !file.type.startsWith('image/')))
      return status('Выберите фотографию, например JPEG или PNG.');
    status('Открываем фото…');
    const url = URL.createObjectURL(file);
    const img = new Image();
    try {
      img.src = url;
      await img.decode();
      if (ticket !== serial) return;
      if (photo) URL.revokeObjectURL(photo);
      photo = url;
      document.dispatchEvent(new CustomEvent('euro:photo', {detail:img}));
      reset();
      render();
      status('');
      if (viewer()?.open) viewer().scrollTop = 0;
    } catch {
      if (ticket === serial) status('Не удалось открыть фото. Попробуйте JPEG или PNG.');
    } finally {
      if (photo !== url) URL.revokeObjectURL(url);
    }
  }
  document.addEventListener('click', event => {
    const button = event.target.closest('.ec-actions button,.ec-adjust button');
    if (!button || button.matches('[data-show-matches]')) return;
    if (button.matches('[data-remove]')) clear();
    else if (button.matches('[data-align]')) reset();
    else if (button.matches('[data-camera]') && window.euroCamera) window.euroCamera(button.nextElementSibling);
    else button.nextElementSibling.click();
  });
  document.addEventListener('input', event => {
    if (event.target.matches('[data-zoom]')) zoom = event.target.valueAsNumber;
    else if (event.target.matches('[data-angle]')) angle = event.target.valueAsNumber;
    else return;
    position();
  });
  document.addEventListener('pointerdown', e => {
    const frame = e.target.closest('.ec-frame');
    if (!frame || !e.isPrimary) return;
    frame.setPointerCapture(e.pointerId);
    drag = {id:e.pointerId, left:e.clientX, top:e.clientY, x, y, factor:100/frame.clientWidth};
  });
  document.addEventListener('pointermove', e => {
    if (!drag || drag.id !== e.pointerId) return;
    x = drag.x + (e.clientX-drag.left)*drag.factor;
    y = drag.y + (e.clientY-drag.top)*drag.factor;
    position();
  });
  document.addEventListener('lostpointercapture', e => {
    if (drag?.id === e.pointerId) drag = null;
  });
  document.addEventListener('euro:refresh', render);
  document.addEventListener('euro:next', clear);
  window.addEventListener('pagehide', clear);
  reset();
  render();
})();
