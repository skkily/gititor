#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

REMOTE="origin"
BRANCH=""
RUN_TESTS=1
DRY_RUN=0
COMMIT_MSG=""

usage() {
  cat <<'EOF'
Usage: ./scripts/push_github.sh [options] [commit message]

Options:
  --remote <name>   Git remote name (default: origin)
  --branch <name>   Target branch name (default: current branch)
  --no-test         Skip running unit tests before pushing
  --dry-run         Run checks and preview actions without committing or pushing
  -h, --help        Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --remote)
      [[ $# -ge 2 ]] || { echo "Error: --remote requires a value" >&2; exit 2; }
      REMOTE="$2"
      shift 2
      ;;
    --branch)
      [[ $# -ge 2 ]] || { echo "Error: --branch requires a value" >&2; exit 2; }
      BRANCH="$2"
      shift 2
      ;;
    --no-test)
      RUN_TESTS=0
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    --)
      shift
      if [[ $# -gt 0 ]]; then
        COMMIT_MSG="$*"
      fi
      break
      ;;
    -*)
      echo "Error: unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
    *)
      if [[ -z "${COMMIT_MSG}" ]]; then
        COMMIT_MSG="$1"
      else
        COMMIT_MSG="${COMMIT_MSG} $1"
      fi
      shift
      ;;
  esac
done

cd "${ROOT_DIR}"

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "Error: not inside a Git repository: ${ROOT_DIR}" >&2
  exit 1
fi

if [[ -z "${BRANCH}" ]]; then
  BRANCH="$(git branch --show-current)"
fi
if [[ -z "${BRANCH}" ]]; then
  echo "Error: detached HEAD; specify --branch <name>" >&2
  exit 1
fi

echo "==> Checking whitespace / conflict markers (git diff --check)"
git diff --check

if [[ ${RUN_TESTS} -eq 1 ]]; then
  echo "==> Running unit tests"
  TEST_LOG="$(mktemp -t gititor_push_test.XXXXXX.log)"
  if ! python3 -m unittest discover -s tests -v >"${TEST_LOG}" 2>&1; then
    echo "Tests failed (full log: ${TEST_LOG}):" >&2
    tail -n 50 "${TEST_LOG}" >&2
    exit 1
  fi
  tail -n 5 "${TEST_LOG}"
  rm -f "${TEST_LOG}"
fi

STATUS_OUT="$(git status --porcelain)"
HAS_CHANGES=0
if [[ -n "${STATUS_OUT}" ]]; then
  HAS_CHANGES=1
fi

AHEAD_COUNT=0
if git rev-parse --verify "${REMOTE}/${BRANCH}" >/dev/null 2>&1; then
  AHEAD_COUNT="$(git rev-list --count "${REMOTE}/${BRANCH}..HEAD")"
else
  AHEAD_COUNT=1
fi

if [[ ${HAS_CHANGES} -eq 0 && "${AHEAD_COUNT}" -eq 0 ]]; then
  echo "Nothing to commit or push."
  exit 0
fi

if [[ ${HAS_CHANGES} -eq 1 ]]; then
  if [[ -z "${COMMIT_MSG}" ]]; then
    COMMIT_MSG="chore: sync $(date '+%Y-%m-%d %H:%M')"
  fi
  echo "==> Uncommitted changes:"
  git status --short
  if [[ ${DRY_RUN} -eq 1 ]]; then
    echo "[dry-run] Would run: git add -A && git commit -m \"${COMMIT_MSG}\""
  else
    git add -A
    git diff --cached --check
    git commit -m "${COMMIT_MSG}"
  fi
else
  echo "==> Working tree clean (${AHEAD_COUNT} commit(s) ahead of ${REMOTE}/${BRANCH})"
fi

if [[ ${DRY_RUN} -eq 1 ]]; then
  echo "[dry-run] Would push to ${REMOTE} ${BRANCH}"
  exit 0
fi

echo "==> Pushing to ${REMOTE} ${BRANCH}"
REMOTE_URL="$(git remote get-url "${REMOTE}" 2>/dev/null || true)"
if ! git push -u "${REMOTE}" "${BRANCH}"; then
  if [[ "${REMOTE_URL}" == git@github.com:* ]]; then
    echo "==> Retrying push over GitHub SSH port 443"
    GIT_SSH_COMMAND="ssh -o HostName=ssh.github.com -o Port=443" git push -u "${REMOTE}" "${BRANCH}"
  else
    exit 1
  fi
fi

LOCAL_SHA="$(git rev-parse HEAD)"
echo "==> Local HEAD:  ${LOCAL_SHA}"
REMOTE_LINE="$(git ls-remote "${REMOTE}" "refs/heads/${BRANCH}" || true)"
echo "==> Remote ref:  ${REMOTE_LINE:-'(unable to verify)'}"
if [[ -n "${REMOTE_LINE}" && "${REMOTE_LINE}" != "${LOCAL_SHA}"* ]]; then
  echo "Warning: remote ref does not match local HEAD!" >&2
  exit 1
fi
echo "==> Push complete."
