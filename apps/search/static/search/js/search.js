document.addEventListener('DOMContentLoaded', () => {
    const form = document.getElementById('search-container');
    const input = document.getElementById('search-input');
    const results = document.getElementById('search-results');
    if (!form || !input || !results) return;

    const formatter = new Intl.NumberFormat('ru-RU', {maximumFractionDigits: 2});
    const append = (parent, tag, className, value) => {
        const node = document.createElement(tag);
        node.className = className;
        if (value) node.textContent = value;
        parent.append(node);
        return node;
    };
    let timer;
    let pending;

    function close() {
        clearTimeout(timer);
        pending?.abort();
        results.style.display = 'none';
        results.replaceChildren();
    }

    function show(items, emptyMessage) {
        if (!items.length && !emptyMessage) return;
        results.replaceChildren();
        const list = append(results, 'ul', 'search-dropdown');
        for (const item of items) {
            const url = new URL(item.url, location.origin);
            if (url.origin !== location.origin) continue;
            const row = list.appendChild(document.createElement('li'));
            const link = append(row, 'a', 'search-item');
            link.href = url.href;
            if (item.type === 'product') link.classList.add('product');
            if (item.image) {
                const picture = append(link, 'span', 'search-item-image');
                const image = append(picture, 'img', '');
                image.src = item.image;
                image.alt = '';
                image.width = 72;
                image.height = 54;
                image.addEventListener('error', () => picture.remove(), {once: true});
            }
            const content = append(link, 'span', 'search-item-content');
            append(content, 'span', 'search-item-title', item.product_title || item.title);
            if (item.price || item.category || item.product_title) {
                const meta = append(content, 'span', 'search-item-meta');
                if (item.price) append(meta, 'span', 'price', `${formatter.format(item.price)} ${item.currency}`);
                const subtitle = item.product_title ? item.title : item.category;
                if (subtitle) append(meta, 'span', 'category', subtitle);
            }
            if (item.badges?.length) {
                const badges = append(content, 'span', 'search-item-badges');
                for (const badge of item.badges) append(badges, 'span', 'search-result-badge', badge.title);
            }
        }
        if (!list.children.length) {
            list.remove();
            if (!emptyMessage) return;
            append(results, 'p', 'search-empty', emptyMessage);
        }
        results.style.display = 'block';
    }

    async function request(url, render) {
        const current = new AbortController();
        pending = current;
        try {
            const response = await fetch(url, {signal: current.signal});
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            const data = await response.json();
            if (pending === current && !current.signal.aborted) render(data);
        } catch (error) {
            if (pending === current && !current.signal.aborted) {
                show([], 'Подсказки временно недоступны. Нажмите Enter для поиска.');
            }
        }
    }

    function suggest() {
        close();
        const query = input.value.trim();
        if (!query || (query.length < 2 && !/^\p{Nd}/u.test(query))) return;
        const url = new URL(form.dataset.suggestUrl, location.origin);
        url.searchParams.set('q', query);
        timer = setTimeout(() => request(url, data => show(data.results || [], 'Ничего не найдено')), 250);
    }
    input.addEventListener('input', suggest);
    input.addEventListener('focus', () => {
        if (input.value.trim()) {
            if (!results.childElementCount) suggest();
            return;
        }
        close();
        request(form.dataset.popularUrl, data => show((data.popular || []).map(title => {
            const url = new URL(form.action);
            url.searchParams.set('q', title);
            return {title, url: url.href};
        })));
    });
    form.addEventListener('keydown', event => {
        if (event.key === 'Escape') {
            if (results.contains(document.activeElement)) input.focus();
            close();
            return;
        }
        if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
        const links = Array.from(results.querySelectorAll('a'));
        if (!links.length) return;
        event.preventDefault();
        const index = links.indexOf(document.activeElement);
        const next = index === -1 ? (event.key === 'ArrowDown' ? 0 : links.length - 1)
            : (index + (event.key === 'ArrowDown' ? 1 : -1) + links.length) % links.length;
        links[next].focus();
    });
    form.addEventListener('focusout', event => {
        if (!form.contains(event.relatedTarget)) close();
    });
});
