cask "kikusub" do
  arch arm: "arm64"

  version "1.1.0"
  sha256 "1bd3b8c80667ea0648929fb9e8c60dfa926171f85a4b77852649559bfca2e4d1"

  releases_base = "https://github.com/Alansws/KikuSub/releases"
  url "#{releases_base}/download/v#{version}/KikuSub-#{version}-#{arch}.dmg"
  name "KikuSub"
  desc "Local-first macOS subtitle studio & language learning workbench for Apple Silicon"
  homepage releases_base

  depends_on arch: :arm64
  depends_on macos: ">= :monterey"

  app "KikuSub.app"

  caveats <<~EOS
    KikuSub is currently ad-hoc signed (not notarized with Apple).
    If macOS blocks the first launch, right-click KikuSub.app -> Open, or run:
      xattr -dr com.apple.quarantine /Applications/KikuSub.app
  EOS

  zap trash: [
    "~/Library/Application Support/KikuSub",
    "~/Library/Preferences/com.kikusub.desktop.plist",
  ]
end
