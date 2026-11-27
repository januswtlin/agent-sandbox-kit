#!/usr/bin/env bash
# Create or update the suggested rulesets of github/rulesets/*.json on one repository.
# Run by a repository admin (a person), never by an agent:
#
#   agentctl rulesets              # the repository you are in
#   agentctl rulesets owner/repo
#
# What they do (docs/suggestions/github.md):
#   main        the default branch changes only through a pull request; it cannot
#               be deleted or force-pushed
#   main-merge  only repository admins may update the default branch, so an agent's
#               token, which can push branches, cannot merge a pull request
#   tags        only repository admins may create, move or delete any tag
#
# Private repositories need a paid GitHub plan (Team or above) for rulesets.
set -euo pipefail

repo="${1:-$(gh repo view --json nameWithOwner --jq .nameWithOwner)}"
dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/rulesets" && pwd)"

for file in "$dir"/*.json; do
  name="$(python3 -I -c 'import json,sys;print(json.load(open(sys.argv[1]))["name"])' "$file")"
  id="$(gh api "repos/$repo/rulesets" --jq ".[] | select(.name==\"$name\") | .id")"
  if [ -n "$id" ]; then
    gh api --method PUT "repos/$repo/rulesets/$id" --input "$file" >/dev/null
    echo "updated ruleset '$name'"
  else
    gh api --method POST "repos/$repo/rulesets" --input "$file" >/dev/null
    echo "created ruleset '$name'"
  fi
done
