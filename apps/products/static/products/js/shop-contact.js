(() => {
    const dialog = document.getElementById('shop-contact-dialog');
    const trigger = document.querySelector('[data-shop-contact-open]');
    if (!trigger || !dialog || typeof dialog.showModal !== 'function') return;

    const body = dialog.querySelector('[data-shop-contact-body]');
    const close = dialog.querySelector('[data-shop-contact-close]');
    const error = dialog.querySelector('[data-shop-contact-error]');

    trigger.setAttribute('aria-haspopup', 'dialog');
    trigger.setAttribute('aria-controls', dialog.id);
    trigger.addEventListener('click', event => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        dialog.showModal();
        (body.querySelector('input:not([type="hidden"])') || close).focus();
    });
    close.addEventListener('click', () => dialog.close());
    dialog.addEventListener('close', () => trigger.focus());

    body.addEventListener('submit', async event => {
        const form = event.target;
        if (!form.matches('[data-shop-contact-form]')) return;

        event.preventDefault();
        const submit = form.querySelector('button[type="submit"]');
        if (submit.disabled) return;
        submit.disabled = true;
        error.hidden = true;
        try {
            const response = await fetch(form.action, {
                method: 'POST',
                headers: { 'X-Shop-Contact': 'dialog' },
                body: new FormData(form),
            });
            if (![200, 400, 409, 429].includes(response.status)) throw new Error();
            body.innerHTML = await response.text();
            if (dialog.open) (body.querySelector('[aria-invalid="true"]') || close).focus();
        } catch {
            error.textContent = 'Не удалось отправить обращение. Попробуйте ещё раз.';
            error.hidden = false;
        } finally {
            submit.disabled = false;
        }
    });
})();
