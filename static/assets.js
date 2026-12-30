/**
 * Resolve relative local image/SVG references inside Markdown against the
 * current document path and Git revision without altering saved Markdown.
 */

const ASSET_EXT_RE = /\.(?:png|jpe?g|gif|webp|svg|bmp|ico|avif)$/i;
const SKIP_PREFIX_RE = /^(?:[a-z][a-z0-9+.-]*:|\/\/|#|\/api\/asset(?:[/?#]|$)|\/vendor\/)/i;

export function resolveRepoAssetUrl(rawSrc, docPath, ref = "WORKING") {
  if (!rawSrc || !docPath) return null;
  const trimmed = String(rawSrc).trim();
  if (!trimmed || SKIP_PREFIX_RE.test(trimmed)) return null;

  let pathPart = trimmed;
  let hash = "";
  const hashIdx = pathPart.indexOf("#");
  if (hashIdx >= 0) {
    hash = pathPart.slice(hashIdx);
    pathPart = pathPart.slice(0, hashIdx);
  }
  const queryIdx = pathPart.indexOf("?");
  if (queryIdx >= 0) {
    pathPart = pathPart.slice(0, queryIdx);
  }
  if (!pathPart) return null;

  let decoded;
  try {
    decoded = decodeURIComponent(pathPart);
  } catch {
    decoded = pathPart;
  }
  decoded = decoded.replace(/\\/g, "/");

  let stack;
  if (decoded.startsWith("/")) {
    stack = [];
  } else {
    const docParts = String(docPath).replace(/\\/g, "/").split("/").filter(Boolean);
    docParts.pop(); // drop the .md filename
    stack = docParts;
  }

  for (const seg of decoded.split("/")) {
    if (!seg || seg === ".") continue;
    if (seg === "..") {
      if (stack.length === 0) return null; // escapes repo root
      stack.pop();
    } else {
      stack.push(seg);
    }
  }

  const resolvedPath = stack.join("/");
  if (!resolvedPath || !ASSET_EXT_RE.test(resolvedPath)) return null;

  return `/api/asset?path=${encodeURIComponent(resolvedPath)}&ref=${encodeURIComponent(ref)}${hash}`;
}

export function rewriteLocalAssets(container, docPath, ref = "WORKING", { assetMap = null, onLoad = null } = {}) {
  if (!container || !docPath) return;
  const imgs = container.querySelectorAll("img");
  for (const img of imgs) {
    const rawSrc = img.getAttribute("src");
    const rawDataSrc = img.getAttribute("data-src");
    const candidate = rawSrc || rawDataSrc;
    if (!candidate) continue;

    const resolved = resolveRepoAssetUrl(candidate, docPath, ref);
    if (!resolved) continue;

    if (assetMap) {
      assetMap.set(resolved, candidate);
    }
    if (rawSrc !== resolved) {
      img.setAttribute("src", resolved);
    }
    if (rawDataSrc && rawDataSrc !== resolved) {
      img.setAttribute("data-src", resolved);
    }
    if (onLoad && !img.complete) {
      img.addEventListener("load", () => onLoad(), { once: true });
    }
  }
}
