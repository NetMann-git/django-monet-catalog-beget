const inventoryPhotoUrls = new WeakMap();

document.addEventListener("change", (event) => {
    const input = event.target;
    if (!input.matches('[data-inventory-photos] input[type="file"]')) return;
    const preview = input.parentElement.querySelector("[data-photo-preview]");
    const existing = input.parentElement.querySelector("[data-existing-photo]");
    if (inventoryPhotoUrls.has(input)) URL.revokeObjectURL(inventoryPhotoUrls.get(input));

    const file = input.files[0];
    if (file) {
        const url = URL.createObjectURL(file);
        inventoryPhotoUrls.set(input, url);
        preview.src = url;
    } else {
        inventoryPhotoUrls.delete(input);
        preview.removeAttribute("src");
    }
    preview.hidden = !file;
    if (existing) existing.hidden = Boolean(file);
});

document.addEventListener("submit", async (event) => {
    const form = event.target;
    const uploading = form.matches("[data-inventory-photos]");
    if (!uploading && !form.matches("[data-inventory-remove]")) return;

    const results = form.closest("[data-inventory-results]");
    const status = uploading ? form.querySelector("[data-inventory-photo-status]")
        : document.querySelector("[data-inventory-status]");
    if (!results || !status) return;
    event.preventDefault();
    if (results.getAttribute("aria-busy") === "true") return;

    const tableSelector = '[aria-label="Таблица экземпляров"]';
    const table = results.querySelector(tableSelector);
    const rowIndex = form.closest("tr").sectionRowIndex;
    const fields = new FormData(form);
    const data = uploading ? fields : new URLSearchParams(fields);
    if (!uploading) data.set("action", "remove_specimen");
    results.setAttribute("aria-busy", "true");
    status.hidden = true;

    try {
        const response = await fetch(form.action, {method: "POST", body: data});
        if (uploading && response.status === 422) {
            const errors = document.createElement("template");
            errors.innerHTML = await response.text();
            status.textContent = errors.content.querySelector("[data-inventory-photo-errors]")?.textContent.trim()
                || "Проверьте выбранные фотографии.";
            status.hidden = false;
            return;
        }
        if (!response.ok || !response.redirected) throw new Error("Inventory update failed");

        const template = document.createElement("template");
        template.innerHTML = await response.text();
        const replacement = template.content.querySelector("[data-inventory-results]");
        if (!replacement) throw new Error("Missing inventory results");

        const {scrollX, scrollY} = window;
        const {scrollLeft, scrollTop} = table;
        const restoreFocus = form.contains(document.activeElement);
        const monthlyOpen = results.querySelector("[data-inventory-monthly]")?.open;
        const monthly = replacement.querySelector("[data-inventory-monthly]");
        if (monthly && monthlyOpen) monthly.open = true;
        results.querySelectorAll('[data-inventory-photos] input[type="file"]').forEach((input) => {
            if (inventoryPhotoUrls.has(input)) URL.revokeObjectURL(inventoryPhotoUrls.get(input));
        });
        results.replaceWith(replacement);

        if (restoreFocus) {
            const rows = replacement.querySelectorAll(uploading ? "[data-inventory-photos]" : "[data-inventory-remove]");
            const next = rows[Math.min(rowIndex, rows.length - 1)];
            (next?.closest("details")?.querySelector("summary") || replacement).focus({preventScroll: true});
        }
        replacement.querySelector(tableSelector)?.scrollTo({left: scrollLeft, top: scrollTop, behavior: "instant"});
        window.scrollTo({left: scrollX, top: scrollY, behavior: "instant"});
    } catch {
        status.textContent = uploading
            ? "Не удалось обновить список. Проверьте, сохранились ли фотографии, и повторите при необходимости."
            : "Не удалось обновить список. Обновите страницу, чтобы сверить результат удаления.";
        status.hidden = false;
    } finally {
        results.removeAttribute("aria-busy");
    }
});
