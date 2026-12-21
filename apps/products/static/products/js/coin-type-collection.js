document.addEventListener("submit", async (event) => {
    const form = event.target;
    const controls = form.closest("[data-type-collection-controls]");
    if (!controls) return;
    event.preventDefault();
    if (controls.getAttribute("aria-busy") === "true") return;

    const row = controls.closest("tr");
    const table = row.closest(".coin-detail__table");
    const status = row.querySelector("[data-type-collection-status]");
    const data = new URLSearchParams(new FormData(form));
    if (event.submitter?.name === "action") data.set("action", event.submitter.value);
    const wishing = ["wish", "unwish"].includes(data.get("action"));
    data.set("response", "collection_controls");
    const removing = data.get("action") === "remove_specimen";
    const specimenField = removing ? form.querySelector('[name="specimen_id"]:checked, input[type="hidden"][name="specimen_id"]') : null;
    const specimenUrl = specimenField?.dataset.specimenUrl;
    const actionUrl = specimenUrl || form.getAttribute("action");
    if (specimenUrl) data.set("action", "remove");
    controls.setAttribute("aria-busy", "true");
    status.hidden = true;

    try {
        const response = await fetch(actionUrl, {
            method: "POST",
            body: data,
            headers: {"X-Collection-Fragment": "type"},
        });
        if (!response.ok) {
            status.textContent = response.status === 403
                ? "Обновите страницу и повторите действие."
                : response.status === 404
                    ? "Сервер вернул 404 для " + new URL(actionUrl, location.href).pathname + "."
                    : "Сервер не смог обновить коллекцию. Обновите страницу перед повтором.";
            if (response.status === 404 && specimenUrl) {
                const link = document.createElement("a");
                link.href = specimenUrl;
                link.textContent = "Открыть карточку экземпляра";
                status.append(" ", link);
            }
            status.hidden = false;
            return;
        }

        const template = document.createElement("template");
        template.innerHTML = await response.text();
        // An older server may respond with a redirect to the complete type page.
        const returnedRow = template.content.getElementById(row.id);
        const replacement = response.redirected
            ? returnedRow?.querySelector("[data-type-collection-controls]")
            : template.content.querySelector("[data-type-collection-controls]");
        if (!replacement) throw new Error("Missing collection controls");

        const {scrollX, scrollY} = window;
        const {scrollLeft, scrollTop} = table;
        const restoreFocus = controls.contains(document.activeElement);
        controls.replaceWith(replacement);
        if (restoreFocus) {
            const target = wishing ? replacement.querySelector(".coin-collection__wish") : removing && replacement.querySelector("summary");
            (target || replacement.querySelector("button"))?.focus({preventScroll: true});
        }
        table.scrollTo({left: scrollLeft, top: scrollTop, behavior: "instant"});
        window.scrollTo({left: scrollX, top: scrollY, behavior: "instant"});
    } catch {
        status.textContent = "Не удалось получить состояние коллекции. Обновите страницу перед повтором.";
        status.hidden = false;
    } finally {
        controls.removeAttribute("aria-busy");
    }
});
