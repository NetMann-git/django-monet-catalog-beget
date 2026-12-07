(() => {
    const picker = document.querySelector('[data-coin-country-picker]');
    if (!picker) return;
    const search = picker.querySelector('[data-coin-country-search]');
    const input = search.querySelector('input');
    const empty = picker.querySelector('[data-coin-country-empty]');
    const normalize = value => value.toLocaleLowerCase('ru').replaceAll('ё', 'е').trim();
    const groups = Array.from(picker.querySelectorAll('[data-coin-continent]'), group => ({
        group,
        countries: Array.from(group.querySelectorAll('[data-coin-country]'), country => ({
            country, name: normalize(country.dataset.coinCountry),
        })),
    }));
    let previousOpen = null;

    input.addEventListener('input', () => {
        const query = normalize(input.value);
        if (query && !previousOpen) previousOpen = groups.map(({group}) => group.open);

        let found = false;
        for (const [index, {group, countries}] of groups.entries()) {
            let groupFound = false;
            for (const {country, name} of countries) {
                country.hidden = !name.includes(query);
                if (!country.hidden) groupFound = true;
            }
            group.hidden = !groupFound;
            if (query) group.open = groupFound;
            else if (previousOpen) group.open = previousOpen[index];
            if (groupFound) found = true;
        }

        if (!query) previousOpen = null;
        empty.hidden = found;
    });
    search.hidden = false;
})();
