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

// Keep the source of off-screen diagrams in the DOM, but defer SVG layout.
// Share one observer across both sides of a diff. A small eager budget keeps
// short documents immediate, including diagrams below the fold.
let mounted = 0;
const nearby = new Set();
// Keep a small back-scroll buffer. Offscreen hosts retain the source and
// measured height, but release the SVG and Pele's ResizeObserver.
const offscreen = new Set();
const offscreenLimit = 8;
let pendingFrame = 0;
function drawNearby() {
  pendingFrame = 0;
  const start = performance.now();
  for (const host of nearby) {
    nearby.delete(host);
    if (host.isConnected) host.draw();
    if (performance.now() - start > 10) break;
  }
  if (nearby.size) pendingFrame = requestAnimationFrame(drawNearby);
}
function onVisibility(entries) {
  for (const { target, isIntersecting, boundingClientRect } of entries) {
    if (!target.isConnected) continue;
    if (isIntersecting) {
      offscreen.delete(target);
      if (!target.diagram) nearby.add(target);
    } else {
      nearby.delete(target);
      if (target.diagram) {
        if (boundingClientRect.height) target.lastHeight = boundingClientRect.height;
        offscreen.add(target);
      }
    }
  }
  for (const host of offscreen) {
    if (offscreen.size <= offscreenLimit) break;
    offscreen.delete(host);
    host.release();
    host.placeholder();
  }
  if (nearby.size && !pendingFrame) pendingFrame = requestAnimationFrame(drawNearby);
}
function makeObserver(root) {
  return typeof IntersectionObserver === "undefined" ? null :
    new IntersectionObserver(onVisibility, { root, rootMargin: "900px 0px" });
}
const diffArea = document.getElementById("diff-scroll-area");
const diffObserver = makeObserver(diffArea);
const editorObserver = makeObserver(null);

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
    this.observer = diffArea.contains(this) ? diffObserver : editorObserver;
    if (this.observer && mounted >= 4) this.placeholder();
    else this.draw();
    this.observer?.observe(this);
  }

  placeholder() {
    this.setAttribute("data-pending", "");
    if (this.lastHeight) this.style.height = this.lastHeight + "px";
    this.replaceChildren();
  }

  draw() {
    this.removeAttribute("data-pending");
    this.style.removeProperty("height");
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

    mounted++;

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
    this.observer?.unobserve(this);
    nearby.delete(this);
    offscreen.delete(this);
    this.release();
  }

  release() {
    if (this.diagram) {
      this.diagram.destroy();
      this.diagram = null;
      mounted--;
    }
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
