#!/usr/bin/env bash
#
# Publish this repository to GitHub as a public repo.
#
# Idempotent: safe to run more than once. It creates the remote repo only if it
# does not already exist, points the local "origin" at it, and pushes "main".
#
# The access token is read from ~/.config/gh_push_token and is never printed.
#
# Usage:
#   scripts/publish.sh
#
set -euo pipefail

echo "disabled: public release is owner-controlled" >&2
echo "run the test suite and review branch diff manually" >&2
exit 2

OWNER="EdgeF-4"
REPO="wearable-ingest"
DESCRIPTION="Wearable data ingestion: ack-fast webhook, durable queue, idempotent worker, multi-provider normalizer to one common schema."
TOKEN_FILE="${HOME}/.config/gh_push_token"
BRANCH="main"

die() { echo "error: $*" >&2; exit 1; }

command -v git >/dev/null 2>&1 || die "git is required"
command -v curl >/dev/null 2>&1 || die "curl is required"
[ -f "${TOKEN_FILE}" ] || die "token file not found at ${TOKEN_FILE}"

TOKEN="$(tr -d ' \t\r\n' < "${TOKEN_FILE}")"
[ -n "${TOKEN}" ] || die "token file ${TOKEN_FILE} is empty"

API="https://api.github.com"
AUTH_HEADER="Authorization: token ${TOKEN}"

# 1. Create the public repo only if it is not already there.
existing_status="$(curl -s -o /dev/null -w '%{http_code}' \
  -H "${AUTH_HEADER}" "${API}/repos/${OWNER}/${REPO}")"

if [ "${existing_status}" = "200" ]; then
  echo "repo ${OWNER}/${REPO} already exists; skipping creation"
elif [ "${existing_status}" = "404" ]; then
  echo "creating public repo ${OWNER}/${REPO}"
  create_status="$(curl -s -o /tmp/publish_create_resp.json -w '%{http_code}' \
    -X POST -H "${AUTH_HEADER}" \
    "${API}/user/repos" \
    -d "{\"name\":\"${REPO}\",\"description\":\"${DESCRIPTION}\",\"private\":false}")"
  if [ "${create_status}" != "201" ]; then
    cat /tmp/publish_create_resp.json >&2 || true
    die "repo creation failed (HTTP ${create_status})"
  fi
else
  die "unexpected status ${existing_status} checking for ${OWNER}/${REPO}"
fi

# 2. Point origin at the repo (add if missing, otherwise update).
REMOTE_URL="https://github.com/${OWNER}/${REPO}.git"
if git remote get-url origin >/dev/null 2>&1; then
  git remote set-url origin "${REMOTE_URL}"
else
  git remote add origin "${REMOTE_URL}"
fi

# 3. Push main using the token, without writing it into git config.
PUSH_URL="https://x-access-token:${TOKEN}@github.com/${OWNER}/${REPO}.git"
git push "${PUSH_URL}" "${BRANCH}:${BRANCH}"

echo "published ${OWNER}/${REPO} (${BRANCH}) -> https://github.com/${OWNER}/${REPO}"
