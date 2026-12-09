#!/usr/bin/env bash
# Exercise installation from a source archive and update in an isolated project.
set -euo pipefail

test_dir="$(mktemp -d)"
trap 'rm -rf "$test_dir"' EXIT
mkdir -p "$test_dir/src" "$test_dir/project with spaces"
cp -R scripts references packs AGENTS.md SKILL.md "$test_dir/src/"
source_dir="$test_dir/src"
project="$test_dir/project with spaces"
dest="$project/.agents/skills/shortdrama-producer"

/bin/bash install.sh --target repo --repo "$project" --from-local "$source_dir"
test -f "$dest/SKILL.md"
python3 "$dest/packs/seedance-retrieval/seedance_search.py" "rain at night" 1 | python3 -c 'import json, sys; assert json.load(sys.stdin)["hits"]'

printf 'updated\n' > "$source_dir/version-marker"
/bin/bash install.sh --target repo --repo "$project" --from-local "$source_dir" --update
cmp "$source_dir/version-marker" "$dest/version-marker"
test -f "$(find "$project/.agents/skill-backups" -name SKILL.md -print)"

# Also verify --link symlink mode
link_project="$test_dir/link project"
mkdir -p "$link_project"
/bin/bash install.sh --target repo --repo "$link_project" --from-local "$source_dir" --link
test -L "$link_project/.agents/skills/shortdrama-producer"
test -f "$link_project/.agents/skills/shortdrama-producer/SKILL.md"
