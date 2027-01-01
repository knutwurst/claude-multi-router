import AppKit

final class ProviderSettings: NSObject, NSWindowDelegate, NSToolbarDelegate, NSTextFieldDelegate {
    typealias Command = (String, Data?, @escaping (Result<String, Error>) -> Void) -> Void
    struct Action {
        let title: String
        var detail = ""
        var button = ""
        var checked: (() -> Bool)? = nil
        var needsSavedPaths = false
        var menu: (() -> [NSMenuItem])? = nil
        let run: () -> Void
    }
    private struct Snapshot: Decodable {
        let configured: [String: String]
        let effective: [String: String?]
        let state: String
        let pool_config: String
    }
    private enum Kind { case file, directory, address }
    private struct Field {
        let id: String
        let label: String
        let kind: Kind
        init(_ id: String, _ label: String, _ kind: Kind) {
            self.id = id; self.label = label; self.kind = kind
        }
    }
    private struct Page {
        let title: String
        let symbol: String
        var fields: [Field] = []
        let note: String
        /// An HTTPS service that needs only an address and a key.
        static func api(_ title: String, id: String, symbol: String) -> Page {
            Page(title: title, symbol: symbol, fields: [.init(id + "_endpoint", "HTTPS API address", .address)],
                 note: "\(title) uses an API, not a local program. Requests go to the saved address. Use a separate key for a custom address.")
        }
    }
    private let pages: [Page] = [
        Page(title: "General", symbol: "gearshape", note: "Manage the app and its Claude Code integration."),
        Page(title: "Codex", symbol: "chevron.left.forwardslash.chevron.right",
             fields: [.init("codex_binary", "Executable", .file), .init("codex_home", "Default profile", .directory), .init("codex_temp_dir", "Temporary workspace root", .directory)],
             note: "Other accounts keep their own profiles. The Router creates an isolated folder for each workspace."),
        Page(title: "Claude Code", symbol: "sparkles",
             fields: [.init("claude_binary", "Executable", .file), .init("claude_config_dir", "Default profile", .directory), .init("claude_temp_dir", "Temporary workspace root", .directory)],
             note: "Other accounts keep their own profiles. The Router creates an isolated folder for each workspace."),
        Page(title: "Codex Pool", symbol: "person.2",
             fields: [.init("pool_binary", "Executable", .file), .init("pool_root", "Pool data folder", .directory), .init("pool_temp_dir", "Temporary workspace root", .directory)],
             note: "The Router reads pool.json from the data folder. Start on main must stay off."),
        .api("DeepSeek", id: "deepseek", symbol: "water.waves"),
        .api("Kimi", id: "kimi", symbol: "moon.stars"),
        Page(title: "API Providers", symbol: "network", note: "Connect services with an OpenAI- or Anthropic-compatible API, free or paid. Prompts, files and tool results of a chat go to the service you choose."),
        Page(title: "Ollama", symbol: "laptopcomputer",
             fields: [.init("ollama_binary", "Executable", .file), .init("ollama_models", "Model folder", .directory), .init("ollama_endpoint", "Local API address", .address)],
             note: "The executable and model folder apply when the Router starts Ollama. Stop managed Ollama before changing these settings."),
        Page(title: "About", symbol: "info.circle", note: "Use Codex, DeepSeek, Kimi, Ollama, Claude and other API models in Claude Code and Claude Desktop."),
    ]
    private var categories: [String] { pages.map(\.title) }
    private var window: NSWindow?
    let apis = APIProviders()
    private var showsAPIs: Bool { pages[page].title == "API Providers" }
    private var ownAPI: String? { ["DeepSeek": "deepseek", "Kimi": "kimi"][pages[page].title] }
    private let spinner = Design.spinner()
    private let body = NSStackView()
    private let message = Design.label("", size: 12, color: .secondaryLabelColor)
    private lazy var saveButton = NSButton(title: "Save changes", target: self, action: #selector(save))
    private var command: Command?
    private var general: [Action] = []
    private var providers: [String: [Action]] = [:]
    private var snapshot: Snapshot?
    private var draft: [String: String] = [:]
    private var inputs: [String: NSTextField] = [:]
    private var automaticButtons: [String: NSButton] = [:]
    private var visibleFields: [Int: Field] = [:]
    private var page = 0
    private var busy = false

    var activeWindow: NSWindow? { window?.isVisible == true ? window : nil }

    /// Shows the result of an action started here, next to the control that started it.
    func report(_ text: String, failed: Bool) {
        guard activeWindow != nil, !busy else { return }
        show(text, failed: failed)
    }

    private func show(_ text: String, failed: Bool = false) {
        message.stringValue = text
        message.textColor = failed ? Design.critical : .secondaryLabelColor
        message.toolTip = text.isEmpty ? nil : text
    }

    func show(command: @escaping Command, general: [Action], providers: [String: [Action]]) {
        self.command = command; self.general = general; self.providers = providers
        apis.window = { [weak self] in self?.window }
        apis.report = { [weak self] in self?.show($0, failed: $1) }
        apis.onChange = { [weak self] in
            guard let self, self.showsAPIs || self.ownAPI != nil, !self.busy else { return }
            self.capture()
            self.render(); self.updateState()
        }
        if window == nil { build() }
        apis.load()
        if window?.isVisible != true && !busy { load() }
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func build() {
        let panel = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 720, height: 630), styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
        panel.title = categories[page]
        let toolbar = NSToolbar(identifier: "RouterSettings")
        toolbar.delegate = self
        toolbar.displayMode = .iconAndLabel
        toolbar.allowsUserCustomization = false
        panel.toolbar = toolbar
        panel.toolbarStyle = .preference
        toolbar.selectedItemIdentifier = .init(categories[page])
        panel.isReleasedWhenClosed = false
        panel.minSize = NSSize(width: 625, height: 440)
        panel.delegate = self
        panel.center()
        stack(body, spacing: 14)
        let scroller = NSScrollView()
        scroller.hasVerticalScroller = true
        scroller.drawsBackground = false
        scroller.setContentHuggingPriority(.defaultLow, for: .vertical)
        let document = FlippedView()
        body.translatesAutoresizingMaskIntoConstraints = false
        document.addSubview(body)
        scroller.documentView = document
        document.translatesAutoresizingMaskIntoConstraints = false
        let fitHeight = body.bottomAnchor.constraint(equalTo: document.bottomAnchor, constant: -4)
        fitHeight.priority = .fittingSizeCompression
        NSLayoutConstraint.activate([
            fitHeight,
            document.heightAnchor.constraint(greaterThanOrEqualTo: scroller.contentView.heightAnchor),
            document.leadingAnchor.constraint(equalTo: scroller.contentView.leadingAnchor),
            document.topAnchor.constraint(equalTo: scroller.contentView.topAnchor),
            document.widthAnchor.constraint(equalTo: scroller.contentView.widthAnchor),
            body.topAnchor.constraint(equalTo: document.topAnchor, constant: 2),
            body.bottomAnchor.constraint(lessThanOrEqualTo: document.bottomAnchor, constant: -4),
            body.leadingAnchor.constraint(equalTo: document.leadingAnchor),
            body.trailingAnchor.constraint(equalTo: document.trailingAnchor),
        ])
        let close = NSButton(title: "Close", target: self, action: #selector(closeWindow))
        close.keyEquivalent = String(UnicodeScalar(27))
        saveButton.isEnabled = false
        saveButton.keyEquivalent = String(UnicodeScalar(13))
        let footer = NSStackView(views: [spinner, message, NSView(), close, saveButton])
        footer.spacing = 8
        message.maximumNumberOfLines = 2
        message.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        guard let content = panel.contentView else { return }
        let margin = Design.margin
        for view in [scroller, footer] as [NSView] {
            view.translatesAutoresizingMaskIntoConstraints = false
            content.addSubview(view)
            NSLayoutConstraint.activate([
                view.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: margin),
                view.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -margin),
            ])
        }
        NSLayoutConstraint.activate([
            scroller.topAnchor.constraint(equalTo: content.topAnchor, constant: 16),
            footer.topAnchor.constraint(equalTo: scroller.bottomAnchor, constant: 12),
            footer.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -16),
        ])
        window = panel
    }

    private func stack(_ view: NSStackView, spacing: CGFloat) {
        view.orientation = .vertical
        view.alignment = .leading
        view.spacing = spacing
    }

    private func row(_ view: NSView) {
        body.addArrangedSubview(view)
        view.widthAnchor.constraint(equalTo: body.widthAnchor).isActive = true
    }

    private func actionRow(_ action: Action, tag: Int) -> NSView {
        let text = NSStackView(views: [Design.label(action.title, size: 13, weight: .medium), Design.paragraph(action.detail)])
        stack(text, spacing: 2)
        let control: NSControl
        if let checked = action.checked {
            let toggle = NSSwitch()
            toggle.controlSize = .small
            toggle.state = checked() ? .on : .off
            toggle.setAccessibilityLabel(action.title)
            control = toggle
        } else if let items = action.menu {
            let popup = NSPopUpButton(frame: .zero, pullsDown: true)
            let menu = NSMenu()
            menu.addItem(NSMenuItem(title: action.button, action: nil, keyEquivalent: ""))
            items().forEach(menu.addItem)
            popup.menu = menu
            popup.setAccessibilityLabel(action.title)
            control = popup
        } else {
            control = NSButton(title: action.button, target: nil, action: nil)
        }
        if action.menu == nil {
            control.target = self
            control.action = #selector(runAction(_:))
        }
        control.tag = tag
        control.setContentCompressionResistancePriority(.required, for: .horizontal)
        control.setContentHuggingPriority(.required, for: .horizontal)
        let row = NSStackView(views: [text, control])
        row.distribution = .fill
        row.alignment = .centerY
        row.spacing = 16
        return row
    }

    private func card(_ views: [NSView], spacing: CGFloat = 6) -> NSView {
        let surface = Surface()
        let content = NSStackView(views: views)
        stack(content, spacing: spacing)
        content.translatesAutoresizingMaskIntoConstraints = false
        surface.addSubview(content)
        NSLayoutConstraint.activate([
            content.leadingAnchor.constraint(equalTo: surface.leadingAnchor, constant: 14),
            content.trailingAnchor.constraint(equalTo: surface.trailingAnchor, constant: -14),
            content.topAnchor.constraint(equalTo: surface.topAnchor, constant: 10),
            content.bottomAnchor.constraint(equalTo: surface.bottomAnchor, constant: -10),
        ])
        for view in views where view is NSStackView || view is Divider || (view as? NSTextField)?.maximumNumberOfLines == 0 {
            view.widthAnchor.constraint(equalTo: content.widthAnchor).isActive = true
        }
        return surface
    }

    private func detail(_ text: String, path: Bool = false) -> NSTextField {
        let label = NSTextField(wrappingLabelWithString: text)
        label.textColor = .secondaryLabelColor
        label.font = path ? .monospacedSystemFont(ofSize: 11, weight: .regular) : .systemFont(ofSize: 12)
        label.isSelectable = path
        label.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        label.maximumNumberOfLines = 0
        return label
    }

    private var actions: [Action] { showsAPIs ? apis.actions : page == 0 ? general : providers[pages[page].title, default: []] + (ownAPI.map(apis.ownPageActions) ?? []) }

    private func renderAbout() {
        let links = NSStackView(views: [About.link("github.com/knutwurst/claude-multi-router", to: About.repository), About.link("License", to: About.license), About.link("Additional terms", to: About.notice), NSView()])
        links.spacing = 14
        row(card([
            Design.label("Claude Multi Router \(About.version) · \(About.copyright)", size: 13, weight: .semibold),
            detail("The app comes with no warranty. You may share and change it under the GNU General Public License v3 or later. The Claude Code plugin is under the MIT License and includes code from Ollama for Claude Code."),
            links,
        ], spacing: 8))
        row(card([
            Design.label("If you like what I do, you can buy me a coffee.", size: 13, weight: .medium),
            detail(About.donationNote),
            About.coffeeButton("Support me on Ko-fi"),
        ], spacing: 8))
    }

    private func render() {
        for view in body.arrangedSubviews { body.removeArrangedSubview(view); view.removeFromSuperview() }
        inputs.removeAll(); automaticButtons.removeAll(); visibleFields.removeAll()
        let poolMissing = pages[page].title == "Codex Pool" && snapshot != nil && (snapshot?.effective["pool_binary"] ?? nil) == nil
        row(detail(poolMissing ? "Codex with Pool needs CodexPool, an extra tool that is not public. All other services work without it." : pages[page].note))
        if showsAPIs {
            row(card([apis.header()] + [apis.address.map { detail($0, path: true) }, apis.note.map { detail($0) }].compactMap { $0 }, spacing: 8))
        }
        if let snapshot {
            for (index, field) in pages[page].fields.enumerated() {
                let effective = snapshot.effective[field.id].flatMap { $0 } ?? "Not found"
                let input = NSTextField(string: draft[field.id, default: ""])
                input.placeholderString = "Automatic"
                input.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
                input.setAccessibilityLabel(field.label + " override")
                input.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
                input.delegate = self
                inputs[field.id] = input; visibleFields[index] = field
                let automatic = NSButton(title: "Use automatic", target: self, action: #selector(resetField(_:)))
                automatic.tag = index
                automatic.setAccessibilityLabel("Use automatic " + field.label.lowercased())
                automatic.isEnabled = !input.stringValue.isEmpty
                automaticButtons[field.id] = automatic
                automatic.toolTip = "Clear this override. Choose Save changes to apply it."
                var controls: [NSView] = [input]
                if field.kind != .address {
                    let browse = NSButton(title: "Choose", target: self, action: #selector(choose(_:)))
                    browse.tag = index
                    browse.setAccessibilityLabel("Choose " + field.label.lowercased())
                    controls.append(browse)
                }
                controls.append(automatic)
                let inputRow = NSStackView(views: controls)
                inputRow.spacing = 6
                row(card([Design.label(field.label, size: 13, weight: .semibold), inputRow, detail("In use: " + effective, path: true)]))
            }
            if pages[page].title == "Codex Pool" { row(detail("Configuration: " + snapshot.pool_config, path: true)) }
        }
        if !actions.isEmpty {
            let rows = actions.enumerated().map { index, action in (action.checked != nil, actionRow(action, tag: index)) }
            for toggles in [true, false] {
                let group = rows.filter { $0.0 == toggles }.map(\.1)
                guard !group.isEmpty else { continue }
                var views: [NSView] = []
                for item in group {
                    if !views.isEmpty {
                        let divider = Divider()
                        divider.heightAnchor.constraint(equalToConstant: 1).isActive = true
                        views.append(divider)
                    }
                    views.append(item)
                }
                row(card(views, spacing: 10))
            }
        }
        if page == categories.count - 1 { renderAbout() }
        if page == 0, let snapshot { row(detail("Router data: " + snapshot.state, path: true)) }
        window?.recalculateKeyViewLoop()
    }

    private func capture() {
        window?.makeFirstResponder(nil)
        for (key, input) in inputs { draft[key] = input.stringValue.trimmingCharacters(in: .whitespacesAndNewlines) }
    }

    private func setBusy(_ value: Bool) {
        busy = value
        if value { spinner.startAnimation(nil) } else { spinner.stopAnimation(nil) }
        controls(in: body).forEach { $0.isEnabled = !value }
        updateState()
    }

    private func controls(in view: NSView) -> [NSControl] {
        view.subviews.flatMap { child -> [NSControl] in
            if let control = child as? NSControl { return (control as? NSTextField)?.isEditable == false ? [] : [control] }
            return controls(in: child)
        }
    }

    private func updateState() {
        saveButton.isEnabled = !busy && hasChanges
        for (key, button) in automaticButtons { button.isEnabled = !busy && !draft[key, default: ""].isEmpty }
        window?.isDocumentEdited = hasChanges
    }

    private func edit(_ key: String, _ value: String) {
        inputs[key]?.stringValue = value
        draft[key] = value
        show("")
        updateState()
    }

    func controlTextDidChange(_ notification: Notification) {
        guard let input = notification.object as? NSTextField, let key = inputs.first(where: { $0.value === input })?.key else { return }
        draft[key] = input.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        show("")
        updateState()
    }

    func toolbarAllowedItemIdentifiers(_ toolbar: NSToolbar) -> [NSToolbarItem.Identifier] { categories.map { .init($0) } }
    func toolbarDefaultItemIdentifiers(_ toolbar: NSToolbar) -> [NSToolbarItem.Identifier] { toolbarAllowedItemIdentifiers(toolbar) }
    func toolbarSelectableItemIdentifiers(_ toolbar: NSToolbar) -> [NSToolbarItem.Identifier] { toolbarAllowedItemIdentifiers(toolbar) }
    func toolbar(_ toolbar: NSToolbar, itemForItemIdentifier identifier: NSToolbarItem.Identifier, willBeInsertedIntoToolbar flag: Bool) -> NSToolbarItem? {
        guard let index = categories.firstIndex(of: identifier.rawValue) else { return nil }
        let item = NSToolbarItem(itemIdentifier: identifier)
        item.label = categories[index]
        item.image = NSImage(systemSymbolName: pages[index].symbol, accessibilityDescription: categories[index])
        item.target = self
        item.action = #selector(switchPage(_:))
        return item
    }

    private func apply(_ result: Result<String, Error>, saved: Bool) {
        do {
            let data = Data(try result.get().utf8)
            let value = try JSONDecoder().decode(Snapshot.self, from: data)
            snapshot = value; draft = value.configured
            show(saved ? "Settings saved." : "")
        } catch {
            let output = error.localizedDescription
            let last = output.split(separator: Character(UnicodeScalar(10))).last.map(String.init) ?? output
            show(last.hasPrefix("ValueError: ") ? String(last.dropFirst(12)) : last, failed: true)
        }
        render(); setBusy(false)
    }

    private func load() {
        setBusy(true)
        show("Loading settings")
        command?("provider-paths", nil) { [weak self] in self?.apply($0, saved: false) }
    }

    @objc private func switchPage(_ sender: NSToolbarItem) {
        guard !busy, let index = categories.firstIndex(of: sender.itemIdentifier.rawValue) else {
            window?.toolbar?.selectedItemIdentifier = .init(categories[page])
            return
        }
        show("")
        select(index)
    }

    /// Also works while the paths load, because the About page does not need them.
    func showAbout() { select(categories.count - 1) }

    /// Opens the page that belongs to a card of the dashboard.
    func show(card: String) {
        let own = ["claude": "Claude Code", "codex": "Codex", "pool": "Codex Pool", "ollama": "Ollama", "deepseek": "DeepSeek", "kimi": "Kimi"]
        if own[card] == nil { apis.select(card) }
        show("")
        if let index = categories.firstIndex(of: own[card] ?? "API Providers") { select(index) }
    }

    private func select(_ index: Int) {
        capture(); page = index
        window?.title = categories[index]
        window?.toolbar?.selectedItemIdentifier = .init(categories[index])
        render(); updateState()
    }

    @objc private func save() {
        guard let snapshot, !busy else { return }
        capture()
        var changes: [String: Any] = [:]
        for key in Set(draft.keys).union(snapshot.configured.keys) where draft[key, default: ""] != snapshot.configured[key, default: ""] {
            if let value = draft[key], !value.isEmpty { changes[key] = value }
            else { changes[key] = NSNull() }
        }
        guard !changes.isEmpty else { return }
        guard let data = try? JSONSerialization.data(withJSONObject: changes) else { return }
        setBusy(true)
        show("Saving settings")
        command?("save-provider-paths", data) { [weak self] in self?.apply($0, saved: true) }
    }

    @objc private func resetField(_ sender: NSButton) {
        if let field = visibleFields[sender.tag] { edit(field.id, "") }
    }

    @objc private func choose(_ sender: NSButton) {
        guard let field = visibleFields[sender.tag], let window else { return }
        let picker = NSOpenPanel()
        picker.canChooseFiles = field.kind == .file
        picker.canChooseDirectories = field.kind == .directory
        picker.allowsMultipleSelection = false
        picker.title = "Choose " + field.label
        let text = inputs[field.id]?.stringValue ?? ""
        if !text.isEmpty {
            let url = URL(fileURLWithPath: (text as NSString).expandingTildeInPath)
            picker.directoryURL = field.kind == .directory ? url : url.deletingLastPathComponent()
        }
        picker.beginSheetModal(for: window) { [weak self] result in
            if result == .OK, let url = picker.url { self?.edit(field.id, url.path) }
        }
    }

    @objc private func runAction(_ sender: NSControl) {
        guard actions.indices.contains(sender.tag) else { return }
        let action = actions[sender.tag]
        capture()
        if action.needsSavedPaths, hasChanges { show("Save your changes first.", failed: true); return }
        action.run()
        if let checked = action.checked, let toggle = sender as? NSSwitch { toggle.state = checked() ? .on : .off }
    }

    private var hasChanges: Bool {
        guard let baseline = snapshot?.configured else { return false }
        return Set(draft.keys).union(baseline.keys).contains { draft[$0, default: ""] != baseline[$0, default: ""] }
    }

    @objc private func closeWindow() { window?.performClose(nil) }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        guard !busy else { return false }
        capture()
        guard hasChanges else { return true }
        let alert = NSAlert()
        alert.messageText = "Discard unsaved path changes?"
        alert.addButton(withTitle: "Keep Editing")
        alert.addButton(withTitle: "Discard Changes").hasDestructiveAction = true
        alert.beginSheetModal(for: sender) { result in
            if result == .alertSecondButtonReturn { sender.close() }
        }
        return false
    }
}
