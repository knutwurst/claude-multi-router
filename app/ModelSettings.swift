import Cocoa

final class ModelSettings: NSObject {
    private struct Entry {
        let provider: String
        let model: String?
        let button: NSButton
    }

    private var entries: [Entry] = []
    private var sheet: NSWindow?
    private weak var parent: NSWindow?
    private let message = NSTextField(wrappingLabelWithString: "")
    private let saveButton = NSButton(title: "Save", target: nil, action: nil)
    private let cancelButton = NSButton(title: "Cancel", target: nil, action: nil)
    private var save: ((Data) -> Void)?

    func show(_ raw: String, in window: NSWindow, save: @escaping (Data) -> Void) -> Bool {
        guard sheet == nil, let data = raw.data(using: .utf8),
              let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let providers = object["providers"] as? [[String: Any]] else { return false }
        parent = window
        self.save = save
        entries = []
        let list = NSStackView()
        list.orientation = .vertical
        list.alignment = .leading
        list.spacing = 5
        list.edgeInsets = NSEdgeInsets(top: 12, left: 14, bottom: 12, right: 14)
        for provider in providers {
            guard let id = provider["id"] as? String, let label = provider["label"] as? String else { continue }
            let available = provider["available"] as? Bool == true
            let toggle = NSButton(checkboxWithTitle: available ? label : "\(label) (\(["pool", "pool-only"].contains(id) ? "needs CodexPool, not public yet" : "not available"))", target: self, action: #selector(selectionChanged(_:)))
            toggle.font = .systemFont(ofSize: 13, weight: .semibold)
            toggle.state = provider["enabled"] as? Bool == true ? .on : .off
            if let last = list.arrangedSubviews.last { list.setCustomSpacing(14, after: last) }
            list.addArrangedSubview(toggle)
            entries.append(Entry(provider: id, model: nil, button: toggle))
            for model in provider["models"] as? [[String: Any]] ?? [] {
                guard let name = model["id"] as? String else { continue }
                let item = NSButton(checkboxWithTitle: name, target: self, action: #selector(selectionChanged(_:)))
                item.state = model["enabled"] as? Bool == true ? .on : .off
                let row = NSStackView(views: [item])
                if model["images"] as? Bool == false {
                    let tag = Design.label("No images", size: 11, color: .secondaryLabelColor)
                    tag.toolTip = "This model reads text only. Requests with an image fail."
                    row.addArrangedSubview(tag)
                }
                row.edgeInsets = NSEdgeInsets(top: 0, left: 22, bottom: 0, right: 0)
                list.addArrangedSubview(row)
                entries.append(Entry(provider: id, model: name, button: item))
            }
        }
        let document = FlippedView()
        document.translatesAutoresizingMaskIntoConstraints = false
        list.translatesAutoresizingMaskIntoConstraints = false
        document.addSubview(list)
        let scroll = NSScrollView()
        scroll.hasVerticalScroller = true
        scroll.borderType = .lineBorder
        scroll.documentView = document
        let title = NSTextField(labelWithString: "Select models")
        title.font = .systemFont(ofSize: 16, weight: .semibold)
        let detail = NSTextField(wrappingLabelWithString: "Unchecked services and models disappear from the plugin and from Third-party mode. Chats that still use them stop with an error until you choose another model.")
        detail.font = .systemFont(ofSize: 12)
        detail.textColor = .secondaryLabelColor
        message.font = .systemFont(ofSize: 12)
        message.textColor = Design.critical
        cancelButton.target = self
        cancelButton.action = #selector(cancel(_:))
        cancelButton.keyEquivalent = "\u{1b}"
        saveButton.target = self
        saveButton.action = #selector(submit(_:))
        saveButton.keyEquivalent = "\r"
        let buttons = NSStackView(views: [NSView(), cancelButton, saveButton])
        let root = NSStackView(views: [title, detail, scroll, message, buttons])
        root.orientation = .vertical
        root.alignment = .leading
        root.spacing = 10
        root.edgeInsets = NSEdgeInsets(top: 18, left: 20, bottom: 16, right: 20)
        root.translatesAutoresizingMaskIntoConstraints = false
        let panel = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 460, height: 560), styleMask: [.titled], backing: .buffered, defer: false)
        panel.title = "Select models"
        panel.isReleasedWhenClosed = false
        let content = NSView()
        content.addSubview(root)
        panel.contentView = content
        NSLayoutConstraint.activate([
            root.leadingAnchor.constraint(equalTo: content.leadingAnchor), root.trailingAnchor.constraint(equalTo: content.trailingAnchor),
            root.topAnchor.constraint(equalTo: content.topAnchor), root.bottomAnchor.constraint(equalTo: content.bottomAnchor),
            content.widthAnchor.constraint(equalToConstant: 460), content.heightAnchor.constraint(equalToConstant: 560),
            detail.widthAnchor.constraint(equalToConstant: 420), message.widthAnchor.constraint(equalToConstant: 420),
            scroll.widthAnchor.constraint(equalToConstant: 420), buttons.widthAnchor.constraint(equalToConstant: 420),
            document.topAnchor.constraint(equalTo: scroll.contentView.topAnchor), document.leadingAnchor.constraint(equalTo: scroll.contentView.leadingAnchor),
            document.widthAnchor.constraint(equalTo: scroll.contentView.widthAnchor),
            list.topAnchor.constraint(equalTo: document.topAnchor), list.bottomAnchor.constraint(equalTo: document.bottomAnchor),
            list.leadingAnchor.constraint(equalTo: document.leadingAnchor), list.trailingAnchor.constraint(equalTo: document.trailingAnchor)
        ])
        sheet = panel
        setBusy(false)
        refreshState()
        window.beginSheet(panel)
        return true
    }

    func finish(error: String?) {
        if let error {
            setBusy(false)
            refreshState()
            message.stringValue = error
        } else { close() }
    }

    @objc private func selectionChanged(_ sender: Any?) { refreshState() }

    private func refreshState() {
        let enabled = Set(entries.filter { $0.model == nil && $0.button.state == .on }.map(\.provider))
        for entry in entries where entry.model != nil { entry.button.isEnabled = enabled.contains(entry.provider) }
        let usable = entries.contains { $0.model != nil && $0.button.state == .on && enabled.contains($0.provider) }
        saveButton.isEnabled = usable
        message.stringValue = usable ? "" : "Keep at least one Third-party model enabled."
    }

    private func setBusy(_ busy: Bool) {
        saveButton.title = busy ? "Saving" : "Save"
        saveButton.isEnabled = !busy
        cancelButton.isEnabled = !busy
        entries.forEach { $0.button.isEnabled = !busy }
    }

    @objc private func submit(_ sender: Any?) {
        let hidden = entries.filter { $0.button.state == .off }
        let selection: [String: [String]] = [
            "hidden_providers": hidden.filter { $0.model == nil }.map(\.provider),
            "hidden_models": hidden.compactMap { entry in entry.model.map { "\(entry.provider):\($0)" } }
        ]
        guard let data = try? JSONSerialization.data(withJSONObject: selection) else { return }
        setBusy(true)
        save?(data)
    }

    @objc private func cancel(_ sender: Any?) { close() }

    private func close() {
        if let sheet { parent?.endSheet(sheet); sheet.orderOut(nil) }
        sheet = nil
        save = nil
        entries = []
    }
}
