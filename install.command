#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
target="$(pwd -P)"
[[ "$(uname)" == Darwin ]] || { echo "Claude Multi Router needs macOS." >&2; exit 1; }
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$HOME/.local/bin"
(cd router && python3 -m unittest -q)
bundle="$target/Claude Multi Router.app"
version="$(<VERSION)"
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "VERSION must look like 1.2.3." >&2; exit 1; }
# The release build sets both architectures. A local build needs only its own.
archs="${ROUTER_ARCHS:-$(uname -m)}"
# The build number counts the commits. Without the full history, the version stands in for it.
build="$version"
if [[ "$(git rev-parse --is-shallow-repository 2>/dev/null)" == false ]]; then build="$(git rev-list --count HEAD)"; fi
mkdir -p "$target/.build"
build_dir="$(mktemp -d "$target/.build/install.XXXXXX")"
staged_bundle="$build_dir/Claude Multi Router.app"
backup_bundle="$target/.Claude Multi Router.contents-backup.$$"
[[ ! -e "$backup_bundle" && ! -L "$backup_bundle" && ! -L "$bundle" ]] || exit 1
cleanup() { rm -rf "$build_dir"; }
trap cleanup EXIT
mkdir -p "$staged_bundle/Contents/MacOS" "$staged_bundle/Contents/Resources" "$target/.build/module-cache"
cat > "$staged_bundle/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>ClaudeMultiRouter</string>
<key>CFBundleIdentifier</key><string>io.github.claude-multi-router.desktop</string>
<key>CFBundleName</key><string>Claude Multi Router</string>
<key>CFBundleDisplayName</key><string>Claude Multi Router</string>
<key>CFBundleIconFile</key><string>AppIcon</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleVersion</key><string>$build</string>
<key>CFBundleShortVersionString</key><string>$version</string>
<key>NSHumanReadableCopyright</key><string>Copyright © 2026 Knutwurst</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>LSUIElement</key><true/>
<key>NSPrincipalClass</key><string>NSApplication</string>
</dict></plist>
PLIST
cp router/router.py router/sessions.py router/cache_guard.py router/ollama.py router/provider_paths.py router/api_providers.py router/openai_chat.py router/tool_changes.py router/credentials.py router/free_only.py router/limits.py router/failover.py router/live.py "$staged_bundle/Contents/Resources/"
cp LICENSE NOTICE "$staged_bundle/Contents/Resources/"
mkdir "$staged_bundle/Contents/Resources/plugin"
(cd plugin && cp -R .claude-plugin hooks types assets README.md LICENSE "$staged_bundle/Contents/Resources/plugin/")
rm -rf "$staged_bundle/Contents/Resources/plugin/.claude-plugin/types"
binaries=()
for arch in $archs; do
  # Without a target, the app would only start on the macOS version of the build machine.
  xcrun swiftc -swift-version 5 -O -target "$arch-apple-macos13.0" -module-cache-path "$target/.build/module-cache" app/*.swift -o "$build_dir/router-$arch"
  binaries+=("$build_dir/router-$arch")
done
lipo -create "${binaries[@]}" -output "$staged_bundle/Contents/MacOS/ClaudeMultiRouter"
mkdir "$build_dir/AppIcon.iconset"
"$staged_bundle/Contents/MacOS/ClaudeMultiRouter" --export-icon "$build_dir/AppIcon.iconset"
iconutil -c icns "$build_dir/AppIcon.iconset" -o "$staged_bundle/Contents/Resources/AppIcon.icns"
certificate="Claude Multi Router Local Signing"
if security find-certificate -c "$certificate" >/dev/null 2>&1; then
  codesign --force --sign "$certificate" "$staged_bundle"
else
  echo "Signing ad hoc. macOS asks for permissions again after each build. Run app/make_signing_cert.sh once to avoid that."
  codesign --force --sign - "$staged_bundle"
fi
codesign --verify --deep --strict "$staged_bundle"
# Swap only the contents. Open Finder windows point to the bundle folder itself,
# so a new folder would leave them with an icon that no longer opens.
mkdir -p "$bundle"
if [[ -e "$bundle/Contents" ]]; then
  mv "$bundle/Contents" "$backup_bundle"
fi
if ! mv "$staged_bundle/Contents" "$bundle/Contents"; then
  if [[ -e "$backup_bundle" ]]; then
    mv "$backup_bundle" "$bundle/Contents" || { echo "Could not replace the bundle. The backup is at: $backup_bundle" >&2; exit 1; }
  fi
  echo "Could not replace the bundle." >&2
  exit 1
fi
rm -rf "$backup_bundle"
touch "$bundle"
echo "Built: $bundle"
