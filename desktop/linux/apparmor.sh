#!/bin/sh
set -eu
# Debian postinst/prerm. Do not install incompatible policy on older systems
# or replace an administrator's own profile.
src=/opt/pixnix/resources/pixnix.apparmor
dst=/etc/apparmor.d/opt.pixnix.pixnix
case "$1" in
  configure)
    [ -f /etc/apparmor.d/abi/4.0 ] || exit 0
    command -v apparmor_parser >/dev/null || exit 0
    if [ ! -e "$dst" ] && [ ! -L "$dst" ]; then
      apparmor_parser --skip-kernel-load "$src"
      install -m 0644 "$src" "$dst"
    fi
    if aa-enabled --quiet && ! ischroot; then
      apparmor_parser --replace "$dst"
    fi
    ;;
  remove|upgrade|deconfigure)
    if [ ! -L "$dst" ] && cmp -s "$src" "$dst"; then
      if aa-enabled --quiet && ! ischroot; then
        apparmor_parser --remove "$dst" || true
      fi
      rm -f "$dst"
    fi
    ;;
esac
