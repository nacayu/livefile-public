#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ALL=0
FORCE=0

usage() {
  cat <<'EOF'
Usage: ./install-skills.sh [--all] [--force]

Links the repository skills into host skill directories:
  ~/.config/opencode/skills
  ~/.qoder/skills
  ~/.claude/skills
  ~/.copilot/skills
  ~/.agents/skills

Cline scans ~/.agents/skills directly; this script also makes
~/.cline/skills point at ~/.agents/skills when --all is used.

Without --all, only existing host directories are touched.
--force replaces an existing real skill directory with a symlink.

Only the livefile skill is linked by default.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --all) ALL=1; shift ;;
    --force) FORCE=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

TARGETS=(
  "$HOME/.config/opencode/skills"
  "$HOME/.qoder/skills"
  "$HOME/.claude/skills"
  "$HOME/.copilot/skills"
  "$HOME/.agents/skills"
)
SKILLS=(livefile)

for target in "${TARGETS[@]}"; do
  if [[ ! -d "$target" ]]; then
    if [[ "$ALL" != "1" ]]; then
      continue
    fi
    mkdir -p "$target"
  fi
  for skill in "${SKILLS[@]}"; do
    src="$ROOT/skills/$skill"
    dst="$target/$skill"
    if [[ ! -f "$src/SKILL.md" ]]; then
      echo "missing source: $src/SKILL.md" >&2
      exit 1
    fi
    if [[ -e "$dst" && ! -L "$dst" ]]; then
      if [[ "$FORCE" != "1" ]]; then
        echo "skip existing real directory: $dst (use --force to replace)"
        continue
      fi
      rm -rf "$dst"
    fi
    ln -sfn "$src" "$dst"
    echo "linked $dst -> $src"
  done
done

if command -v qodercli >/dev/null 2>&1; then
  echo
  echo "Qoder verification:"
  qodercli skills list 2>/dev/null | grep -A2 -E '^(livefile) ' || true
fi

# Cline scans ~/.agents/skills directly; expose the whole registry at its global path too.
if [[ "$ALL" == "1" || -d "$HOME/.cline" ]]; then
  mkdir -p "$HOME/.cline"
  ln -sfn "$HOME/.agents/skills" "$HOME/.cline/skills"
  echo "linked $HOME/.cline/skills -> $HOME/.agents/skills"
fi
