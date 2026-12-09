(() => {
    document.documentElement.lang = "pt-BR";
    if (document.documentElement.dataset.ramInterface) return;
    document.documentElement.dataset.ramInterface = "1";
    const uploadLabels = {
        "Browse files": "Selecionar arquivos",
        "Browse file": "Selecionar arquivo",
        "Drag and drop files here": "Arraste os arquivos até aqui",
        "Drag and drop a file here": "Arraste um arquivo até aqui",
        "Drag and drop directories here": "Arraste as pastas até aqui",
    };
    function bindSupervisorFields() {
        const keys = new Set();
        for (const binding of document.querySelectorAll(".ram-edit-binding")) {
            const { ramWidget, ramEdit, ramField, ramLabel } = binding.dataset;
            keys.add(ramWidget);
            const wrapper = document.querySelector(`.${CSS.escape(`st-key-${ramWidget}`)}`);
            const label = wrapper?.querySelector('[data-testid="stWidgetLabel"]');
            if (!label) continue;
            let pencil = wrapper.querySelector(`.ram-field-pencil[data-ram-widget="${CSS.escape(ramWidget)}"]`);
            if (!pencil) {
                pencil = document.createElement("a");
                pencil.className = "ram-field-pencil";
                pencil.dataset.ramWidget = ramWidget;
                const icon = document.createElement("span");
                icon.className = "ram-icon ram-icon-edit";
                icon.setAttribute("aria-hidden", "true");
                pencil.append(icon);
                label.after(pencil);
            }
            const url = new URL(location.href);
            url.searchParams.set("objeto", ramEdit);
            url.searchParams.set("elemento", ramField);
            pencil.href = url.href;
            pencil.setAttribute("aria-label", `Editar ${ramLabel.replace(/\s*\*$/, "")}`);
        }
        for (const pencil of document.querySelectorAll(".ram-field-pencil")) {
            if (!keys.has(pencil.dataset.ramWidget)) pencil.remove();
        }
    }
    document.addEventListener("click", event => {
        const label = event.target.closest('[data-testid="stWidgetLabel"]');
        const pencil = label?.nextElementSibling;
        if (!pencil?.classList.contains("ram-field-pencil")) return;
        event.preventDefault();
        event.stopPropagation();
        location.assign(pencil.href);
    }, true);
    function localize() {
        document.querySelector("title")?.setAttribute("translate", "no");
        for (const [selector, label] of [
            ['[data-testid="stExpandSidebarButton"]', "Abrir menu"],
            ['[data-testid="stSidebarCollapseButton"] button', "Recolher menu"],
        ]) {
            const button = document.querySelector(selector);
            if (button?.getAttribute("aria-label") !== label) button?.setAttribute("aria-label", label);
        }
        for (const zone of document.querySelectorAll('[data-testid="stFileUploaderDropzone"]')) {
            const walker = document.createTreeWalker(zone, NodeFilter.SHOW_TEXT);
            while (walker.nextNode()) {
                const node = walker.currentNode;
                const value = uploadLabels[node.nodeValue] || node.nodeValue.replace(/\bper file\b/, "por arquivo");
                if (value !== node.nodeValue) node.nodeValue = value;
            }
        }
        bindSupervisorFields();
    }
    localize();
    let scheduled = false;
    new MutationObserver(() => {
        if (scheduled) return;
        scheduled = true;
        requestAnimationFrame(() => {
            localize();
            scheduled = false;
        });
    }).observe(document.body, {childList: true, subtree: true});
})();
