import { t } from "/i18n.js";

const options = {
  fontSize: 14,
  config: {
    flowchart: { rankSpacing: 18, nodeSpacing: 24, wrappingWidth: 280, padding: 6 },
    sequence: { messageMargin: 29, actorMargin: 28, boxMargin: 8, height: 36 },
  },
};

const viewer = document.getElementById("diagram-viewer");
const canvas = viewer.querySelector(".diagram-canvas");
const sizeButton = document.getElementById("diagram-size");

function setFit(fit) {
  canvas.classList.toggle("fit", fit);
  sizeButton.textContent = fit ? t("diff.actualSize") : t("diff.fitDiagram");
  canvas.scrollTo(0, 0);
}

sizeButton.addEventListener("click", () => setFit(!canvas.classList.contains("fit")));
viewer.addEventListener("click", (event) => {
  if (event.target === viewer) viewer.close();
});
viewer.addEventListener("close", () => canvas.replaceChildren());

function enlarge(source) {
  if (viewer.open) return;
  // Lay out the original source again, independent of the narrow split pane.
  const diagram = window.pele.render(source, {
    ...options,
    fontFamily: getComputedStyle(canvas).fontFamily,
    idPrefix: "diagram-viewer",
  });
  canvas.innerHTML = diagram.svg;
  viewer.showModal();
  setFit(diagram.width <= canvas.clientWidth && diagram.height <= canvas.clientHeight);
}

// Vditor inserts the returned markup into both editor previews and static diffs.
// Mount only once the host has a real width, and release Pele's observers when
// Vditor replaces the preview or a diff is discarded.
class GititorDiagram extends HTMLElement {
  connectedCallback() {
    if (!this.hasAttribute("data-source")) return;
    if (!window.pele) {
      this.textContent = t("diff.missingPele");
      return;
    }
    const plot = document.createElement("span");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "diagram-enlarge";
    button.title = t("diff.openDiagram");
    button.setAttribute("aria-label", button.title);
    button.textContent = "⤢";
    button.hidden = true;
    this.replaceChildren(plot, button);

    const source = this.dataset.source;
    this.diagram = window.pele.mount(plot, source, {
      ...options,
      zoom: false,
      onRender: () => { button.hidden = false; },
      onError: () => { button.hidden = true; },
    });

    // Keep the normal click-to-edit gesture in IR and WYSIWYG.
    button.onmousedown = (event) => event.preventDefault();
    button.onclick = (event) => {
      event.stopPropagation();
      enlarge(source);
    };
    if (!this.closest(".vditor-ir__preview, .vditor-wysiwyg__preview")) {
      plot.onclick = (event) => {
        if (!button.hidden && !event.target.closest("a")) enlarge(source);
      };
    }
  }

  disconnectedCallback() {
    this.diagram?.destroy();
  }
}

customElements.define("gititor-diagram", GititorDiagram);

// Vditor 4.0.1 handles mermaid before it checks customRenders.
// Serialize through the DOM so quotes and markup in user labels stay data.
window.mermaid = {
  initialize() {},
  render(_id, source) {
    const host = document.createElement("gititor-diagram");
    host.dataset.source = source;
    return { svg: host.outerHTML };
  },
};
