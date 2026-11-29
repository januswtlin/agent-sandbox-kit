#!/usr/bin/env bash
# Create or update the suggested rulesets of github/rulesets/*.json on one repository.
# Run by a repository admin (a person), never by an agent:
#
#   agentctl rulesets              # the repository you are in
#   agentctl rulesets owner/repo
#   agentctl rulesets [owner/repo] --main-merge   # also main-merge
#
# What they do (docs/suggestions/github.md):
#   main        the default branch changes only through a pull request; it cannot
#               be deleted or force-pushed
#   tags        only repository admins may create, move or delete any tag
#   main-merge  only with --main-merge: only repository admins may update the default
#               branch, so an agent's token cannot merge a pull request. Without it the
#               agent token can merge, and every merge stays revertible through `main`.
#               An existing main-merge is left as it is either way.
#
# Private repositories need a paid GitHub plan (Team or above) for rulesets.
set -euo pipefail

main_merge=no repo=""
for arg in "$@"; do
  case "$arg" in
    --main-merge) main_merge=yes ;;
    -*) echo "unknown option: $arg" >&2; exit 2 ;;
    *) [ -z "$repo" ] || { echo "unexpected argument: $arg" >&2; exit 2; }; repo="$arg" ;;
  esac
done
repo="${repo:-$(gh repo view --json nameWithOwner --jq .nameWithOwner)}"
dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/rulesets" && pwd)"

for file in "$dir"/*.json; do
  name="$(python3 -I -c 'import json,sys;print(json.load(open(sys.argv[1]))["name"])' "$file")"
  id="$(gh api "repos/$repo/rulesets" --jq ".[] | select(.name==\"$name\") | .id")"
  if [ "$name" = "main-merge" ] && [ "$main_merge" != yes ]; then
    [ -z "$id" ] || echo "left ruleset 'main-merge' as it is (--main-merge updates it)"
    continue
  fi
  if [ -n "$id" ]; then
    gh api --method PUT "repos/$repo/rulesets/$id" --input "$file" >/dev/null
    echo "updated ruleset '$name'"
  else
    gh api --method POST "repos/$repo/rulesets" --input "$file" >/dev/null
    echo "created ruleset '$name'"
  fi
done
