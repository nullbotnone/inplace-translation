import AppKit
import AVFoundation
import SwiftUI
import WebKit
#if !DIRECT_DISTRIBUTION
import StoreKit
#endif

enum DeveloperSupport: String, CaseIterable {
    case github = "GitHub Sponsors"
    case paypal = "PayPal"

    var url: URL {
        switch self {
        case .github: return URL(string: "https://github.com/sponsors/Artlands")!
        case .paypal: return URL(string: "https://www.paypal.com/paypalme/lijie0416")!
        }
    }

    static func available(in storefront: String?) -> Bool {
#if DIRECT_DISTRIBUTION
        return true
#else
        // App Review Guideline 3.1.1(a). Never infer the store from the Mac's locale.
        return storefront == "USA"
#endif
    }
}

// A titleless window still needs a key equivalent for Close Window and a drag surface.
@MainActor
final class CaptionWindow: NSWindow {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
    override func performClose(_ sender: Any?) { close() }
    override func cancelOperation(_ sender: Any?) { close() }
}

@MainActor
final class CaptionSurface: NSView {
    private let dismiss = NSButton()
    private var resizeStart: (point: NSPoint, frame: NSRect)?
    private let edge: CGFloat = 6

    init(webView: NSView, size: NSSize) {
        super.init(frame: NSRect(origin: .zero, size: size))
        webView.frame = bounds
        webView.autoresizingMask = [.width, .height]
        addSubview(webView)

        dismiss.title = ""
        dismiss.image = NSImage(systemSymbolName: "xmark", accessibilityDescription: "Close captions")
        dismiss.setAccessibilityLabel("Close captions")
        dismiss.contentTintColor = .white
        dismiss.isBordered = false
        dismiss.wantsLayer = true
        dismiss.layer?.cornerRadius = 13
        dismiss.layer?.backgroundColor = NSColor.black.withAlphaComponent(0.72).cgColor
        dismiss.layer?.borderColor = NSColor.white.withAlphaComponent(0.4).cgColor
        dismiss.layer?.borderWidth = 1
        dismiss.frame = NSRect(x: size.width - 34, y: size.height - 34, width: 26, height: 26)
        dismiss.autoresizingMask = [.minXMargin, .minYMargin]
        dismiss.target = self
        dismiss.action = #selector(closeCaptions)
        dismiss.isHidden = true
        addSubview(dismiss)
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.inVisibleRect, .activeAlways,
            .mouseEnteredAndExited], owner: self, userInfo: nil))
    }

    required init?(coder: NSCoder) { nil }
    @objc private func closeCaptions() { window?.close() }
    override func mouseEntered(with event: NSEvent) { dismiss.isHidden = false }
    override func mouseExited(with event: NSEvent) { dismiss.isHidden = true }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func hitTest(_ point: NSPoint) -> NSView? {
        guard let hit = super.hitTest(point) else { return nil }
        return hit === dismiss || hit.isDescendant(of: dismiss) ? dismiss : self
    }

    // There is no title bar to drag. Keep a small inset around the text for
    // resizing, even where AppKit treats a borderless window as all background.
    override func resetCursorRects() {
        for x in [bounds.minX, bounds.maxX - edge] {
            addCursorRect(NSRect(x: x, y: 0, width: edge, height: bounds.height), cursor: .resizeLeftRight)
        }
        for y in [bounds.minY, bounds.maxY - edge] {
            addCursorRect(NSRect(x: 0, y: y, width: bounds.width, height: edge), cursor: .resizeUpDown)
        }
    }

    override func mouseDown(with event: NSEvent) {
        guard let window else { return }
        let point = event.locationInWindow
        if bounds.insetBy(dx: edge, dy: edge).contains(point) {
            window.performDrag(with: event)
        } else {
            resizeStart = (point, window.frame)
        }
    }

    override func mouseDragged(with event: NSEvent) {
        guard let window, let (start, old) = resizeStart else { return }
        let mouse = window.convertPoint(toScreen: event.locationInWindow)
        var frame = old
        if start.x < edge {
            frame.size.width = max(window.minSize.width, old.maxX - mouse.x + start.x)
            frame.origin.x = old.maxX - frame.width
        } else if start.x >= old.width - edge {
            frame.size.width = max(window.minSize.width, old.width + mouse.x - old.minX - start.x)
        }
        if start.y < edge {
            frame.size.height = max(window.minSize.height, old.maxY - mouse.y + start.y)
            frame.origin.y = old.maxY - frame.height
        } else if start.y >= old.height - edge {
            frame.size.height = max(window.minSize.height, old.height + mouse.y - old.minY - start.y)
        }
        window.setFrame(frame, display: true)
    }
    override func mouseUp(with event: NSEvent) { resizeStart = nil }
}

