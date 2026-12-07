// The latest published release. The site is built from the development
// branch, which can be ahead of it, so pages name the release they mean.
// Update this file when a new release is published.
export const release = {
  tag: 'v0.6.0',
  published: '2026-12-07',
  url: 'https://github.com/meellm/MeManga/releases/tag/v0.6.0',
  assets: [
    { platform: 'Windows (x64), installer', file: 'MeManga-windows-x64-setup.exe' },
    { platform: 'Windows (x64), portable', file: 'MeManga-windows-x64.zip' },
    { platform: 'macOS (Apple silicon)', file: 'MeManga-macos-arm64.dmg' },
    { platform: 'macOS (Intel)', file: 'MeManga-macos-x64.dmg' },
    { platform: 'Linux (x64)', file: 'MeManga-linux-x64.tar.gz' },
    { platform: 'Linux (x64), AppImage', file: 'MeManga-linux-x86_64.AppImage' },
    { platform: 'Linux (x64), Debian and Ubuntu', file: 'MeManga-linux-amd64.deb' },
    { platform: 'Linux (x64), Flatpak', file: 'MeManga-linux-x86_64.flatpak' },
    { platform: 'Linux (ARM 64-bit)', file: 'MeManga-linux-arm64.tar.gz' },
    { platform: 'Linux (ARM 64-bit), AppImage', file: 'MeManga-linux-aarch64.AppImage' },
    { platform: 'Linux (ARM 64-bit), Debian and Ubuntu', file: 'MeManga-linux-arm64.deb' },
    { platform: 'Linux (ARM 64-bit), Flatpak', file: 'MeManga-linux-aarch64.flatpak' }
  ]
}
