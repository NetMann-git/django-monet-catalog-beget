document.addEventListener("submit", async (event) => {
    const form = event.target;
    if (!form.matches("[data-inventory-remove]")) return;

    const results = form.closest("[data-inventory-results]");
    const status = document.querySelector("[data-inventory-status]");
    if (!results || !status) return;
    event.preventDefault();
    if (results.getAttribute("aria-busy") === "true") return;

    const tableSelector = '[aria-label="Таблица экземпляров"]';
    const table = results.querySelector(tableSelector);
    const rowIndex = form.closest("tr").sectionRowIndex;
    const data = new URLSearchParams(new FormData(form));
    data.set("action", "remove_specimen");
    results.setAttribute("aria-busy", "true");
    status.hidden = true;

    try {
        const response = await fetch(form.action, {method: "POST", body: data});
        if (!response.ok || !response.redirected) throw new Error("Inventory delete failed");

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
        results.replaceWith(replacement);

        if (restoreFocus) {
            const rows = replacement.querySelectorAll("[data-inventory-remove]");
            const next = rows[Math.min(rowIndex, rows.length - 1)];
            (next?.closest("details")?.querySelector("summary") || replacement).focus({preventScroll: true});
        }
        replacement.querySelector(tableSelector)?.scrollTo({left: scrollLeft, top: scrollTop, behavior: "instant"});
        window.scrollTo({left: scrollX, top: scrollY, behavior: "instant"});
    } catch {
        status.textContent = "Не удалось обновить список. Обновите страницу, чтобы сверить результат удаления.";
        status.hidden = false;
    } finally {
        results.removeAttribute("aria-busy");
    }
});