#if DIRECT_DISTRIBUTION
/// GitHub Releases record for direct-download builds distributed outside the Mac App Store.
struct GitHubRelease: Decodable {
    let tagName: String
    let htmlUrl: URL
    let draft: Bool
    let prerelease: Bool

    enum CodingKeys: String, CodingKey {
        case tagName = "tag_name"
        case htmlUrl = "html_url"
        case draft
        case prerelease
    }

    var version: String {
        tagName.trimmingCharacters(in: .whitespacesAndNewlines)
            .replacingOccurrences(of: "^[vV]", with: "", options: .regularExpression)
    }

    static func parse(_ data: Data) throws -> GitHubRelease? {
        let release = try JSONDecoder().decode(GitHubRelease.self, from: data)
        guard !release.draft, !release.prerelease, !release.version.isEmpty else { return nil }
        return release
    }

    func isUpdate(from installed: String) -> Bool {
        version.compare(installed, options: .numeric) == .orderedDescending
    }

    /// Only open releases on this repository.
    var downloadURL: URL? {
        guard htmlUrl.scheme == "https",
              htmlUrl.host == "github.com",
              htmlUrl.path.hasPrefix("/nullbotnone/inplace-translation/releases/") else { return nil }
        return htmlUrl
    }
}
#else
/// The App Store's public record of the current release. Apple allows Mac App Store apps to
/// update only through the store (Guideline 2.4.5 vii), so the app finds and offers an
/// update, and the App Store installs it.
struct StoreRelease: Decodable {
    let version: String
    let minimumOsVersion: String
    let trackViewUrl: URL

    private struct Lookup: Decodable { let results: [StoreRelease] }

    /// nil when the app is not listed in the store.
    static func parse(_ data: Data) throws -> StoreRelease? {
        try JSONDecoder().decode(Lookup.self, from: data).results.first
    }

    func isUpdate(from installed: String, macOS: String) -> Bool {
        version.compare(installed, options: .numeric) == .orderedDescending
            && minimumOsVersion.compare(macOS, options: .numeric) != .orderedDescending
    }

    /// Opens the App Store app rather than a browser. Anything but an Apple address is refused.
    var storeURL: URL? {
        guard trackViewUrl.host == "apps.apple.com",
              var parts = URLComponents(url: trackViewUrl, resolvingAgainstBaseURL: false) else { return nil }
        parts.scheme = "macappstore"
        return parts.url
    }
}
#endif

