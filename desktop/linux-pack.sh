#!/usr/bin/env bash
# Both native packages use exactly the unpacked payload built alongside AppImage.
set -euo pipefail
cd -- "$(dirname -- "$0")"
[[ $(uname -sm) == 'Linux x86_64' ]]
[[ -x out/linux-unpacked/pixnix && -x out/linux-unpacked/resources/runtime/python/bin/python3.12 ]]
[[ -f out/linux-unpacked/resources/app.asar && ! -e out/linux-unpacked/resources/linux-format ]]
mkdir -p .build
version=2.49.2
archive="nfpm_${version}_Linux_x86_64.tar.gz"
sha=494554fc9105c0bcea5c5e8e6cb9b4ac155ff5b22f27501c9e9e8d8803ca1c15
if [[ ! -s .build/$archive ]]; then
  curl --fail --silent --show-error --location --retry 3 --max-time 180 \
    "https://github.com/goreleaser/nfpm/releases/download/v${version}/$archive" -o ".build/$archive.part"
  mv ".build/$archive.part" ".build/$archive"
fi
printf '%s  %s\n' "$sha" ".build/$archive" | sha256sum --check -
tar -xzf ".build/$archive" -C .build nfpm
# nFPM's Arch writer may keep many input files open until finalization.
ulimit -Sn "$(ulimit -Hn)"
export PIXNIX_VERSION
PIXNIX_VERSION=$(node -p 'require("./package.json").version')
desktop-file-validate linux/pixnix.desktop
for kind in deb arch; do
  printf '%s\n' "$kind" > .build/linux-format
  name=$(node -p "require('./updates.cjs').targets['linux-x64-$kind']")
  packager=deb
  if [[ $kind == arch ]]; then packager=archlinux; fi
  .build/nfpm package --config linux/nfpm.yml --packager "$packager" --target "out/$name"
done
(cd out && sha256sum Pixnix-linux-x64.{AppImage,deb,pkg.tar.zst} > SHA256SUMS.txt && sha256sum --check --strict SHA256SUMS.txt)
