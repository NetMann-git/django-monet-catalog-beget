(() => {
  const view = document.querySelector('#cq-view');
  if (view?.showModal) {
    document.querySelectorAll('.cq-images').forEach(group => {
      const links = [...group.querySelectorAll('a')];
      const nav = view.querySelector('.cq-tools');
      const img = view.querySelector('img');
      function select(link) {
        img.src = link.href;
        img.alt = link.textContent;
        [...nav.children].forEach((b, i) => b.setAttribute('aria-pressed', String(links[i] === link)));
      }
      for (const link of links) link.onclick = event => {
        event.preventDefault();
        nav.replaceChildren();
        for (const side of links) {
          const button = document.createElement('button');
          button.textContent = side.textContent;
          button.onclick = () => select(side);
          nav.append(button);
        }
        select(link);
        view.showModal();
      };
    });
  }
  const form = document.querySelector('#cq-form');
  if (!form) return;
  const error = form.querySelector('#cq-error');
  const submit = form.querySelector('[type=submit]');
  const files = new Map();
  let pending = 0;
  let sending = false;
  function refresh() {
    submit.disabled = sending || pending > 0;
    submit.textContent = sending ? 'Отправляем…' : pending ? 'Готовим фото…' : 'Отправить на определение';
  }
  async function resize(file) {
    const url = URL.createObjectURL(file);
    try {
      const img = new Image();
      img.src = url;
      await img.decode();
      const ratio = Math.min(1, 1800 / Math.max(img.naturalWidth, img.naturalHeight));
      const canvas = document.createElement('canvas');
      canvas.width = Math.max(1, Math.round(img.naturalWidth * ratio));
      canvas.height = Math.max(1, Math.round(img.naturalHeight * ratio));
      const ctx = canvas.getContext('2d');
      ctx.fillStyle = '#fff';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.91));
      if (!blob) throw Error();
      return blob;
    } finally { URL.revokeObjectURL(url); }
  }
  for (const slot of form.querySelectorAll('.cq-slot')) {
    const name = slot.dataset.side;
    const [picker, camera] = slot.querySelectorAll('input');
    const preview = slot.querySelector('img');
    const remove = slot.querySelector('.cq-remove');
    const pick = slot.querySelector('.cq-pick');
    const take = slot.querySelector('.cq-camera');
    picker.hidden = true;
    take.hidden = pick.hidden = false;
    pick.onclick = () => picker.click();
    take.onclick = () => camera.click();
    remove.onclick = () => {
      if (preview.src) URL.revokeObjectURL(preview.src);
      preview.removeAttribute('src');
      preview.hidden = remove.hidden = true;
      files.delete(name);
    };
    for (const input of [picker, camera]) input.onchange = async () => {
      const file = input.files[0];
      if (!file) return;
      input.value = '';
      pick.disabled = take.disabled = remove.disabled = true;
      pending++;
      refresh();
      error.textContent = '';
      try {
        const photo = await resize(file);
        remove.onclick();
        files.set(name, photo);
        preview.src = URL.createObjectURL(photo);
        preview.hidden = remove.hidden = false;
      } catch {
        error.textContent = 'Не удалось прочитать фото. Попробуйте JPEG, PNG или WebP.';
      } finally {
        pick.disabled = take.disabled = remove.disabled = false;
        pending--;
        refresh();
      }
    };
  }
  form.onsubmit = async event => {
    event.preventDefault();
    if (pending || sending) return;
    if (!files.size) {
      error.textContent = 'Добавьте хотя бы одно фото.';
      return;
    }
    const data = new FormData(form);
    for (const slot of form.querySelectorAll('.cq-slot')) data.delete(slot.dataset.side);
    files.forEach((file, key) => data.set(key, file, key + '.jpg'));
    sending = true;
    refresh();
    error.textContent = '';
    try {
      const response = await fetch(form.getAttribute('action'), {method:'POST', body:data});
      const result = new URL(response.url);
      if (response.ok && response.redirected && result.searchParams.get('sent') === '1') {
        location.replace(result.href);
        return;
      }
      const page = new DOMParser().parseFromString(await response.text(), 'text/html');
      error.textContent = page.querySelector('p[role=alert]')?.textContent ||
        'Не удалось отправить. Проверьте доступ и размер фото.';
    } catch {
      error.textContent = 'Нет подтверждения. Проверьте подключение и повторите отправку.';
    }
    sending = false;
    refresh();
  };
})();
