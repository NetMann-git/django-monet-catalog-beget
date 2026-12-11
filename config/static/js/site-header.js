document.addEventListener('DOMContentLoaded', () => {
    const header = document.querySelector('[data-site-header]');
    const toggle = header?.querySelector('[data-mobile-menu-toggle]');
    if (!toggle) return;

    const nav = document.getElementById(toggle.getAttribute('aria-controls'));
    if (!nav) return;

    const updateHeight = () => {
        document.documentElement.style.setProperty('--shop-header-height', `${header.offsetHeight}px`);
    };
    updateHeight();
    if ('ResizeObserver' in window) {
        new ResizeObserver(updateHeight).observe(header);
    }

    const mobile = window.matchMedia('(max-width: 48rem)');
    function setMenu(open) {
        header.classList.toggle('mobile-open', open);
        toggle.setAttribute('aria-expanded', String(open));
    }

    header.classList.add('menu-enhanced');
    toggle.addEventListener('click', () => setMenu(!header.classList.contains('mobile-open')));
    mobile.addEventListener('change', () => setMenu(false));
    header.addEventListener('keydown', event => {
        if (event.key !== 'Escape' || event.defaultPrevented || !mobile.matches ||
            !header.classList.contains('mobile-open') || !nav.contains(event.target) && event.target !== toggle) return;
        event.preventDefault();
        setMenu(false);
        toggle.focus();
    });
});
