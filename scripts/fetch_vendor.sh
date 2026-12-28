#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
VENDOR_DIR="${ROOT_DIR}/static/vendor"

VDITOR_VERSION="4.0.1"
DIFF2HTML_VERSION="3.8.32"

VDITOR_URL="https://registry.npmjs.org/vditor/-/vditor-${VDITOR_VERSION}.tgz"
DIFF2HTML_URL="https://registry.npmjs.org/diff2html/-/diff2html-${DIFF2HTML_VERSION}.tgz"

FORCE=0
if [[ "${1:-}" == "--force" ]]; then
  FORCE=1
fi

need_vditor=0
if [[ ${FORCE} -eq 1 ]] || \
   [[ ! -f "${VENDOR_DIR}/vditor/dist/index.min.js" ]] || \
   [[ ! -f "${VENDOR_DIR}/vditor/dist/js/lute/lute.min.js" ]] || \
   [[ ! -f "${VENDOR_DIR}/vditor/dist/js/mermaid/mermaid.min.js" ]]; then
  need_vditor=1
fi

need_diff2html=0
if [[ ${FORCE} -eq 1 ]] || \
   [[ ! -f "${VENDOR_DIR}/diff2html/diff2html.min.js" ]] || \
   [[ ! -f "${VENDOR_DIR}/diff2html/diff2html.min.css" ]]; then
  need_diff2html=1
fi

if [[ ${need_vditor} -eq 0 && ${need_diff2html} -eq 0 ]]; then
  echo "Vendor assets already present. Use --force to re-download."
  exit 0
fi

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "${TMP_DIR}"' EXIT

if [[ ${need_vditor} -eq 1 ]]; then
  echo "Fetching vditor@${VDITOR_VERSION}..."
  mkdir -p "${VENDOR_DIR}/vditor"
  curl -fsSL "${VDITOR_URL}" -o "${TMP_DIR}/vditor.tgz"
  rm -rf "${VENDOR_DIR}/vditor/dist"
  tar -xzf "${TMP_DIR}/vditor.tgz" -C "${TMP_DIR}" package/dist
  mv "${TMP_DIR}/package/dist" "${VENDOR_DIR}/vditor/dist"
  rm -rf "${TMP_DIR}/package"
  echo "Installed vditor dist to ${VENDOR_DIR}/vditor/dist"
fi

if [[ ${need_diff2html} -eq 1 ]]; then
  echo "Fetching diff2html@${DIFF2HTML_VERSION}..."
  mkdir -p "${VENDOR_DIR}/diff2html"
  curl -fsSL "${DIFF2HTML_URL}" -o "${TMP_DIR}/diff2html.tgz"
  tar -xzf "${TMP_DIR}/diff2html.tgz" -C "${TMP_DIR}" \
    package/bundles/js/diff2html.min.js \
    package/bundles/css/diff2html.min.css
  mv "${TMP_DIR}/package/bundles/js/diff2html.min.js" "${VENDOR_DIR}/diff2html/diff2html.min.js"
  mv "${TMP_DIR}/package/bundles/css/diff2html.min.css" "${VENDOR_DIR}/diff2html/diff2html.min.css"
  rm -rf "${TMP_DIR}/package"
  echo "Installed diff2html bundles to ${VENDOR_DIR}/diff2html"
fi

echo "Done fetching vendor assets."
