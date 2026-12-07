(() => {
    const header = document.querySelector('.coin-home__header');
    const button = document.querySelector('.coin-home__back-top');
    if (!header || !button) return;

    function updateHeaderOffset() {
        const offset = Math.ceil(header.getBoundingClientRect().height) + 8;
        document.documentElement.style.setProperty('--coin-header-offset', `${offset}px`);
    }

    function updateButton() {
        button.hidden = window.scrollY < 320;
    }

    updateHeaderOffset();
    updateButton();
    if ('ResizeObserver' in window) {
        new ResizeObserver(updateHeaderOffset).observe(header);
    }
    window.addEventListener('scroll', updateButton, {passive: true});

    button.addEventListener('click', () => {
        header.querySelector('.coin-museum-brand')?.focus({preventScroll: true});
        const motionReduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        window.scrollTo({top: 0, behavior: motionReduced ? 'instant' : 'smooth'});
    });
})();
