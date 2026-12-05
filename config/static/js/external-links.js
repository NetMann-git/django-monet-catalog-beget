(() => {
    const selector = 'a[href], area[href]';
    const originalTargets = new WeakMap();
    const siteHost = window.location.hostname.replace(/^www\./, '');

    function updateLink(link) {
        const href = link.getAttribute('href');
        let url;
        try {
            url = href && new URL(href, document.baseURI);
        } catch {
            // A malformed URL cannot point to an external site.
        }
        const external = url && ['http:', 'https:'].includes(url.protocol)
            && url.hostname.replace(/^www\./, '') !== siteHost;

        if (external) {
            if (!originalTargets.has(link)) {
                originalTargets.set(link, {
                    target: link.getAttribute('target'),
                    addedNoopener: !link.relList.contains('noopener'),
                });
            }
            link.setAttribute('target', '_blank');
            link.relList.add('noopener');
        } else if (originalTargets.has(link)) {
            const original = originalTargets.get(link);
            originalTargets.delete(link);
            if (original.target === null) {
                link.removeAttribute('target');
            } else {
                link.setAttribute('target', original.target);
            }
            if (original.addedNoopener) {
                link.relList.remove('noopener');
            }
        }
    }

    document.querySelectorAll(selector).forEach(updateLink);
    new MutationObserver((changes) => {
        for (const change of changes) {
            if (change.type === 'attributes') {
                if (change.target.matches('a, area')) {
                    updateLink(change.target);
                }
                continue;
            }

            for (const node of change.addedNodes) {
                if (node.nodeType !== Node.ELEMENT_NODE) {
                    continue;
                }
                if (node.matches(selector)) {
                    updateLink(node);
                }
                node.querySelectorAll(selector).forEach(updateLink);
            }
        }
    }).observe(document.body, {
        subtree: true,
        childList: true,
        attributes: true,
        attributeFilter: ['href'],
    });
})();
