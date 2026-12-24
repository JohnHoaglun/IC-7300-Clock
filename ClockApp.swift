import Cocoa

struct BackendResult {
    let output: String
    let status: Int32
}

func runBackend(action: String, port: String) -> BackendResult {
    guard ["status", "set"].contains(action),
          let resources = Bundle.main.resourceURL else {
        return BackendResult(output: "The application resources are unavailable.", status: 1)
    }
    let candidates = ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"]
    guard let python = candidates.first(where: { FileManager.default.isExecutableFile(atPath: $0) }) else {
        return BackendResult(output: "Python 3 was not found. Install Python 3 before using this app.", status: 1)
    }
    let script = resources.appendingPathComponent("clock_sync.py")
    guard FileManager.default.fileExists(atPath: script.path) else {
        return BackendResult(output: "The bundled clock utility is missing. Rebuild the application.", status: 1)
    }
    let process = Process()
    process.executableURL = URL(fileURLWithPath: python)
    process.arguments = ["-B", script.path, action, "--port", port]
    let pipe = Pipe()
    process.standardOutput = pipe
    process.standardError = pipe
    do {
        try process.run()
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        return BackendResult(output: String(data: data, encoding: .utf8) ?? "Unreadable utility output.",
                             status: process.terminationStatus)
    } catch {
        return BackendResult(output: "Could not start the clock utility: \(error.localizedDescription)", status: 1)
    }
}

