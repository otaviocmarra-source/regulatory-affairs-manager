export default function ({ parentElement, data, setStateValue }) {
    const board = parentElement.querySelector(".board");
    const items = data?.items || [];
    board.replaceChildren();
    let dragged = null;
    const move = (from, to) => {
        if (from === to || from < 0 || to < 0 || to >= items.length) return;
        const order = items.map(item => item.id);
        order.splice(to, 0, order.splice(from, 1)[0]);
        setStateValue("action", {move: order, stamp: Date.now()});
    };
    for (const [index, item] of items.entries()) {
        const tile = document.createElement("li");
        tile.style.gridColumn = `span ${item.units}`;
        tile.draggable = true;
        tile.dataset.field = item.id;
        tile.className = item.active ? "tile" : "tile inactive";
        if (data.selected === item.id) tile.classList.add("selected");
        const pick = document.createElement("button");
        pick.type = "button";
        pick.className = "pick";
        pick.setAttribute("aria-label", `Editar ${item.title}`);
        const title = document.createElement("strong");
        title.textContent = item.title;
        const detail = document.createElement("small");
        detail.textContent = item.detail;
        pick.append(title, detail);
        pick.addEventListener("click", () => setStateValue("action", {select: item.id, stamp: Date.now()}));
        tile.append(pick);
        const actions = document.createElement("div");
        actions.className = "actions";
        for (const [offset, symbol, name] of [[-1, "↑", "para cima"], [1, "↓", "para baixo"]]) {
            const button = document.createElement("button");
            button.type = "button";
            button.textContent = symbol;
            button.setAttribute("aria-label", `Mover ${item.title} ${name}`);
            button.disabled = index + offset < 0 || index + offset >= items.length;
            button.onclick = () => move(index, index + offset);
            actions.append(button);
        }
        tile.append(actions);
        tile.ondragstart = event => {
            dragged = index;
            event.dataTransfer.effectAllowed = "move";
            event.dataTransfer.setData("text/plain", item.id);
        };
        tile.ondragover = event => {
            event.preventDefault();
            event.dataTransfer.dropEffect = "move";
        };
        tile.ondrop = event => {
            event.preventDefault();
            if (dragged !== null) move(dragged, index);
            dragged = null;
        };
        tile.ondragend = () => { dragged = null; };
        board.append(tile);
    }
}