@MainActor
final class TranslationApp: NSObject, NSApplicationDelegate, NSWindowDelegate, WKUIDelegate {
    private let files = FileManager.default
    private let baseURL = URL(string: "http://127.0.0.1:8000")!
    private let helpURL = URL(string: "https://slashai.app/inplace-translation/")!
    private let privacyURL = URL(string: "https://slashai.app/inplace-translation/privacy.html")!
    private let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1120, height: 780),
                                  styleMask: [.titled, .closable, .resizable, .miniaturizable],
                                  backing: .buffered, defer: false)
    private let console = WKWebView()
    private let message = NSTextField(wrappingLabelWithString: "")
    private let dataDirectory = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("InplaceTranslation", isDirectory: true)
    private var logURL: URL { dataDirectory.appendingPathComponent("translation.log") }
    private var captionWindow: NSWindow?
    private var service: Process?
    private var readyTimer: Timer?
    private var activity: NSObjectProtocol?
    private var quitting = false
    private var preparing = false
    private var preparedThisLaunch = false
    private var cancelled = false
    private var clearingModels = false
    private let chooseNextLaunch = NSMenuItem(title: "Choose Models on Next Launch",
                                              action: #selector(toggleSetup), keyEquivalent: "")
    private let ready = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)

    func applicationDidFinishLaunching(_ notification: Notification) {
        setupMenus()
        window.title = "Inplace Translation"
        window.minSize = NSSize(width: 620, height: 460)
        window.delegate = self
        window.center()
        NSApp.activate(ignoringOtherApps: true)
        console.uiDelegate = self
        chooseNextLaunch.state = UserDefaults.standard.bool(forKey: "modelsReady") ? .off : .on
        start()
        checkForUpdates(asked: false)
    }

    @objc private func checkForUpdatesNow() { checkForUpdates(asked: true) }

    /// Quiet at launch unless there is an update the user has not already put off.
    private func checkForUpdates(asked: Bool) {
        let info = Bundle.main.infoDictionary ?? [:]
        guard let installed = info["CFBundleShortVersionString"] as? String else { return }
#if DIRECT_DISTRIBUTION
        guard let url = URL(string: "https://api.github.com/repos/nullbotnone/inplace-translation/releases/latest") else { return }
        Task {
            do {
                var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15)
                request.setValue("application/vnd.github+json", forHTTPHeaderField: "Accept")
                let (data, response) = try await URLSession.shared.data(for: request)
                if let http = response as? HTTPURLResponse, http.statusCode == 404 {
                    if asked { showUpdate("No update is available.", "You have version \(installed).") }
                    return
                }
                if let http = response as? HTTPURLResponse, !(200...299).contains(http.statusCode) {
                    throw URLError(.badServerResponse)
                }
                let release = try GitHubRelease.parse(data)
                guard let release, let destination = release.downloadURL, release.isUpdate(from: installed) else {
                    if asked { showUpdate("No update is available.", "You have version \(installed).") }
                    return
                }
                guard asked || UserDefaults.standard.string(forKey: "postponedUpdate") != release.version else { return }
                showUpdate("Version \(release.version) is available.",
                           "You have version \(installed). Download the latest disk image from GitHub Releases and drag InplaceTranslation.app to Applications to update.",
                           actionTitle: "Download Update", destination: destination, version: release.version)
            } catch {
                if asked { showUpdate("Could not check for updates.", error.localizedDescription) }
            }
        }
#else
        guard let id = Bundle.main.bundleIdentifier,
              let url = URL(string: "https://itunes.apple.com/lookup?bundleId=\(id)") else { return }
        let os = ProcessInfo.processInfo.operatingSystemVersion
        let macOS = "\(os.majorVersion).\(os.minorVersion).\(os.patchVersion)"
        Task {
            do {
                let request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15)
                let release = try StoreRelease.parse(try await URLSession.shared.data(for: request).0)
                guard let release, let store = release.storeURL, release.isUpdate(from: installed, macOS: macOS) else {
                    if asked { showUpdate("No update is available.", "You have version \(installed).") }
                    return
                }
                guard asked || UserDefaults.standard.string(forKey: "postponedUpdate") != release.version else { return }
                showUpdate("Version \(release.version) is available.",
                           "You have version \(installed). The App Store will install the update. This closes the app, so finish any live session first.",
                           actionTitle: "Open App Store to Update", destination: store, version: release.version)
            } catch {
                if asked { showUpdate("Could not check for updates.", error.localizedDescription) }
            }
        }
