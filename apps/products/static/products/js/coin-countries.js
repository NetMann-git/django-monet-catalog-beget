const continentLinks = Array.from(document.querySelectorAll('.coin-continent-nav a'));

function highlightContinent() {
    const current = continentLinks.find(link => link.hash === location.hash) || continentLinks[0];
    for (const link of continentLinks) {
        if (link === current) link.setAttribute('aria-current', 'location');
        else link.removeAttribute('aria-current');
    }
}

for (const button of document.querySelectorAll('[data-directory-more]')) {
    const remaining = button.closest('section').querySelectorAll('[data-directory-extra]');
    if (!remaining.length) continue;

    function displayRemaining() {
        for (const item of remaining) item.hidden = false;
        button.hidden = true;
    }

    function revealLinkedCountry() {
        const linked = [...remaining].find(item => '#' + item.id === location.hash);
        if (!linked?.hidden) return;
        displayRemaining();
        linked.scrollIntoView();
    }

    for (const item of remaining) item.hidden = true;
    button.hidden = false;
    button.addEventListener('click', () => {
        displayRemaining();
        remaining[0].querySelector('summary').focus();
    }, {once: true});
    window.addEventListener('hashchange', revealLinkedCountry);
    revealLinkedCountry();
}

highlightContinent();
window.addEventListener('hashchange', highlightContinent);