final class ClockApp: NSObject, NSApplicationDelegate, NSWindowDelegate {
    var window: NSWindow!
    var portField: NSPopUpButton!
    var checkButton: NSButton!
    var syncButton: NSButton!
    var refreshButton: NSButton!
    var statusLabel: NSTextField!
    var outputView: NSTextView!
    var spinner: NSProgressIndicator!
    var busy = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        let appMenu = NSMenu()
        let item = NSMenuItem()
        appMenu.addItem(item)
        let submenu = NSMenu()
        submenu.addItem(withTitle: "Quit IC-7300 Clock", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        item.submenu = submenu
        NSApp.mainMenu = appMenu
        if let icon = NSImage(systemSymbolName: "clock", accessibilityDescription: "IC-7300 Clock") {
            NSApp.applicationIconImage = icon
        }
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 680, height: 500),
                          styleMask: [.titled, .closable, .miniaturizable], backing: .buffered, defer: false)
        window.title = "IC-7300 Clock"
        window.delegate = self
        window.center()
        let stack = NSStackView()
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 16
        stack.translatesAutoresizingMaskIntoConstraints = false
        window.contentView!.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.leadingAnchor.constraint(equalTo: window.contentView!.leadingAnchor, constant: 26),
            stack.trailingAnchor.constraint(equalTo: window.contentView!.trailingAnchor, constant: -26),
            stack.topAnchor.constraint(equalTo: window.contentView!.topAnchor, constant: 24),
            stack.bottomAnchor.constraint(equalTo: window.contentView!.bottomAnchor, constant: -24)
        ])
        let heading = NSTextField(labelWithString: "IC-7300 Clock")
        heading.font = .systemFont(ofSize: 26, weight: .semibold)
        stack.addArrangedSubview(heading)
        let detail = NSTextField(wrappingLabelWithString:
            "Check your radio’s clock or copy this Mac’s date, local time, and UTC offset.")
        detail.textColor = .secondaryLabelColor
        stack.addArrangedSubview(detail)
        portField = NSPopUpButton()
        portField.setAccessibilityLabel("Radio USB serial port")
        portField.widthAnchor.constraint(greaterThanOrEqualToConstant: 360).isActive = true
        refreshButton = NSButton(title: "Refresh", target: self, action: #selector(refreshPorts))
        let ports = NSStackView(views: [NSTextField(labelWithString: "USB port"), portField, refreshButton])
        ports.spacing = 10
        stack.addArrangedSubview(ports)
        checkButton = NSButton(title: "Check Clock", target: self, action: #selector(checkClock))
        syncButton = NSButton(title: "Sync from Mac", target: self, action: #selector(syncClock))
        syncButton.bezelStyle = .rounded
        spinner = NSProgressIndicator()
        spinner.style = .spinning
        spinner.controlSize = .small
        spinner.isDisplayedWhenStopped = false
        let buttons = NSStackView(views: [checkButton, syncButton, spinner])
        buttons.spacing = 12
        stack.addArrangedSubview(buttons)
        statusLabel = NSTextField(wrappingLabelWithString: "Ready. Check Clock reads only; Sync from Mac updates the radio.")
        statusLabel.font = .systemFont(ofSize: 13, weight: .medium)
        stack.addArrangedSubview(statusLabel)
        let scroll = NSScrollView()
        scroll.hasVerticalScroller = true
        scroll.borderType = .bezelBorder
        outputView = NSTextView()
        outputView.isEditable = false
        outputView.isSelectable = true
        outputView.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
        outputView.textContainerInset = NSSize(width: 10, height: 10)
        outputView.autoresizingMask = [.width]
        outputView.isVerticallyResizable = true
        outputView.textContainer?.widthTracksTextView = true
        scroll.documentView = outputView
        stack.addArrangedSubview(scroll)
        scroll.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true
        scroll.heightAnchor.constraint(greaterThanOrEqualToConstant: 180).isActive = true
        let footnote = NSTextField(wrappingLabelWithString:
            "Close RUMlogNG or other software using the radio first. Sync may take up to a minute. No background service runs.")
        footnote.font = .systemFont(ofSize: 11)
        footnote.textColor = .secondaryLabelColor
        stack.addArrangedSubview(footnote)
        refreshPorts()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc func refreshPorts() {
        let previous = portField.titleOfSelectedItem
        let names = ((try? FileManager.default.contentsOfDirectory(atPath: "/dev")) ?? [])
            .filter { $0.hasPrefix("cu.usbserial") || $0.hasPrefix("cu.SLAB_USBtoUART") }
            .sorted().map { "/dev/" + $0 }
        portField.removeAllItems()
        portField.addItems(withTitles: names.isEmpty ? ["No USB serial port found"] : names)
        if let previous = previous, names.contains(previous) { portField.selectItem(withTitle: previous) }
        portField.isEnabled = !names.isEmpty && !busy
        checkButton.isEnabled = !names.isEmpty && !busy
        syncButton.isEnabled = !names.isEmpty && !busy
        if names.isEmpty {
            statusLabel.stringValue = "Connect the IC-7300 by USB, then click Refresh."
        }
    }

    @objc func checkClock() { perform(action: "status") }
    @objc func syncClock() { perform(action: "set") }

    func perform(action: String) {
        guard !busy, let port = portField.titleOfSelectedItem, port.hasPrefix("/dev/cu.") else { return }
        busy = true
        checkButton.isEnabled = false
        syncButton.isEnabled = false
        refreshButton.isEnabled = false
        portField.isEnabled = false
        spinner.startAnimation(nil)
        statusLabel.stringValue = action == "set" ? "Syncing from the Mac… waiting for the next minute if needed." : "Reading the radio’s clock…"
        outputView.string = ""
        DispatchQueue.global(qos: .userInitiated).async {
            let result = runBackend(action: action, port: port)
            DispatchQueue.main.async {
                self.busy = false
                self.spinner.stopAnimation(nil)
                self.checkButton.isEnabled = true
                self.syncButton.isEnabled = true
                self.refreshButton.isEnabled = true
                self.portField.isEnabled = true
                self.statusLabel.stringValue = result.status == 0
                    ? (action == "set" ? "Clock synchronized and verified." : "Clock read successfully. No settings changed.")
                    : "Operation failed. See the details below."
                self.outputView.string = result.output
            }
        }
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if busy { statusLabel.stringValue = "Wait for the current operation to finish before closing." }
        return !busy
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if busy { statusLabel.stringValue = "Wait for the current operation to finish before quitting." }
        return busy ? .terminateCancel : .terminateNow
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

if CommandLine.arguments.contains("--check") {
    let args = CommandLine.arguments
    guard let index = args.firstIndex(of: "--port"), index + 1 < args.count else {
        fputs("Supply --port for the packaged read-only check.\n", stderr)
        exit(2)
    }
    let result = runBackend(action: "status", port: args[index + 1])
    print(result.output, terminator: "")
    exit(result.status)
}
let application = NSApplication.shared
let delegate = ClockApp()
application.delegate = delegate
application.run()
