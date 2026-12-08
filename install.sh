#!/bin/sh
# principal-engineer installer for macOS and Linux.
#
#   curl -fsSL https://raw.githubusercontent.com/thfallentwo/principal-engineer-kit/main/install.sh | sh
#
# What it does: finds Python 3.10+, uses pipx (installs it for the current user if it can),
# installs or upgrades principal-engineer, then runs `principal install`, which lists every file
# it will change and asks before writing. Nothing needs root.
# Flags for `principal install` go in PRINCIPAL_INSTALL_ARGS, for example:
#   curl -fsSL .../install.sh | PRINCIPAL_INSTALL_ARGS="--scope project" sh
set -eu

step() { printf '==> %s\n' "$1"; }
die() { printf 'error: %s\n' "$1" >&2; exit 1; }

step "Looking for Python 3.10 or newer"
PY=""
for cand in python3 python; do
    if command -v "$cand" >/dev/null 2>&1 &&
        "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
        PY="$cand"
        break
    fi
done
[ -n "$PY" ] || die "Python 3.10+ was not found. Install it (https://www.python.org/downloads/, or your package manager) and run this command again."
echo "    using: $(command -v "$PY")"

if command -v pipx >/dev/null 2>&1; then
    PIPX="pipx"
elif "$PY" -m pipx --version >/dev/null 2>&1; then
    PIPX="$PY -m pipx"
else
    step "Installing pipx for the current user"
    if "$PY" -m pip install --user --quiet --disable-pip-version-check pipx; then
        PIPX="$PY -m pipx"
    else
        die "could not install pipx with pip (your Python may be managed by the system). Install pipx with your package manager (macOS: brew install pipx; Debian/Ubuntu: sudo apt install pipx) and run this command again."
    fi
fi

step "Installing principal-engineer"
if $PIPX list --short 2>/dev/null | grep -q '^principal-engineer '; then
    $PIPX upgrade principal-engineer
else
    $PIPX install principal-engineer
fi
$PIPX ensurepath >/dev/null || true

BIN_DIR=$($PIPX environment --value PIPX_BIN_DIR)
PRINCIPAL="$BIN_DIR/principal"
[ -x "$PRINCIPAL" ] || die "principal not found in $BIN_DIR"

step "Running principal install (it shows the changes and asks before writing)"
# Under `curl | sh` stdin is this script, so the confirmation question reads the terminal.
# shellcheck disable=SC2086
if ( : </dev/tty ) 2>/dev/null; then
    "$PRINCIPAL" install ${PRINCIPAL_INSTALL_ARGS:-} </dev/tty
else
    # No terminal to ask on (CI, Docker): only go on when the caller said so explicitly.
    case " ${PRINCIPAL_INSTALL_ARGS:-} " in
        *" --yes "*|*" -y "*|*" --dry-run "*) "$PRINCIPAL" install ${PRINCIPAL_INSTALL_ARGS:-} ;;
        *) die "no terminal to ask for confirmation; set PRINCIPAL_INSTALL_ARGS=\"--yes\" (or \"--dry-run\") to run unattended." ;;
    esac
fi

echo ""
echo "Done. Open a new terminal to use the 'principal' command (try: principal doctor)."
echo "Codex users: start codex, open /hooks and trust the principal hooks once; until then Codex skips them."
