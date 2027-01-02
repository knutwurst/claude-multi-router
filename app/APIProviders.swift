import AppKit

final class MenuAction: NSMenuItem {
    private let run: () -> Void
    init(_ title: String, checked: Bool = false, enabled: Bool = true, _ run: @escaping () -> Void) {
        self.run = run
        super.init(title: title, action: #selector(runItem), keyEquivalent: "")
        target = self
        state = checked ? .on : .off
        isEnabled = enabled
    }
    required init(coder: NSCoder) { fatalError("init(coder:) is not used") }
    // Not named perform(_:), because #selector would then pick NSObject's performSelector:.
    @objc private func runItem() { run() }
}

/// The "API Providers" page: accounts, Free Only, custom providers and failover.
final class APIProviders: NSObject {
    typealias Command = ([String], Data?, @escaping (Result<String, Error>) -> Void) -> Void

    struct Account: Decodable { let id: String; let title: String }
    struct Accounts: Decodable { let selected: String?; let items: [Account] }
    struct Provider: Decodable {
        let id: String
        let label: String
        let enabled: Bool
        let has_key: Bool
        let adapter: String
        let base_url: String
        let symbol: String
        let note: String
        let custom: Bool
        let keychain: Bool
        let free_only: Bool
        let account_switch: Bool
        let free_proof: String?
        let free_reason: String
        let unfunded: [String]
        let accounts: Accounts
        let models: [String]
        let available_models: [String]
    }
    struct KeyHint: Decodable { let provider: String; let account: String; let hint: String; let also: [String] }
    struct Failover: Decodable { let enabled: Bool; let chain: [[String]] }

    /// The key in config.json that DeepSeek and Kimi had before they could have several accounts.
    private static let mainAccount = "main"

    var command: Command?
    var onChange: (() -> Void)?
    var onSaved: (() -> Void)?
    var report: ((String, Bool) -> Void)?
    var window: (() -> NSWindow?)?

    private var all: [Provider] = []
    private var failover = Failover(enabled: false, chain: [])
    private var selected = ""
    private var busy = false
    private var hints: [KeyHint] = []

    private var services: [Provider] { all.filter(\.keychain) }
    private var current: Provider? { services.first { $0.id == selected } ?? services.first }

    /// Selects the provider shown on the page. It may be called before the list is loaded.
    func select(_ id: String) { selected = id }

