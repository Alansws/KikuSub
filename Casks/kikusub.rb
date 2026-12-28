cask "kikusub" do
  arch arm: "arm64"

  version "1.3.0"
  sha256 "f0c9f968100b947cb98932713cc10691ec08fb270c512bc680406a7da4a1aaec"

  releases_base = "https://github.com/Alansws/KikuSub/releases"
  url "#{releases_base}/download/v#{version}/KikuSub-#{version}-#{arch}.dmg"
  name "KikuSub"
  desc "Local-first macOS subtitle studio & language learning workbench for Apple Silicon"
  homepage "https://kikusub.alansws.dpdns.org"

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
