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