#endif
    }

    private func showUpdate(_ title: String, _ detail: String, actionTitle: String? = nil,
                            destination: URL? = nil, version: String? = nil) {
        guard window.attachedSheet == nil else { return }
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = detail
        if destination != nil {
            alert.addButton(withTitle: actionTitle ?? "Update")
            alert.addButton(withTitle: "Later").keyEquivalent = "\u{1b}"
        }
        window.makeKeyAndOrderFront(nil)
        alert.beginSheetModal(for: window) { response in
            guard let destination else { return }
            if response == .alertFirstButtonReturn {
                NSWorkspace.shared.open(destination)
            } else {
                UserDefaults.standard.set(version, forKey: "postponedUpdate")
            }
        }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag {
            window.makeKeyAndOrderFront(nil)
        }
        return true
    }

    private func setupMenus() {
        let menu = NSMenu()

        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "About Inplace Translation",
                        action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(withTitle: "Check for Updates…", action: #selector(checkForUpdatesNow), keyEquivalent: "").target = self
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Hide Inplace Translation",
                        action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        let hideOthers = appMenu.addItem(withTitle: "Hide Others",
                                         action: #selector(NSApplication.hideOtherApplications(_:)), keyEquivalent: "h")
        hideOthers.keyEquivalentModifierMask = [.command, .option]
        appMenu.addItem(withTitle: "Show All",
                        action: #selector(NSApplication.unhideAllApplications(_:)), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Quit Inplace Translation",
                        action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        menu.addItem(withTitle: appMenu.title, action: nil, keyEquivalent: "").submenu = appMenu

        let translation = NSMenu(title: "Translation")
        chooseNextLaunch.target = self
        translation.addItem(chooseNextLaunch)
        translation.addItem(.separator())
        translation.addItem(withTitle: "Show Log", action: #selector(showLog), keyEquivalent: "l").target = self
        translation.addItem(withTitle: "Open Data Folder", action: #selector(showFolder), keyEquivalent: "").target = self
        translation.addItem(.separator())
        translation.addItem(withTitle: "Clear Downloaded Models…",
                            action: #selector(clearDownloadedModels), keyEquivalent: "").target = self
        menu.addItem(withTitle: translation.title, action: nil, keyEquivalent: "").submenu = translation

        let edit = NSMenu(title: "Edit")
        for (name, key) in [("Undo", "z"), ("Cut", "x"), ("Copy", "c"), ("Paste", "v"), ("Select All", "a")] {
            edit.addItem(withTitle: name,
                         action: NSSelectorFromString(name == "Select All" ? "selectAll:" : name.lowercased() + ":"),
                         keyEquivalent: key)
        }
        menu.addItem(withTitle: edit.title, action: nil, keyEquivalent: "").submenu = edit

        let windows = NSMenu(title: "Window")
        windows.addItem(withTitle: "Close Window", action: #selector(closeActiveWindow), keyEquivalent: "w").target = self
        windows.addItem(withTitle: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windows.addItem(withTitle: "Zoom", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
        windows.addItem(.separator())
        windows.addItem(withTitle: "Bring All to Front",
                        action: #selector(NSApplication.arrangeInFront(_:)), keyEquivalent: "")
        menu.addItem(withTitle: windows.title, action: nil, keyEquivalent: "").submenu = windows

        let help = NSMenu(title: "Help")
        help.addItem(withTitle: "Inplace Translation Guide", action: #selector(openHelp), keyEquivalent: "?").target = self
        help.addItem(withTitle: "Privacy Policy", action: #selector(openPrivacyPolicy), keyEquivalent: "").target = self
        let support = help.addItem(withTitle: "Support Inplace Translation", action: nil, keyEquivalent: "")
        let links = NSMenu(title: support.title)
        for channel in DeveloperSupport.allCases {
            let item = links.addItem(withTitle: channel.rawValue, action: #selector(openSupport(_:)), keyEquivalent: "")
            item.target = self
            item.representedObject = channel
        }
        support.submenu = links
        support.isHidden = !DeveloperSupport.available(in: nil)
#if !DIRECT_DISTRIBUTION
        Task {
            support.isHidden = !DeveloperSupport.available(in: await Storefront.current?.countryCode)
            for await store in Storefront.updates {
                support.isHidden = !DeveloperSupport.available(in: store.countryCode)
            }
        }
#endif
        menu.addItem(withTitle: help.title, action: nil, keyEquivalent: "").submenu = help

        NSApp.mainMenu = menu
        NSApp.windowsMenu = windows
        NSApp.helpMenu = help
    }

    @objc private func openSupport(_ sender: NSMenuItem) {
        guard let channel = sender.representedObject as? DeveloperSupport else { return }
        Task {
#if !DIRECT_DISTRIBUTION
            guard DeveloperSupport.available(in: await Storefront.current?.countryCode) else { return }
#endif
            NSWorkspace.shared.open(channel.url)
        }
    }

    private func makeIconView() -> NSImageView {
        let icon = NSImageView(image: NSApp.applicationIconImage)
        icon.imageScaling = .scaleProportionallyUpOrDown
        icon.widthAnchor.constraint(equalToConstant: 96).isActive = true
        icon.heightAnchor.constraint(equalToConstant: 96).isActive = true
        return icon
    }

    private func showCentered(_ views: [NSView]) {
        window.makeKeyAndOrderFront(nil)
        let stack = NSStackView(views: views)
        stack.orientation = .vertical
        stack.alignment = .centerX
        stack.spacing = 16
        let view = NSView()
        window.contentView = view
        view.addSubview(stack)
        stack.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            stack.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            stack.centerYAnchor.constraint(equalTo: view.centerYAnchor),
        ])
    }

    private func showModelSetup() {
        let heading = NSTextField(labelWithString: "Download Translation Models")
        heading.font = .systemFont(ofSize: 20, weight: .semibold)
        heading.alignment = .center

        let detail = NSTextField(wrappingLabelWithString: """
        All speech recognition, translation, and voice synthesis run locally on this Mac.

        • Essentials (~4 GB): Live English ↔ Chinese translation with Whisper, Qwen3 4B, and all Kokoro voices. Additional models can be downloaded later when selected.
        • Full Set (~90 GB): Also includes Qwen3 8B, Qwen3.6 35B, Qwen3-Omni, and Qwen3-TTS for full offline use.
        """)
        detail.alignment = .left
        detail.preferredMaxLayoutWidth = 500
        detail.textColor = .secondaryLabelColor

        let essentials = NSButton(title: "Download Essentials (~4 GB)",
                                  target: self, action: #selector(downloadEssentials))
        essentials.bezelStyle = .rounded
        essentials.keyEquivalent = "\r"

        let all = NSButton(title: "Download All Models (~90 GB)",
                           target: self, action: #selector(downloadAll))
        all.bezelStyle = .rounded

        let buttons = NSStackView(views: [essentials, all])
        buttons.orientation = .horizontal
        buttons.spacing = 12

        showCentered([makeIconView(), heading, detail, buttons])
    }

    private func status(_ text: String, recover: Bool = false, busy: Bool = false) {
        message.stringValue = text
        message.alignment = .center
        message.preferredMaxLayoutWidth = 500

        var views: [NSView] = [makeIconView(), message]
        if busy {
            let spinner = NSProgressIndicator()
            spinner.style = .spinning
            spinner.controlSize = .small
            spinner.startAnimation(nil)
            views.append(spinner)
        }
        let retry = NSButton(title: "Try Again", target: self, action: #selector(start))
        let logButton = NSButton(title: "Show Log", target: self, action: #selector(showLog))
        let cancel = NSButton(title: "Cancel Download", target: self, action: #selector(cancelDownload))
        let buttons = NSStackView(views: preparing && !recover ? [cancel] : [retry, logButton])
        buttons.isHidden = !recover && !preparing
        logButton.isHidden = !files.fileExists(atPath: logURL.path)
        views.append(buttons)

        showCentered(views)
    }

    @objc private func closeActiveWindow() {
        NSApp.keyWindow?.performClose(nil)
    }

    @objc private func openHelp() {
        NSWorkspace.shared.open(helpURL)
    }

    @objc private func openPrivacyPolicy() {
        NSWorkspace.shared.open(privacyURL)
    }

    @objc private func showLog() {
        if files.fileExists(atPath: logURL.path) {
            NSWorkspace.shared.open(logURL)
        } else {
            showFolder()
        }
    }

    @objc private func showFolder() {
        try? files.createDirectory(at: dataDirectory, withIntermediateDirectories: true)
        NSWorkspace.shared.open(dataDirectory)
    }

    @objc private func toggleSetup() {
        chooseNextLaunch.state = chooseNextLaunch.state == .on ? .off : .on
        UserDefaults.standard.set(chooseNextLaunch.state == .off, forKey: "modelsReady")
    }

    @objc private func cancelDownload() {
        cancelled = true
        service?.terminate()
    }

    @objc private func downloadEssentials() {
        beginDownload("--default")
    }

    @objc private func downloadAll() {
        beginDownload("--all")
    }

    private func beginDownload(_ selection: String) {
        guard service == nil else { return }
        preparing = true
        cancelled = false
        status("Checking local models…", busy: true)
        launch(script: "model_setup.py", arguments: [selection])
    }

    @objc private func clearDownloadedModels() {
        let alert = NSAlert()
        alert.alertStyle = .warning
        alert.messageText = "Clear downloaded models?"
        alert.informativeText = """
        This removes downloaded speech, translation, and voice models from this app's local storage so you can free disk space or re-download them cleanly. Your settings and glossary are kept.
        """
        alert.addButton(withTitle: "Clear Models")
        alert.addButton(withTitle: "Cancel")
        guard alert.runModal() == .alertFirstButtonReturn else { return }

        UserDefaults.standard.set(false, forKey: "modelsReady")
        preparedThisLaunch = false
        chooseNextLaunch.state = .on
        if let service, service.isRunning {
            clearingModels = true
            captionWindow?.close()
            console.loadHTMLString("", baseURL: nil)
            status("Stopping translation service…", busy: true)
            service.terminate()
            return
        }
        removeModelCaches()
        showModelSetup()
    }

    private func removeModelCaches() {
        let home = files.homeDirectoryForCurrentUser
        let paths = [
            home.appendingPathComponent(".cache/huggingface"),
            home.appendingPathComponent(".cache/piper-voices"),
            home.appendingPathComponent(".cache/torch"),
            home.appendingPathComponent("nltk_data"),
            dataDirectory.appendingPathComponent("english-3.8.0"),
            dataDirectory.appendingPathComponent("silero_vad.jit"),
            dataDirectory.appendingPathComponent("cache"),
        ]
        for path in paths {
            try? files.removeItem(at: path)
        }
    }

    private func bundledPythonURL() -> URL {
        if let frameworks = Bundle.main.privateFrameworksURL {
            let candidate = frameworks.appendingPathComponent("runtime/bin/python")
            if files.isExecutableFile(atPath: candidate.path) {
                return candidate
            }
        }
        return Bundle.main.resourceURL!.appendingPathComponent("runtime/bin/python")
    }

    @objc private func start() {
        guard service == nil else { return }
        let noStart = CommandLine.arguments.contains("--no-start")
        if !preparedThisLaunch && !UserDefaults.standard.bool(forKey: "modelsReady") {
            showModelSetup()
            return
        }
        preparedThisLaunch = true
        if !noStart {
            switch AVCaptureDevice.authorizationStatus(for: .audio) {
            case .notDetermined:
                status("Allow microphone access to translate speech from the selected input.", busy: true)
                AVCaptureDevice.requestAccess(for: .audio) { _ in
                    DispatchQueue.main.async { self.start() }
                }
                return
            case .authorized:
                break
            default:
                status("Allow Inplace Translation in System Settings → Privacy & Security → Microphone, then try again.", recover: true)
                return
            }
        }
        status("Starting the translation console…", busy: true)
        launch(script: "bridge.py", arguments: noStart ? ["--no-start"] : [])
    }

    /// The log includes transcripts. Keep only the most recent part, starting on a whole line.
    private func trimLog(_ log: FileHandle, limit: UInt64 = 256 * 1024) throws {
        let end = try log.seekToEnd()
        guard end > limit else { return }
        try log.seek(toOffset: end - limit)
        let tail = try log.readToEnd() ?? Data()
        let start = tail.firstIndex(of: 0x0A).map { $0 + 1 } ?? tail.startIndex
        try log.truncate(atOffset: 0)
        try log.write(contentsOf: tail[start...])
    }

    private func launch(script: String, arguments: [String]) {
        let resources = Bundle.main.resourceURL!
        let child = Process()
        child.executableURL = bundledPythonURL()
        child.currentDirectoryURL = dataDirectory
        child.arguments = ["-B", "-s", resources.appendingPathComponent(script).path] + arguments
        // Launching from a developer shell must behave just like launching from Finder.
        var environment = ProcessInfo.processInfo.environment.filter { key, _ in
            !key.hasPrefix("PYTHON") && !key.hasPrefix("HF_") && !key.hasPrefix("DYLD_")
        }
        environment["INPLACE_DATA_DIR"] = dataDirectory.path
        environment["INPLACE_READY_FILE"] = ready.path
        environment["PYTHONUNBUFFERED"] = "1"
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        environment["PYTHONNOUSERSITE"] = "1"
        child.environment = environment
        do {
            try files.createDirectory(at: dataDirectory, withIntermediateDirectories: true)
            if !files.fileExists(atPath: logURL.path) {
                try Data().write(to: logURL, options: .withoutOverwriting)
            }
            let log = try FileHandle(forUpdating: logURL)
            defer { try? log.close() }
            try trimLog(log)
            try log.write(contentsOf: Data("\n=== App started \(Date()) ===\n".utf8))
            if preparing {
                let progress = Pipe()
                progress.fileHandleForReading.readabilityHandler = { handle in
                    let data = handle.availableData
                    if data.isEmpty {
                        handle.readabilityHandler = nil
                        return
                    }
                    let lines = String(decoding: data, as: UTF8.self).split(separator: "\n")
                    if let line = lines.last(where: { $0.hasPrefix("status:") }) {
                        let update = String(line.dropFirst("status:".count))
                        DispatchQueue.main.async {
                            if self.service === child { self.message.stringValue = update }
                        }
                    }
                }
                child.standardOutput = progress
            } else {
                child.standardOutput = log
            }
            child.standardError = log
            child.terminationHandler = { process in
                DispatchQueue.main.async { self.stopped(process) }
            }
            try child.run()
            service = child
            activity = ProcessInfo.processInfo.beginActivity(options: [.idleSystemSleepDisabled], reason: "Serving live translation")
            if preparing { return }
            readyTimer = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { _ in
                MainActor.assumeIsolated {
                    guard self.files.fileExists(atPath: self.ready.path) else { return }
                    self.readyTimer?.invalidate()
                    self.window.contentView = self.console
                    self.console.load(URLRequest(url: self.baseURL.appendingPathComponent("admin")))
                }
            }
        } catch {
            preparing = false
            status("Could not start translation. " + error.localizedDescription, recover: true)
        }
    }

    private func stopped(_ process: Process) {
        readyTimer?.invalidate()
        try? files.removeItem(at: ready)
        service = nil
        if let activity { ProcessInfo.processInfo.endActivity(activity) }
        activity = nil
        if quitting {
            NSApp.reply(toApplicationShouldTerminate: true)
        } else if clearingModels {
            clearingModels = false
            preparing = false
            removeModelCaches()
            showModelSetup()
        } else if preparing {
            preparing = false
            if process.terminationStatus == 0 && !cancelled {
                preparedThisLaunch = true
                if !CommandLine.arguments.contains("--no-start") {
                    UserDefaults.standard.set(true, forKey: "modelsReady")
                }
                chooseNextLaunch.state = .off
                start()
            } else if cancelled {
                showModelSetup()
            } else {
                status("Download failed. Check the internet connection and available disk space. Retry to reuse completed files.", recover: true)
            }
        } else {
            captionWindow?.close()
            console.loadHTMLString("", baseURL: nil)
            status("The translation service stopped (exit \(process.terminationStatus)). Check translation.log for the cause. If another translator is running, close it before retrying.", recover: true)
        }
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let service, service.isRunning else { return .terminateNow }
        quitting = true
        service.terminate()
        return .terminateLater
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if sender === captionWindow { return true }
        guard window.contentView === console else {
            NSApp.terminate(nil)
            return false
        }
        // Closing this window ends the session for every listener, so ask while one is live.
        console.evaluateJavaScript("['running', 'degraded'].includes(current?.state)") { live, _ in
            guard live as? Bool == true else { return NSApp.terminate(nil) }
            guard self.window.attachedSheet == nil else { return }
            let alert = NSAlert()
            alert.messageText = "Stop translating and quit?"
            alert.informativeText = "Closing this window ends live audio and captions for everyone listening."
            alert.addButton(withTitle: "Stop and Quit")
            alert.addButton(withTitle: "Keep Translating").keyEquivalent = "\u{1b}"
            alert.beginSheetModal(for: self.window) { response in
                if response == .alertFirstButtonReturn { NSApp.terminate(nil) }
            }
        }
        return false
    }

    func windowWillClose(_ notification: Notification) {
        if let closing = notification.object as? NSWindow, closing === captionWindow {
            captionWindow = nil
        }
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        guard action.request.url == baseURL.appendingPathComponent("captions") else {
            // The listener link opens in the default browser.
            if let url = action.request.url, ["http", "https"].contains(url.scheme) {
                NSWorkspace.shared.open(url)
            }
            return nil
        }
        if let existing = captionWindow, existing.isVisible {
            existing.makeKeyAndOrderFront(nil)
            return nil
        }
        // WKWebView has no public way to drop its opaque canvas, which hid the background
        // opacity setting. SwiftUI's WebView does. Both use the default data store, so the
        // caption page still receives the console's style changes as storage events.
        let captionConfiguration = WebPage.Configuration()
        captionConfiguration.userContentController.addUserScript(WKUserScript(
            source: "window.nativeCaptions = true;",
            injectionTime: .atDocumentStart, forMainFrameOnly: true))
        let page = WebPage(configuration: captionConfiguration)
        page.load(URLRequest(url: baseURL.appendingPathComponent("captions")))
        let captions = NSHostingView(rootView: WebView(page).webViewContentBackground(.hidden))
        captions.sizingOptions = []
        let size = NSSize(width: 900, height: 180)
        let panel = CaptionWindow(contentRect: NSRect(origin: .zero, size: size),
                                  styleMask: [.borderless, .resizable, .closable],
                                  backing: .buffered, defer: false)
        panel.delegate = self
        panel.isReleasedWhenClosed = false
        panel.title = "Live Captions"
        panel.minSize = NSSize(width: 320, height: 84)
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = false
        // Set explicitly, or clicks fall through wherever the background is fully transparent.
        panel.ignoresMouseEvents = false
        panel.contentView = CaptionSurface(webView: captions, size: size)
        panel.level = .floating
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        if !panel.setFrameUsingName("FloatingCaptions") { panel.center() }
        panel.setFrameAutosaveName("FloatingCaptions")
        panel.makeKeyAndOrderFront(nil)
        captionWindow = panel
        return nil
    }
}

@main
struct Main {
    @MainActor static func main() {
        let app = NSApplication.shared
        app.setActivationPolicy(.regular)
        let delegate = TranslationApp()
        app.delegate = delegate
        withExtendedLifetime(delegate) { app.run() }
    }
}
