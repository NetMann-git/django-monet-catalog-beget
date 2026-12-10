const collectionFilters = document.querySelector("[data-collection-filters]");

collectionFilters?.addEventListener("change", (event) => {
    if (event.target instanceof HTMLSelectElement) {
        collectionFilters.requestSubmit();
    }
});
