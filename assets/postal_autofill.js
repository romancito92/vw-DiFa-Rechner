// Nur die PLZ-Ort-Liste durchsuchen. Erst die Auswahl wird an Streamlit gesendet.
function fold(text) {
    return text.toLowerCase().replaceAll("ß", "ss").replaceAll("ä", "ae")
        .replaceAll("ö", "oe").replaceAll("ü", "ue").replace(/\s+/g, " ").trim();
}

function directory(places) {
    return places.split("\n").map(label => {
        const town = fold(label.slice(6));
        return { label, town, plain: town.replace(/([aou])e/g, "$1") };
    });
}

function suggestions(rows, text, street) {
    const address = street && text.match(/^(.+,\s*|.+\s\d{1,4}[a-z]?\s+)([^,]*)$/i);
    const prefix = address ? address[1] : "";
    const query = fold(text.slice(prefix.length));
    if (query.length < 3) return { prefix, labels: [] };
    const pair = query.match(/^(\d{3,5})(?:\s+(.+))?$/);
    const reverse = query.match(/^(.+?)\s+(\d{3,5})$/);
    const code = pair?.[1] || reverse?.[2] || "";
    const name = pair ? pair[2] || "" : reverse?.[1] || query;
    const exact = [], partial = [];
    for (const { label, town, plain } of rows) {
        if (code && !label.startsWith(code)) continue;
        if (name && !town.startsWith(name) && !plain.startsWith(name)) continue;
        (name === town || name === plain ? exact : partial).push(label);
    }
    return { prefix, labels: exact.length ? exact : partial };
}

export default function ({ parentElement, data }) {
    const list = parentElement.querySelector("#vw-postal-list");
    if (!list?.showPopover) return;
    const rows = directory(data.places);
    const keys = [...data.addresses, ...data.postcodes];
    const events = new AbortController();
    const listen = (element, type, fn) =>
        element.addEventListener(type, fn, { capture: true, signal: events.signal });
    let input, prefix, active = -1;

    function close() {
        if (list.matches(":popover-open")) list.hidePopover();
        if (input) {
            for (const attr of ["role", "aria-expanded", "aria-autocomplete", "aria-controls", "aria-activedescendant"])
                input.removeAttribute(attr);
        }
        input = null;
        active = -1;
    }

    function position() {
        if (!input) return;
        const rect = input.getBoundingClientRect();
        const width = Math.min(Math.max(260, rect.width), window.innerWidth - 24);
        const below = window.innerHeight - rect.bottom;
        const above = below < 190 && rect.top > below;
        Object.assign(list.style, {
            width: width + "px",
            left: Math.max(12, Math.min(rect.left, window.innerWidth - width - 12)) + "px",
            top: above ? "auto" : (rect.bottom + 5) + "px",
            bottom: above ? (window.innerHeight - rect.top + 5) + "px" : "auto",
            maxHeight: Math.min(290, Math.max(64, (above ? rect.top : below) - 16)) + "px",
        });
    }

    function highlight(index) {
        list.children[active]?.setAttribute("aria-selected", "false");
        active = index;
        const item = list.children[index];
        item.setAttribute("aria-selected", "true");
        input.setAttribute("aria-activedescendant", item.id);
        item.scrollIntoView({ block: "nearest" });
    }

    function show(field) {
        if (!(field instanceof HTMLInputElement)) return;
        const fieldKey = keys.find(k => field.closest(".st-key-" + k));
        if (!fieldKey) return;
        close();
        const matches = suggestions(rows, field.value, data.addresses.includes(fieldKey));
        if (!matches.labels.length || matches.prefix + matches.labels[0] === field.value) return;
        input = field;
        prefix = matches.prefix;
        list.replaceChildren();
        for (const label of matches.labels) {
            const option = document.createElement("div");
            option.id = "vw-postal-" + list.childElementCount;
            option.setAttribute("role", "option");
            option.setAttribute("aria-selected", "false");
            option.dataset.label = label;
            const code = document.createElement("strong");
            code.textContent = label.slice(0, 5);
            option.append(code, label.slice(5));
            list.append(option);
        }
        input.setAttribute("role", "combobox");
        input.setAttribute("aria-controls", list.id);
        input.setAttribute("aria-autocomplete", "list");
        input.setAttribute("aria-expanded", "true");
        position();
        list.showPopover();
        list.scrollTop = 0;
        if (matches.labels.length === 1) highlight(0);
    }

    function pick(item) {
        if (!input || !item) return;
        const field = input;
        close();
        // Den nativen Eingabewert samt Streamlits Änderungsstatus übernehmen.
        field.setRangeText(prefix + item.dataset.label, 0, field.value.length, "end");
        field.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertReplacementText" }));
        field.blur();
    }

    listen(document, "input", e => { if (!e.isComposing) show(e.target); });
    listen(document, "focusin", e => show(e.target));
    listen(document, "focusout", e => { if (e.target === input) close(); });
    listen(document, "keydown", e => {
        if (!input || e.target !== input || e.isComposing) return;
        if (e.key === "Escape") close();
        else if (e.key === "ArrowDown") highlight((active + 1) % list.childElementCount);
        else if (e.key === "ArrowUp") highlight((active <= 0 ? list.childElementCount : active) - 1);
        else if (e.key === "Enter" && active >= 0) pick(list.children[active]);
        else return;
        e.preventDefault();
        e.stopPropagation();
    });
    listen(list, "mousedown", e => e.preventDefault());
    listen(list, "click", e => pick(e.target.closest('[role="option"]')));
    listen(window, "resize", position);
    listen(document, "scroll", e => { if (e.target !== list) position(); });
    return () => { events.abort(); close(); };
}
