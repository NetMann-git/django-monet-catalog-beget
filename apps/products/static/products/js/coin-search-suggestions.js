const coinCatalog = document.querySelector('[data-coin-catalog]');

if (coinCatalog) {
    let timer;
    let pending;
    let pendingFilters;
    let activeArea;

    function clearSuggestions() {
        clearTimeout(timer);
        pending?.abort();
        const panel = activeArea?.querySelector('.coin-search-suggestions');
        activeArea = undefined;
        if (panel) {
            panel.hidden = true;
            panel.replaceChildren();
        }
    }

    document.addEventListener('input', ({target: input, isComposing}) => {
        if (!input.matches('[data-coin-query]') || isComposing) return;
        clearSuggestions();
        const query = input.value.trim();
        if (!query || (!/^\p{Nd}/u.test(query) && [...query].length < 2)) return;

        activeArea = input.closest('.coin-search-form__input');
        timer = setTimeout(async () => {
            if (!input.isConnected || document.activeElement !== input) return;
            const form = input.form;
            const panel = document.getElementById(input.getAttribute('aria-controls'));
            if (!form || !panel) return;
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

    document.addEventListener('submit', event => {
        if (event.target.matches('.coin-search-form, .coin-home__quick-search, [data-collection-filters]')) clearSuggestions();
    });
    coinCatalog.addEventListener('change', async ({target}) => {
        if (!target.matches('.coin-search-form__filters select')) return;
        clearSuggestions();
        const form = target.form;
        // The results page already updates its form and the list in one request.
        if (form.matches('[data-catalog-sort-form]')) return;

        const fields = [...form.querySelectorAll('.coin-search-form__filters select')];
        const dependent = fields.slice(fields.indexOf(target) + 1);
        if (!dependent.length) return;

        pendingFilters?.abort();
        const controller = new AbortController();
        pendingFilters = controller;
        const url = new URL(form.action);
        for (const field of fields) {
            if (field.value) url.searchParams.set(field.name, field.value);
        }
        dependent.forEach(field => { field.disabled = true; });
        const status = form.querySelector('[data-coin-filter-status]');
        status.hidden = false;
        status.textContent = 'Обновляем варианты…';

        try {
            const response = await fetch(url, {
                headers: {'X-Catalog-Mode': 'filters'},
                signal: controller.signal,
            });
            if (!response.ok) throw new Error('HTTP ' + response.status);
            const {filters} = await response.json();
            if (controller.signal.aborted) return;
            for (const field of dependent) {
                const filter = filters.find(item => item.name === field.name);
                field.replaceChildren(field.options[0], ...filter.options.map(
                    ([value, label]) => new Option(label, value),
                ));
                field.value = filter.selected;
            }
            status.hidden = true;
        } catch (error) {
            if (controller.signal.aborted) return;
            for (const field of dependent) field.replaceChildren(field.options[0]);
            status.textContent = 'Не удалось обновить варианты. Измените верхний фильтр или откройте результаты.';
        } finally {
            if (!controller.signal.aborted) {
                dependent.forEach(field => { field.disabled = false; });
            }
        }
    });
    document.addEventListener('focusout', event => {
        if (activeArea?.contains(event.target) && !activeArea.contains(event.relatedTarget)) clearSuggestions();
    });
    document.addEventListener('pointerdown', event => {
        if (activeArea && !activeArea.contains(event.target)) clearSuggestions();
    });
    document.addEventListener('keydown', event => {
        const area = activeArea;
        if (!area?.contains(event.target)) return;
        if (event.key === 'Escape') {
            area.querySelector('[data-coin-query]').focus();
            clearSuggestions();
        }
        if (event.key === 'ArrowDown' && event.target.matches('[data-coin-query]')) {
            const first = area.querySelector('.coin-search-suggestions:not([hidden]) a');
            if (first) {
                event.preventDefault();
                first.focus();
            }
        }
    });
}
