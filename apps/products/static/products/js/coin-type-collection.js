document.addEventListener("submit", async (event) => {
    const form = event.target;
    const controls = form.closest("[data-type-collection-controls]");
    if (!controls) return;
    event.preventDefault();
    if (controls.getAttribute("aria-busy") === "true") return;

    const row = controls.closest("tr");
    const table = row.closest(".coin-detail__table");
    const status = row.querySelector("[data-type-collection-status]");
    const data = new FormData(form, event.submitter ?? undefined);
    const removing = data.get("action") === "remove_specimen";
    controls.setAttribute("aria-busy", "true");
    status.hidden = true;

    try {
        const response = await fetch(form.action, {
            method: "POST",
            body: data,
            headers: {"X-Collection-Fragment": "type"},
            redirect: "error",
        });
        if (!response.ok || response.headers.get("X-Collection-Fragment") !== "type") {
            throw new Error("Unexpected collection response");
        }

        const template = document.createElement("template");
        template.innerHTML = await response.text();
        const replacement = template.content.querySelector("[data-type-collection-controls]");
        if (!replacement) throw new Error("Missing collection controls");

        const {scrollX, scrollY} = window;
        const {scrollLeft, scrollTop} = table;
        const restoreFocus = controls.contains(document.activeElement);
        controls.replaceWith(replacement);
        if (restoreFocus) {
            const target = removing && replacement.querySelector("summary");
            (target || replacement.querySelector("button"))?.focus({preventScroll: true});
        }
        table.scrollTo({left: scrollLeft, top: scrollTop, behavior: "instant"});
        window.scrollTo({left: scrollX, top: scrollY, behavior: "instant"});
    } catch {
        status.textContent = "Не удалось обновить коллекцию. Проверьте соединение и повторите действие.";
        status.hidden = false;
    } finally {
        controls.removeAttribute("aria-busy");
    }
});
