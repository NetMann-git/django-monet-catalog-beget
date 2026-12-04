const coinCatalog = document.querySelector('[data-coin-catalog]');

if (coinCatalog) {
    let timer;
    let pending;

    function clearSuggestions() {
        clearTimeout(timer);
        pending?.abort();
        const panel = coinCatalog.querySelector('#coin-search-suggestions');
        if (panel) {
            panel.hidden = true;
            panel.replaceChildren();
        }
    }

    coinCatalog.addEventListener('input', ({target: input}) => {
        if (input.id !== 'coin-global-query') return;
        clearSuggestions();
        const query = input.value.trim();
        if (!query || (!/^\p{Nd}/u.test(query) && [...query].length < 2)) return;

        timer = setTimeout(async () => {
            if (!input.isConnected || document.activeElement !== input) return;
            const form = input.form;
            const panel = form.querySelector('#coin-search-suggestions');
            const url = new URL(form.action);
            url.search = new URLSearchParams(new FormData(form)).toString();
            const controller = new AbortController();
            pending = controller;

            try {
                const response = await fetch(url, {
                    headers: {'X-Catalog-Mode': 'suggest'},
                    signal: controller.signal,
                });
                if (!response.ok) return;
                const html = await response.text();
                if (controller.signal.aborted || !input.isConnected) return;
                panel.innerHTML = html;
                panel.hidden = !panel.querySelector('a');
                for (const image of panel.querySelectorAll('img')) {
                    image.addEventListener('error', () => image.remove(), {once: true});
                }
            } catch (error) {
                if (error.name !== 'AbortError') console.error('Ошибка подсказок поиска монет', error);
            }
        }, 200);
    });

    coinCatalog.addEventListener('submit', event => {
        if (event.target.matches('.coin-search-form')) clearSuggestions();
    });
    coinCatalog.addEventListener('change', event => {
        if (event.target.matches('.coin-search-form select')) clearSuggestions();
    });
    coinCatalog.addEventListener('focusout', event => {
        const area = event.target.closest('.coin-search-form__input');
        if (area && !area.contains(event.relatedTarget) && event.relatedTarget) clearSuggestions();
    });
    document.addEventListener('pointerdown', event => {
        if (!event.target.closest('.coin-search-form__input')) clearSuggestions();
    });
    coinCatalog.addEventListener('keydown', event => {
        const area = event.target.closest('.coin-search-form__input');
        if (!area) return;
        if (event.key === 'Escape') {
            area.querySelector('input').focus();
            clearSuggestions();
        }
        if (event.key === 'ArrowDown' && event.target.id === 'coin-global-query') {
            const first = area.querySelector('#coin-search-suggestions:not([hidden]) a');
            if (first) {
                event.preventDefault();
                first.focus();
            }
        }
    });
}
