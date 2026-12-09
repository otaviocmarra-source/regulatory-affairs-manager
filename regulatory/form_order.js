export default function ({ parentElement, data, setTriggerValue }) {
    const list = parentElement.querySelector("ol");
    const rows = data?.rows || [];
    list.replaceChildren();
    let dragged = null;

    function reorder(from, to) {
        if (from === to || from < 0 || to < 0 || to >= rows.length) return;
        const next = [...rows];
        next.splice(to, 0, next.splice(from, 1)[0]);
        setTriggerValue("order", next.map(row => row.id));
    }

    rows.forEach((row, index) => {
        const element = document.createElement("li");
        element.draggable = true;
        const label = document.createElement("span");
        label.textContent = row.title;
        element.append(label);
        element.addEventListener("dragstart", event => {
            dragged = index;
            event.dataTransfer.effectAllowed = "move";
            event.dataTransfer.setData("text/plain", row.id);
        });
        element.addEventListener("dragover", event => {
            event.preventDefault();
            event.dataTransfer.dropEffect = "move";
        });
        element.addEventListener("drop", event => {
            event.preventDefault();
            if (dragged !== null) reorder(dragged, index);
            dragged = null;
        });
        for (const [offset, symbol, direction] of [[-1, "↑", "para cima"], [1, "↓", "para baixo"]]) {
            const button = document.createElement("button");
            button.type = "button";
            button.textContent = symbol;
            button.setAttribute("aria-label", `Mover ${row.title} ${direction}`);
            button.disabled = index + offset < 0 || index + offset >= rows.length;
            button.addEventListener("click", () => reorder(index, index + offset));
            element.append(button);
        }
        list.append(element);
    });
}
