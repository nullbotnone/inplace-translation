"""Check update detection in macos/App.swift against App Store lookup replies."""
from pathlib import Path
import subprocess
import tempfile

source = (Path(__file__).resolve().parents[1] / "macos/App.swift").read_text()
CHECKS = r'''
func expect(_ passed: Bool, _ what: String = "wrong App Store address") { if !passed { fatalError(what) } }

@main struct Check { static func main() throws {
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
with tempfile.TemporaryDirectory() as tmp:
    file = Path(tmp) / "check.swift"
    file.write_text(source[:source.index("@main")] + CHECKS)
    subprocess.run(["xcrun", "swiftc", "-parse-as-library", "-target", "arm64-apple-macos26.2",
                    file, "-o", Path(tmp) / "check"], check=True)
    subprocess.run([Path(tmp) / "check"], check=True)
