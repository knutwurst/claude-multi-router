import Cocoa

final class OllamaSettings: NSObject {
    typealias Command = ([String], @escaping (Result<String, Error>) -> Void) -> Void

    private static let presets: [(String, String)] = [
        ("5 minutes", "5"), ("30 minutes", "30"), ("1 hour", "60"), ("4 hours", "240"), ("24 hours", "1440"), ("Until I unload it", "forever")
    ]
    private var sheet: NSWindow?
    private weak var parent: NSWindow?
    private var command: Command?
    private var keep = "30"
    private var busy = false
    private var names: [String] = []
    private var loaded: [Bool] = []
    private var managed = false
    private var running = false
    private let serverLabel = NSTextField(labelWithString: "Ollama: checking")
    private let serverButton = NSButton(title: "Start", target: nil, action: nil)
    private let autostart = NSButton(checkboxWithTitle: "Start and stop Ollama with the Router", target: nil, action: nil)
    private let rows = NSStackView()
    private let choice = NSPopUpButton()
    private let spinner = Design.spinner()
    private let message = NSTextField(wrappingLabelWithString: "")
    private let refreshButton = NSButton(title: "Refresh", target: nil, action: nil)
    private let closeButton = NSButton(title: "Close", target: nil, action: nil)

    func show(in window: NSWindow, command: @escaping Command) {
        guard sheet == nil else { return }
        parent = window
        self.command = command
        let panel = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 460, height: 380), styleMask: [.titled], backing: .buffered, defer: false)
        panel.title = "Local models"
        panel.isReleasedWhenClosed = false
        panel.contentView = makeContent()
        sheet = panel
        window.beginSheet(panel)
        run([], note: "Loading")
    }

    func makeContent() -> NSView {
        let title = NSTextField(labelWithString: "Local models")
        title.font = .systemFont(ofSize: 16, weight: .semibold)
        let detail = NSTextField(wrappingLabelWithString: "A loaded model answers sooner and keeps its cache, but occupies memory. The time starts again after each answer.")
        detail.font = .systemFont(ofSize: 12)
        detail.textColor = .secondaryLabelColor
        choice.target = self
        choice.action = #selector(keepSelected(_:))
        serverButton.target = self
        serverButton.action = #selector(toggleServer(_:))
        autostart.target = self
        autostart.action = #selector(autostartChanged(_:))
        let serverRow = NSStackView(views: [serverLabel, NSView(), serverButton])
        let keepRow = NSStackView(views: [NSTextField(labelWithString: "Keep loaded:"), choice])
        rows.orientation = .vertical
        rows.alignment = .leading
        rows.spacing = 10
        message.font = .systemFont(ofSize: 12)
        message.textColor = .secondaryLabelColor
        refreshButton.target = self
        refreshButton.action = #selector(refresh(_:))
        closeButton.target = self
        closeButton.action = #selector(close(_:))
        closeButton.keyEquivalent = "\u{1b}"
        let buttons = NSStackView(views: [refreshButton, spinner, NSView(), closeButton])
        // Long model lists scroll, so the buttons always stay on screen.
        let document = FlippedView()
        let scroll = NSScrollView()
        scroll.hasVerticalScroller = true
        scroll.borderType = .lineBorder
        for view in [document, rows] as [NSView] { view.translatesAutoresizingMaskIntoConstraints = false }
        rows.edgeInsets = NSEdgeInsets(top: 10, left: 12, bottom: 10, right: 12)
        document.addSubview(rows)
        scroll.documentView = document
        let root = NSStackView(views: [title, detail, serverRow, autostart, keepRow, scroll, message, buttons])
        root.orientation = .vertical
        root.alignment = .leading
        root.spacing = 12
        root.edgeInsets = NSEdgeInsets(top: 18, left: 20, bottom: 16, right: 20)
        root.translatesAutoresizingMaskIntoConstraints = false
        let content = NSView()
        content.addSubview(root)
        NSLayoutConstraint.activate([
            root.leadingAnchor.constraint(equalTo: content.leadingAnchor), root.trailingAnchor.constraint(equalTo: content.trailingAnchor),
            root.topAnchor.constraint(equalTo: content.topAnchor), root.bottomAnchor.constraint(equalTo: content.bottomAnchor),
            content.widthAnchor.constraint(equalToConstant: 460), content.heightAnchor.constraint(greaterThanOrEqualToConstant: 380),
            detail.widthAnchor.constraint(equalToConstant: 420), scroll.widthAnchor.constraint(equalToConstant: 420), scroll.heightAnchor.constraint(equalToConstant: 210),
            document.topAnchor.constraint(equalTo: scroll.contentView.topAnchor), document.leadingAnchor.constraint(equalTo: scroll.contentView.leadingAnchor), document.widthAnchor.constraint(equalTo: scroll.contentView.widthAnchor),
            rows.topAnchor.constraint(equalTo: document.topAnchor), rows.bottomAnchor.constraint(equalTo: document.bottomAnchor), rows.leadingAnchor.constraint(equalTo: document.leadingAnchor), rows.trailingAnchor.constraint(equalTo: document.trailingAnchor),
            serverRow.widthAnchor.constraint(equalToConstant: 420),
            message.widthAnchor.constraint(equalToConstant: 420), buttons.widthAnchor.constraint(equalToConstant: 420)
        ])
        updateChoice()
        return content
    }

    func update(_ raw: String) -> Bool {
        guard let data = raw.data(using: .utf8), let state = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let models = state["models"] as? [[String: Any]], let minutes = state["keep"] as? Int else { return false }
        keep = minutes < 0 ? "forever" : String(minutes)
        updateChoice()
        running = state["running"] as? Bool == true
        managed = state["managed"] as? Bool == true
        serverLabel.stringValue = !running ? "Ollama: stopped" : state["app"] as? Bool == true ? "Ollama: running in the Ollama app" : managed ? "Ollama: running in the background" : "Ollama: running, started outside the Router"
        serverButton.title = running ? "Stop" : "Start"
        autostart.state = state["autostart"] as? Bool == true ? .on : .off
        rows.arrangedSubviews.forEach { $0.removeFromSuperview() }
        names = []
        loaded = []
        for model in models {
            guard let name = model["name"] as? String else { continue }
            let active = model["loaded"] as? Bool == true
            // Memory counts in binary units like the Ollama card, disk space in decimal units like Finder.
            let size = String(format: "%.1f GB", (model["size"] as? Double ?? 0) / (active ? 1_073_741_824 : 1e9))
            var status = active ? "Loaded, \(size) of memory" : "Not loaded, \(size) on disk"
            if active {
                if let until = model["until"] as? Double {
                    status += ", until " + DateFormatter.localizedString(from: Date(timeIntervalSince1970: until), dateStyle: .none, timeStyle: .short)
                } else { status += ", until you unload it" }
            }
            let label = NSTextField(labelWithString: name)
            label.lineBreakMode = .byTruncatingMiddle
            label.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
            let info = NSTextField(labelWithString: status)
            info.font = .systemFont(ofSize: 11)
            info.textColor = active ? .labelColor : .secondaryLabelColor
            let text = NSStackView(views: [label, info])
            text.orientation = .vertical
            text.alignment = .leading
            text.spacing = 2
            let button = NSButton(title: active ? "Unload" : "Load", target: self, action: #selector(toggle(_:)))
            button.tag = names.count
            button.setAccessibilityLabel((active ? "Unload " : "Load ") + name)
            button.setContentHuggingPriority(.required, for: .horizontal)
            let row = NSStackView(views: [text, NSView(), button])
            rows.addArrangedSubview(row)
            row.widthAnchor.constraint(equalTo: rows.widthAnchor, constant: -24).isActive = true
            names.append(name)
            loaded.append(active)
        }
        if !running { message.stringValue = "Start Ollama to see its models." }
        else { message.stringValue = names.isEmpty ? "No local models installed." : "" }
        return true
    }

    private func updateChoice() {
        choice.removeAllItems()
        var options = Self.presets
        if !options.contains(where: { $0.1 == keep }) { options.insert(("\(keep) minutes", keep), at: 0) }
        for (title, value) in options {
            choice.addItem(withTitle: title)
            choice.lastItem?.representedObject = value
            if value == keep { choice.select(choice.lastItem) }
        }
        choice.menu?.addItem(.separator())
        choice.addItem(withTitle: "Custom")
    }

    private func run(_ arguments: [String], note: String) {
        guard !busy else { return }
        setBusy(true)
        message.stringValue = note
        command?(arguments) { [weak self] result in
            guard let self else { return }
            self.setBusy(false)
            switch result {
            case .success(let raw):
                if !self.update(raw) { self.message.stringValue = "The router returned an invalid list." }
                self.setBusy(false)
            case .failure(let error):
                self.updateChoice()
                self.message.stringValue = error.localizedDescription
                self.message.textColor = Design.critical
            }
        }
    }

    private func setBusy(_ value: Bool) {
        busy = value
        if value { spinner.startAnimation(nil); message.textColor = .secondaryLabelColor } else { spinner.stopAnimation(nil) }
        choice.isEnabled = !value
        refreshButton.isEnabled = !value
        autostart.isEnabled = !value
        serverButton.isEnabled = !value && (!running || managed)
        for case let row as NSStackView in rows.arrangedSubviews { row.arrangedSubviews.compactMap { $0 as? NSButton }.forEach { $0.isEnabled = !value } }
    }

    @objc private func toggle(_ sender: NSButton) {
        guard names.indices.contains(sender.tag) else { return }
        let name = names[sender.tag], active = loaded[sender.tag]
        run([active ? "unload" : "load", name], note: active ? "Unloading \(name)" : "Loading \(name). This can take a minute.")
    }

    @objc private func keepSelected(_ sender: Any?) {
        if let value = choice.selectedItem?.representedObject as? String {
            if value != keep { run(["keep", value], note: "Saving") }
            return
        }
        updateChoice()
        guard let sheet else { return }
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 200, height: 24))
        field.placeholderString = "Minutes"
        let alert = NSAlert()
        alert.messageText = "Keep models loaded for how many minutes?"
        alert.informativeText = "Enter 1 to 10080 minutes (7 days)."
        alert.accessoryView = field
        alert.addButton(withTitle: "Save")
        alert.addButton(withTitle: "Cancel")
        alert.window.initialFirstResponder = field
        alert.beginSheetModal(for: sheet) { [weak self] response in
            if response == .alertFirstButtonReturn { self?.run(["keep", field.stringValue.trimmingCharacters(in: .whitespaces)], note: "Saving") }
        }
    }

    @objc private func toggleServer(_ sender: Any?) {
        run([running ? "stop" : "start"], note: running ? "Stopping Ollama" : "Starting Ollama")
    }

    @objc private func autostartChanged(_ sender: Any?) {
        run(["autostart", autostart.state == .on ? "on" : "off"], note: "Saving")
    }

    @objc private func refresh(_ sender: Any?) { run([], note: "Loading") }

    @objc private func close(_ sender: Any?) {
        if let sheet { parent?.endSheet(sheet); sheet.orderOut(nil) }
        sheet = nil
    }
}