    func load() {
        hints = []
        command?(["providers"], nil) { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let raw):
                do { self.all = try JSONDecoder().decode([Provider].self, from: Data(raw.utf8)) }
                catch { self.report?("Could not read the provider list.", true) }
            case .failure(let error): self.report?(Self.reason(error), true)
            }
            self.command?(["failover"], nil) { [weak self] result in
                if case .success(let raw) = result, let value = try? JSONDecoder().decode(Failover.self, from: Data(raw.utf8)) { self?.failover = value }
                self?.onChange?()
                self?.command?(["key-hints"], nil) { [weak self] result in
                    guard case .success(let raw) = result, let value = try? JSONDecoder().decode([KeyHint].self, from: Data(raw.utf8)) else { return }
                    self?.hints = value
                    self?.onChange?()
                }
            }
        }
    }

    /// The shortened key as it is stored now, so the user can compare it with the original.
    private func savedKey(_ provider: String, _ account: String = APIProviders.mainAccount) -> String {
        guard let row = hints.first(where: { $0.provider == provider && $0.account == account }) else { return "" }
        return "Saved: \(row.hint)" + (row.also.isEmpty ? "" : "\nWarning: the same key is saved for \(row.also.joined(separator: ", ")).") + "\n"
    }

    private static func reason(_ error: Error) -> String {
        let last = error.localizedDescription.split(separator: "\n").last.map(String.init) ?? error.localizedDescription
        return last.hasPrefix("ValueError: ") ? String(last.dropFirst(12)) : last
    }

    private func run(_ arguments: [String], _ value: Any? = nil, done: String) {
        guard !busy else { report?("Please wait a moment.", false); return }
        busy = true
        report?("Saving", false)
        let input = value.flatMap { try? JSONSerialization.data(withJSONObject: $0) }
        command?(arguments, input) { [weak self] result in
            guard let self else { return }
            self.busy = false
            switch result {
            case .success(let raw):
                if arguments.first == "provider-save", let object = (try? JSONSerialization.jsonObject(with: Data(raw.utf8))) as? [String: Any], let id = object["id"] as? String { self.selected = id }
                self.report?(done, false)
                self.onSaved?()
            case .failure(let error): self.report?(Self.reason(error), true)
            }
            self.load()
        }
    }

    // MARK: Page

    func header() -> NSView {
        let picker = NSPopUpButton()
        picker.setAccessibilityLabel("Provider")
        let menu = NSMenu()
        for provider in services {
            let item = MenuAction(provider.label) { [weak self] in self?.selected = provider.id; self?.report?("", false); self?.onChange?() }
            item.image = NSImage(systemSymbolName: provider.symbol, accessibilityDescription: nil)
            menu.addItem(item)
        }
        picker.menu = menu
        picker.isEnabled = !services.isEmpty
        if let index = services.firstIndex(where: { $0.id == current?.id }) { picker.selectItem(at: index) }
        let add = NSButton(title: "Add provider", target: self, action: #selector(addProvider))
        let row = NSStackView(views: [Design.label("Provider", size: 13, weight: .medium), picker, NSView(), add])
        row.spacing = 10
        return row
    }

    var address: String? { current.map { "API address: " + $0.base_url } }
    var note: String? { current.flatMap { $0.note.isEmpty ? nil : $0.note } }

    var actions: [ProviderSettings.Action] {
        guard let provider = current else { return [] }
        var list: [ProviderSettings.Action] = [
            enabledAction(provider),
            .init(title: "Free Only", detail: provider.free_only && !provider.free_reason.isEmpty ? provider.free_reason : "Blocks every request that the Router cannot prove to be free.",
                  checked: { [weak self] in self?.current?.free_only ?? true }) { [weak self] in self?.toggleFreeOnly(provider) }
        ]
        if provider.free_proof == "account", let account = provider.accounts.selected {
            list.append(.init(title: "This account has no balance and no billing", detail: "Confirm this only after you checked it at \(provider.label). Turn it off if you add credit.",
                              checked: { [weak self] in self?.current?.unfunded.contains(account) ?? false }) { [weak self] in
                let on = !provider.unfunded.contains(account)
                self?.run(["confirm-unfunded", provider.id, account, on ? "on" : "off"], done: on ? "Account confirmed." : "Confirmation removed.")
            })
        }
        list.append(switchAction(provider))
        list.append(.init(title: "Failover for all services", detail: "Continues with the next model below if a service reports a limit (HTTP 429 or 503). A fallback sends the whole chat to another company.",
                          checked: { [weak self] in self?.failover.enabled ?? false }) { [weak self] in
            guard let self else { return }
            self.saveFailover(enabled: !self.failover.enabled, chain: self.failover.chain)
        })
        let account = provider.accounts.items.first { $0.id == provider.accounts.selected }
        list.append(.init(title: "Account", detail: account.map { "In use: \($0.title). Limits count for each account." } ?? "No API key saved. Keys are stored in the macOS Keychain.",
                          button: account?.title ?? "Add key", menu: { [weak self] in self?.accountMenu(provider) ?? [] }) {})
        if let account {
            list.append(.init(title: "API key", detail: savedKey(provider.id, account.id) + "Replaces the saved key of \(account.title).", button: "Change key") { [weak self] in self?.changeKey(provider, account) })
            list.append(.init(title: "Remove account", detail: "Deletes \(account.title) and its key from this Mac.", button: "Remove") { [weak self] in self?.removeAccount(provider, account) })
        }
        if provider.custom {
            list.append(.init(title: "Custom provider", detail: provider.adapter == "openai_chat" ? "OpenAI-compatible API" : "Anthropic-compatible API", button: "Change", menu: { [weak self] in
                [MenuAction("Edit") { self?.editProvider(provider) }, MenuAction("Remove") { self?.removeProvider(provider) }]
            }) {})
        }
        let order = failover.chain.enumerated().map { "\($0.offset + 1). \(name($0.element))" }.joined(separator: "\n")
        list.append(.init(title: "Fallback order", detail: order.isEmpty ? "No fallback chosen." : order, button: "Change", menu: { [weak self] in self?.failoverMenu() ?? [] }) {})
        return list
    }

    /// The on/off switch, also used on the DeepSeek and Kimi pages.
    private func enabledAction(_ provider: Provider) -> ProviderSettings.Action {
        .init(title: "Use \(provider.label)", detail: "Turn this off to hide the models and the card. The key and the settings stay saved.",
              checked: { [weak self] in self?.all.first { $0.id == provider.id }?.enabled ?? true }) { [weak self] in
            self?.run(["provider-enabled", provider.id, provider.enabled ? "off" : "on"], done: provider.enabled ? "\(provider.label) is off." : "\(provider.label) is on.")
        }
    }

    /// Always visible, so you can see that a service takes several keys.
    private func switchAction(_ provider: Provider) -> ProviderSettings.Action {
        guard provider.accounts.items.count > 1 else {
            return .init(title: "Switch accounts at a limit", detail: "Needs a second account. The Router can then continue with the next key when one reaches its limit.", button: "Add account") { [weak self] in self?.addAccount(provider) }
        }
        let terms = provider.keychain ? "Many services do not allow several free accounts." : "It also switches when the balance is empty (HTTP 402)."
        return .init(title: "Switch accounts at a limit", detail: "Continues with your next account when the service reports a limit (HTTP 429). Two keys of one account share its limit. " + terms,
                     checked: { [weak self] in self?.all.first { $0.id == provider.id }?.account_switch ?? false }) { [weak self] in
            let on = !provider.account_switch
            self?.run(["account-switch", provider.id, on ? "on" : "off"], done: on ? "Account switch is on." : "Account switch is off.")
        }
    }

    /// Actions for a service with its own settings page.
    func ownPageActions(_ id: String) -> [ProviderSettings.Action] {
        guard let provider = all.first(where: { $0.id == id }) else { return [] }
        guard provider.has_key || !provider.accounts.items.isEmpty else { return [enabledAction(provider)] }
        let account = provider.accounts.items.first { $0.id == provider.accounts.selected }
        var list = [enabledAction(provider), switchAction(provider),
                    .init(title: "Account", detail: account.map { "In use: \($0.title)." } ?? "No account selected.", button: account?.title ?? "Choose", menu: { [weak self] in self?.accountMenu(provider) ?? [] }) {}]
        if let account, account.id != Self.mainAccount {
            list.append(.init(title: "Key of \(account.title)", detail: savedKey(provider.id, account.id) + "Stored in the macOS Keychain.", button: "Change key") { [weak self] in self?.changeKey(provider, account) })
        }
        if let main = provider.accounts.items.first(where: { $0.id == Self.mainAccount }) {
            list.append(.init(title: "Remove key of \(main.title)", detail: savedKey(provider.id) + "Deletes the \(main.title) keys for all \(provider.label) addresses from this Mac. Other accounts stay.", button: "Remove") { [weak self] in self?.removeAccount(provider, main) })
        }
        return list
    }

    // MARK: Accounts

    private func accountMenu(_ provider: Provider) -> [NSMenuItem] {
        var items: [NSMenuItem] = provider.accounts.items.map { account in
            MenuAction(account.title, checked: account.id == provider.accounts.selected) { [weak self] in
                self?.run(["provider-account-select", provider.id, account.id], done: "\(account.title) is in use.")
            }
        }
        if !items.isEmpty { items.append(.separator()) }
        items.append(MenuAction("Add account") { [weak self] in self?.addAccount(provider) })
        // Each list names all accounts, so you can change one without putting it in use.
        func submenu(_ title: String, _ accounts: [Account], _ action: @escaping (Account) -> Void) {
            guard !accounts.isEmpty else { return }
            let item = NSMenuItem(title: title, action: nil, keyEquivalent: "")
            let menu = NSMenu()
            accounts.forEach { account in menu.addItem(MenuAction(account.title) { action(account) }) }
            item.submenu = menu
            items.append(item)
        }
        let all = provider.accounts.items
        submenu("Rename", all) { [weak self] in self?.renameAccount(provider, $0) }
        submenu("Change key", all.filter { $0.id != Self.mainAccount }) { [weak self] in self?.changeKey(provider, $0) }
        submenu("Remove", all) { [weak self] in self?.removeAccount(provider, $0) }
        return items
    }

    private func renameAccount(_ provider: Provider, _ account: Account) {
        let title = field("Account name", account.title)
        form("Rename the \(provider.label) account \(account.title)", detail: "Only the name changes. The key and the limit counts stay.",
             rows: [("Name", title)], action: "Rename") { [weak self] in
            self?.run(["provider-account-rename", provider.id, account.id], ["title": title.stringValue], done: "Account renamed.")
        }
    }

    private func removeAccount(_ provider: Provider, _ account: Account) {
        Design.confirm("Remove the \(provider.label) account \(account.title)?", detail: account.id == Self.mainAccount ? "This deletes its keys for all \(provider.label) addresses from this Mac. They stay valid at \(provider.label)." : "This deletes the key from this Mac. The key stays valid at \(provider.label).", action: "Remove", destructive: true, in: window?()) { [weak self] in
            if $0 { self?.run(account.id == Self.mainAccount ? ["provider-key-remove", provider.id] : ["provider-account-remove", provider.id, account.id], done: "Account removed.") }
        }
    }

    private func addAccount(_ provider: Provider) {
        let title = field("Account name", provider.accounts.items.isEmpty ? "Default" : "")
        let key = NSSecureTextField()
        key.placeholderString = "API key"
        key.setAccessibilityLabel("\(provider.label) API key")
        form("Add a \(provider.label) account", detail: "The key goes into the macOS Keychain. You can add several subscriptions, each with its own limits. Check the terms of the service before you use more than one free account.",
             rows: [("Name", title), ("API key", key)], action: "Save key") { [weak self] in
            let value = ["title": title.stringValue, "key": key.stringValue]
            key.stringValue = ""
            let current = provider.accounts.items.first { $0.id == provider.accounts.selected }
            self?.run(["provider-account-add", provider.id], value, done: "Key saved." + (current.map { " \($0.title) stays in use." } ?? ""))
        }
    }

    private func changeKey(_ provider: Provider, _ account: Account) {
        let key = NSSecureTextField()
        key.placeholderString = "API key"
        key.setAccessibilityLabel("New \(provider.label) API key")
        form("Change the \(provider.label) key of \(account.title)", detail: "The new key replaces the old one in the macOS Keychain. The Router starts new limit counts for it. The old key stays valid until you delete it at \(provider.label).",
             rows: [("New key", key)], action: "Save key") { [weak self] in
            let value = ["key": key.stringValue]
            key.stringValue = ""
            self?.run(["provider-account-key", provider.id, account.id], value, done: "Key changed.")
        }
    }

    private func toggleFreeOnly(_ provider: Provider) {
        guard provider.free_only else { run(["free-only", provider.id, "on"], done: "Free Only is on."); return }
        Design.confirm("Turn off Free Only for \(provider.label)?", detail: "Requests to \(provider.label) can cost money.", action: "Turn off", destructive: true, in: window?()) { [weak self] in
            if $0 { self?.run(["free-only", provider.id, "off"], done: "Free Only is off.") } else { self?.onChange?() }
        }
    }

    // MARK: Custom providers

    @objc private func addProvider() { editProvider(nil) }

    private func editProvider(_ provider: Provider?) {
        let name = field("My provider", provider?.label ?? "")
        let address = field("https://api.example.com/v1", provider?.base_url ?? "")
        let kind = NSPopUpButton()
        kind.addItems(withTitles: ["OpenAI-compatible", "Anthropic-compatible"])
        kind.selectItem(at: provider?.adapter == "anthropic" ? 1 : 0)
        let billing = NSPopUpButton()
        billing.addItems(withTitles: ["Free models only", "Paid requests allowed"])
        billing.selectItem(at: provider?.free_only == false ? 1 : 0)
        let models = field("Optional, separated by commas", provider?.models.joined(separator: ", ") ?? "")
        form(provider == nil ? "Add a provider" : "Edit \(provider?.label ?? "")", detail: "The Router loads the model list from this address. Model IDs are only needed if the service has no list.",
             rows: [("Name", name), ("API address", address), ("API type", kind), ("Cost", billing), ("Model IDs", models)], action: "Save") { [weak self] in
            var value: [String: Any] = ["label": name.stringValue, "base_url": address.stringValue.trimmingCharacters(in: .whitespacesAndNewlines),
                "free_only": billing.indexOfSelectedItem == 0, "adapter": kind.indexOfSelectedItem == 1 ? "anthropic" : "openai_chat",
                "models": models.stringValue.split(separator: ",").map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !$0.isEmpty }]
            if let provider { value["id"] = provider.id }
            self?.run(["provider-save"], value, done: "Provider saved.")
        }
    }

    private func removeProvider(_ provider: Provider) {
        Design.confirm("Remove \(provider.label)?", detail: "This deletes the provider, its keys and its usage totals from this Mac.", action: "Remove", destructive: true, in: window?()) { [weak self] in
            if $0 { self?.selected = ""; self?.run(["provider-remove", provider.id], done: "Provider removed.") }
        }
    }

    private func field(_ placeholder: String, _ value: String) -> NSTextField {
        let field = NSTextField(string: value)
        field.placeholderString = placeholder
        return field
    }

    private func form(_ title: String, detail: String, rows: [(String, NSView)], action: String, save: @escaping () -> Void) {
        guard let window = window?() else { return }
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = detail
        let grid = NSGridView(views: rows.map { [Design.label($0.0, size: 12), $0.1] })
        grid.rowSpacing = 8
        grid.column(at: 0).xPlacement = .trailing
        for (label, view) in rows {
            view.widthAnchor.constraint(equalToConstant: 250).isActive = true
            if view.accessibilityLabel()?.isEmpty != false { view.setAccessibilityLabel(label) }
        }
        grid.frame = NSRect(origin: .zero, size: grid.fittingSize)
        alert.accessoryView = grid
        alert.addButton(withTitle: action)
        alert.addButton(withTitle: "Cancel")
        alert.window.initialFirstResponder = rows.first?.1
        alert.beginSheetModal(for: window) { if $0 == .alertFirstButtonReturn { save() } }
    }

    // MARK: Failover

    private func name(_ route: [String]) -> String { "\(all.first { $0.id == route[0] }?.label ?? route[0]) · \(route[1])" }

    private func saveFailover(enabled: Bool, chain: [[String]]) {
        run(["set-failover"], ["enabled": enabled, "chain": chain], done: "Failover saved.")
    }

    private func failoverMenu() -> [NSMenuItem] {
        let chain = failover.chain
        let add = NSMenuItem(title: "Add", action: nil, keyEquivalent: "")
        let services = NSMenu()
        for provider in all {
            let free = provider.available_models.filter { !chain.contains([provider.id, $0]) }
            guard !free.isEmpty else { continue }
            let item = NSMenuItem(title: provider.label, action: nil, keyEquivalent: "")
            let models = NSMenu()
            for model in free { models.addItem(MenuAction(model) { [weak self] in self?.saveFailover(enabled: self?.failover.enabled ?? false, chain: chain + [[provider.id, model]]) }) }
            item.submenu = models
            services.addItem(item)
        }
        if services.items.isEmpty { services.addItem(MenuAction("Save an API key first", enabled: false) {}); services.autoenablesItems = false }
        add.submenu = services
        var items = [add]
        for (index, route) in chain.enumerated() {
            let item = NSMenuItem(title: "\(index + 1). \(name(route))", action: nil, keyEquivalent: "")
            let menu = NSMenu()
            func change(_ title: String, _ edit: @escaping (inout [[String]]) -> Void) {
                menu.addItem(MenuAction(title) { [weak self] in
                    var next = chain
                    edit(&next)
                    self?.saveFailover(enabled: self?.failover.enabled ?? false, chain: next)
                })
            }
            if index > 0 { change("Move up") { $0.swapAt(index, index - 1) } }
            if index + 1 < chain.count { change("Move down") { $0.swapAt(index, index + 1) } }
            change("Remove") { $0.remove(at: index) }
            item.submenu = menu
            items.append(item)
        }
        return items
    }
}
