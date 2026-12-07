(() => {
    const catalog = document.querySelector('[data-coin-catalog]');
    const switcher = catalog?.querySelector('.coin-layout-switcher');
    if (!switcher) return;

    const storageKey = 'mooneta.catalog-view';

    function showView(view) {
        catalog.dataset.coinLayout = view;
        for (const button of catalog.querySelectorAll(".coin-layout-switcher button[data-coin-view]")) {
            button.setAttribute('aria-pressed', String(button.dataset.coinView === view));
        }
    }

    let initialView = 'cards';
    try {
        if (localStorage.getItem(storageKey) === 'table') initialView = 'table';
    } catch {
        // The layout can still be changed when browser storage is disabled.
    }
    showView(initialView);
    switcher.hidden = false;
    catalog.addEventListener('catalog:updated', () => {
        showView(catalog.dataset.coinLayout);
        catalog.querySelector('.coin-layout-switcher').hidden = false;
    });

    catalog.addEventListener('click', event => {
        const button = event.target.closest('.coin-layout-switcher button[data-coin-view]');
        if (!button) return;
        const view = button.dataset.coinView;
        showView(view);
        try {
            localStorage.setItem(storageKey, view);
        } catch {
            // Keep the selected layout for the current page.
        }
    });
})();
