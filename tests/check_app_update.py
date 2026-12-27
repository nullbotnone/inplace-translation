"""Check update detection in macos/App.swift for both App Store and direct-download builds."""
from pathlib import Path
import subprocess
import tempfile

source = (Path(__file__).resolve().parents[1] / "macos/App.swift").read_text()
MAS_CHECKS = r'''
func expect(_ passed: Bool, _ what: String = "wrong App Store address") { if !passed { fatalError(what) } }

@main struct Check { static func main() throws {
    expect(DeveloperSupport.available(in: "USA"))
    expect(!DeveloperSupport.available(in: nil))
    expect(!DeveloperSupport.available(in: "CAN"))
    expect(DeveloperSupport.github.url.absoluteString == "https://github.com/sponsors/Artlands")
    expect(DeveloperSupport.paypal.url.absoluteString == "https://www.paypal.com/paypalme/lijie0416")
    func reply(_ version: String, _ os: String = "26.2", _ url: String = "https://apps.apple.com/us/app/x/id1?mt=12") throws -> StoreRelease {
        let json = "{\"resultCount\":1,\"results\":[{\"version\":\"\(version)\",\"minimumOsVersion\":\"\(os)\",\"trackViewUrl\":\"\(url)\",\"kind\":\"mac-software\"}]}"
        return try StoreRelease.parse(Data(json.utf8))!
    }
    expect(try StoreRelease.parse(Data("{\"resultCount\":0,\"results\":[]}".utf8)) == nil, "unlisted app")
    for (store, installed, expected) in [("1.1", "1.0", true), ("1.10", "1.9", true), ("2.0", "1.9.9", true),
                                         ("1.0", "1.0", false), ("1.0", "1.1", false), ("1.9", "1.10", false)] {
        expect(try reply(store).isUpdate(from: installed, macOS: "27.2.1") == expected, "\(store) over \(installed)")
    }
    expect(try !reply("2.0", "28.0").isUpdate(from: "1.0", macOS: "27.2.1"), "offered an update this Mac cannot run")
    expect(try reply("2.0").storeURL?.absoluteString == "macappstore://apps.apple.com/us/app/x/id1?mt=12")
    expect(try reply("2.0", "26.2", "https://example.com/x").storeURL == nil, "opened a non-Apple address")
    print("ok: App Store update detection")
} }
'''

DIRECT_CHECKS = r'''
func expect(_ passed: Bool, _ what: String = "wrong GitHub release check") { if !passed { fatalError(what) } }

@main struct Check { static func main() throws {
    expect(DeveloperSupport.available(in: nil))
    expect(DeveloperSupport.available(in: "CAN"))
    func reply(_ tag: String, _ url: String = "https://github.com/nullbotnone/inplace-translation/releases/tag/v1.1",
               draft: Bool = false, prerelease: Bool = false) throws -> GitHubRelease? {
        let json = "{\"tag_name\":\"\(tag)\",\"html_url\":\"\(url)\",\"draft\":\(draft),\"prerelease\":\(prerelease)}"
        return try GitHubRelease.parse(Data(json.utf8))
    }
    expect(try reply("v1.1", draft: true) == nil, "ignored draft")
    expect(try reply("v1.1", prerelease: true) == nil, "ignored prerelease")
    for (tag, installed, expected) in [("v1.1", "1.0", true), ("V1.10", "1.9", true), ("2.0", "1.9.9", true),
                                       ("v1.0", "1.0", false), ("v1.0", "1.1", false), ("v1.9", "1.10", false)] {
        expect(try reply(tag)!.isUpdate(from: installed) == expected, "\(tag) over \(installed)")
    }
    expect(try reply("v1.1")!.downloadURL?.absoluteString == "https://github.com/nullbotnone/inplace-translation/releases/tag/v1.1")
    expect(try reply("v1.1", "https://example.com/evil")!.downloadURL == nil, "opened an untrusted host")
    expect(try reply("v1.1", "https://github.com/other/repo/releases/tag/v1.1")!.downloadURL == nil, "opened another repo")
    print("ok: GitHub Releases update detection")
} }
'''

with tempfile.TemporaryDirectory() as tmp:
    cache = Path(tmp) / "module-cache"
    for name, flags, checks in [
        ("check_mas", [], MAS_CHECKS),
        ("check_direct", ["-DDIRECT_DISTRIBUTION"], DIRECT_CHECKS),
    ]:
        file = Path(tmp) / f"{name}.swift"
        file.write_text(source[:source.index("@main")] + checks)
        binary = Path(tmp) / name
        subprocess.run(["xcrun", "swiftc", "-parse-as-library", *flags,
                        "-target", "arm64-apple-macos26.2",
                        "-module-cache-path", str(cache),
                        file, "-o", binary], check=True)
        subprocess.run([binary], check=True)
