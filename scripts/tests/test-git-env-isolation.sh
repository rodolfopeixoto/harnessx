#!/usr/bin/env bash
# Git hooks export GIT_DIR, GIT_INDEX_FILE and friends. Every gate step is
# a make target, so make must strip them before tests and e2e scripts run
# `git init/commit/config` in throwaway repos.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
. scripts/lib/assert.sh
# TESTS_NAME is read by report() in scripts/lib/assert.sh.
# shellcheck disable=SC2034
TESTS_NAME="git-env-isolation"

leaked="$(env GIT_DIR=/nonexistent GIT_WORK_TREE=/nonexistent GIT_INDEX_FILE=/nonexistent \
  GIT_COMMON_DIR=/nonexistent GIT_OBJECT_DIRECTORY=/nonexistent make -s git-env)"
assert_eq "no git-local variable reaches make recipes" "" "$leaked"

for v in $(git rev-parse --local-env-vars); do
  if ! grep -q "$v" Makefile; then
    _fail "Makefile unexports $v" "missing from GIT_LOCAL_ENV_VARS"
  else
    _pass "Makefile unexports $v"
  fi
done

report
