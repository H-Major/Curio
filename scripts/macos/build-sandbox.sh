#!/bin/bash
# Release tooling only. Sign CurioTree components, never the selected OpenCode CLI.
set -euo pipefail
: "${CURIO_SIGN_IDENTITY:?Set a Developer ID Application signing identity}"
base="$(cd "$(dirname "$0")/../../app/backend" && pwd)"
src="$base/src/sandbox/darwin"
dest="$base/components/macos"
mkdir -p "$dest"
stage="$(mktemp -d "$dest/build.XXXXXX")"
for program in BookmarkSender CurioTreeSandbox; do
  compile=()
  sign=()
  if [[ "$program" == BookmarkSender ]]; then
    compile=(-DCT_SENDER)
  else
    sign=(--entitlements "$src/Sandbox.entitlements")
  fi
  xcrun clang -arch arm64 -arch x86_64 -mmacosx-version-min=11.0 -fobjc-arc \
    -framework Foundation ${compile[@]+"${compile[@]}"} "$src/Launch.m" -o "$stage/$program"
  /usr/bin/codesign --force --options runtime --timestamp --identifier "app.curiotree.$program" \
    --sign "$CURIO_SIGN_IDENTITY" ${sign[@]+"${sign[@]}"} "$stage/$program"
  /usr/bin/codesign --verify --strict "$stage/$program"
done
(
  cd "$stage"
  printf '{\n'
  for file in BookmarkSender CurioTreeSandbox; do
    if [[ "$file" == CurioTreeSandbox ]]; then printf ',\n'; fi
    printf '  "%s": {"size": %s, "sha256": "%s"}' \
      "$file" "$(stat -f %z "$file")" "$(shasum -a 256 "$file" | cut -d ' ' -f1)"
  done
  printf '\n}\n'
) > "$stage/manifest.json"
for file in BookmarkSender CurioTreeSandbox manifest.json; do
  mv "$stage/$file" "$dest/$file"
done
rmdir "$stage"
