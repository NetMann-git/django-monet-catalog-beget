document.addEventListener("change", (event) => {
    if (event.target.matches('select, input[type="checkbox"]')) {
        event.target.closest("[data-collection-filters]")?.requestSubmit();
    }
});

const collectionNotice = document.querySelector("[data-collection-notice]");
const actionMessages = {
    add: "Экземпляр добавлен.",
    remove_specimen: "Экземпляр удалён.",
    purchase: "Покупка записана.",
    wish: "Отмечено «Хочу».",
    unwish: "Отметка «Хочу» снята.",
};
let savingCollection = false;

document.addEventListener("submit", async (event) => {
    const form = event.target;
    const button = event.submitter;
    if (!form.matches("[data-collection-action]") || !button) return;
    event.preventDefault();
    if (savingCollection) return;

    const checklist = form.closest("[data-collection-checklist]");
    const rowId = form.closest("tr").id;
    const data = new FormData(form);
    data.set(button.name, button.value);
    const buttons = checklist.querySelectorAll("[data-collection-action] button");
    savingCollection = true;
    checklist.setAttribute("aria-busy", "true");
    buttons.forEach(control => control.setAttribute("aria-disabled", "true"));
    collectionNotice.textContent = "";

    try {
        const response = await fetch(form.getAttribute("action"), {
            method: "POST",
            body: data,
            headers: {"X-Collection-Fragment": "1"},
            redirect: "error",
        });
        const invalid = response.status === 422;
        if ((!response.ok && !invalid) || response.headers.get("X-Collection-Fragment") !== "1") {
            throw new Error("Unexpected collection response");
        }

        const html = document.createElement("template");
        html.innerHTML = await response.text();
        const updated = html.content.querySelector("[data-collection-checklist]");
        if (!updated) throw new Error("Missing collection checklist");

        const scroll = window.scrollY;
        const tableScroll = checklist.querySelector("[data-collection-table]")?.scrollLeft ?? 0;
        const returnFocus = form.contains(document.activeElement);
        checklist.replaceWith(updated);
        const table = updated.querySelector("[data-collection-table]");
        if (table) table.scrollLeft = tableScroll;
        if (updated.matches("[data-collection-entry]") && button.value === "add") {
            const query = updated.querySelector("[data-coin-query]");
            query.focus({preventScroll: true});
            query.select();
            query.scrollIntoView({block: "nearest"});
        } else if (returnFocus) {
            const row = document.getElementById(rowId);
            const target = row?.querySelector('[aria-invalid="true"], [aria-pressed]')
                ?? row?.querySelector("[data-collection-action] button") ?? updated.querySelector("select");
            target?.focus({preventScroll: true});
        }
        if (!updated.matches("[data-collection-entry]") || button.value !== "add") {
            window.scrollTo(window.scrollX, scroll);
        }
        if (response.headers.get("X-Collection-Count-Changed") === "1") {
            collectionNotice.textContent = "Число экземпляров уже изменилось. Проверьте строку выпуска.";
        } else {
            collectionNotice.textContent = invalid ? "Проверьте поля покупки." : actionMessages[button.value];
        }
    } catch {
        collectionNotice.textContent = "Не удалось обновить список. Повторите действие.";
    } finally {
        checklist.removeAttribute("aria-busy");
        buttons.forEach(control => control.removeAttribute("aria-disabled"));
        savingCollection = false;
    }
});
