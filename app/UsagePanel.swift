import AppKit
import CoreFoundation

final class AccountAction: NSObject {
    enum Kind { case select, add, remove }
    let kind: Kind
    let provider: String
    let account: String
    let title: String

    init(kind: Kind, provider: String, account: String, title: String) {
        self.kind = kind
        self.provider = provider
        self.account = account
        self.title = title
    }
}

final class FlippedView: NSView { override var isFlipped: Bool { true } }

final class UsageOverview: NSView {
    private static let gridTop = 24.0, gap = Double(Design.gap), cardHeight = 214.0
    /// Space the header, the footer and the window margins need next to the cards.
    private static let surroundings = 200.0
    private let grid = FlippedView()
    private let scroller = NSScrollView()
    private let sinceLabel = Design.label("", size: 12, weight: .medium, color: .secondaryLabelColor)
    private var ollama: [String: Any] = [:]
    private var cards: [CardInfo] = []
    private var cardViews: [CardView] = []
    private var dragging = false
    /// Cards with running requests and their models.
    var live: [String: [String]] = [:] { didSet { cardViews.forEach { $0.showLive(live[$0.id]) } } }
    func name(of card: String) -> String { cards.first { $0.id == card }?.service ?? card }
    private var waiting: String?
    private(set) var columns = 2
    private var width: Double { Design.width(columns: columns) }
    let resetButton = NSButton(title: "", target: nil, action: nil)
    /// Shows the remove buttons and the hidden cards.
    var isEditing = false {
        didSet {
            guard isEditing != oldValue else { return }
            redraw()
            updateLine()
            onEditing?(isEditing)
        }
    }
    var onEditing: ((Bool) -> Void)?
    private var contentHeight = UsageOverview.gridTop + UsageOverview.cardHeight * 2 + UsageOverview.gap

    override init(frame frameRect: NSRect) {
        super.init(frame: NSRect(x: 0, y: 0, width: Design.width(columns: 2), height: contentHeight))
        sinceLabel.frame = NSRect(x: -2, y: 0, width: 230, height: 16)
        addSubview(sinceLabel)
        resetButton.image = NSImage(systemSymbolName: "eraser", accessibilityDescription: "Reset usage totals")?.withSymbolConfiguration(.init(pointSize: 11, weight: .medium))
        resetButton.isBordered = false
        resetButton.contentTintColor = .secondaryLabelColor
        resetButton.toolTip = "Reset usage totals: sets requests and tokens to zero and starts a new counting period"
        resetButton.setAccessibilityLabel("Reset usage totals")
        addSubview(resetButton)
        pluginLabel.alignment = .right
        pluginButton.target = self
        pluginButton.action = #selector(installPlugin(_:))
        pluginButton.toolTip = "Installs the plugin of this app"
        pluginButton.controlSize = .small
        pluginButton.font = .systemFont(ofSize: 11)
        pluginButton.bezelStyle = .rounded
        for view in [pluginLabel, pluginButton] as [NSView] { view.isHidden = true; addSubview(view) }
        scroller.drawsBackground = false
        scroller.hasVerticalScroller = true
        scroller.scrollerStyle = .overlay
        scroller.verticalScrollElasticity = .none
        scroller.documentView = grid
        addSubview(scroller)
    }

    convenience init() { self.init(frame: .zero) }
    required init?(coder: NSCoder) { nil }

    override var isFlipped: Bool { true }
    override var intrinsicContentSize: NSSize { NSSize(width: width, height: contentHeight) }

    var onAccountAction: ((AccountAction) -> Void)?
    var onKeyAction: ((String, String) -> Void)?
    var onSettings: ((String) -> Void)?
    var onCardsChange: ((Data) -> Void)?
    var onOllamaAction: ((String) -> Void)?
    var onPluginInstall: (() -> Void)?
    private(set) var pluginState = ""
    /// Messages and the running installation use the same line, so the hint makes room for them.
    var hidesPluginHint = false { didSet { updateLine() } }
    private var pluginHint = false
    private var sinceLine = ""
    private(set) var pluginVersion: String?
    private let pluginLabel = Design.label("", size: 12, weight: .medium, color: Design.warning)
    private let pluginButton = NSButton(title: "", target: nil, action: nil)
    private var ollamaBusy: String?
    private var ollamaError: String?
    var onResize: (() -> Void)?
    private let poolServices = ["Codex with Pool", "Codex Pool"]
    private var accounts: [String: Any] = [:]
    private var poolLimits: [String: Any]?
    private var poolInstalled = true
    private let resetFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_GB")
        formatter.dateFormat = "d MMM, HH:mm"
        return formatter
    }()
    private let dayFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_GB")
        formatter.dateFormat = "d MMM"
        return formatter
    }()
    private var lastSnapshot = ""
    /// Stays available for a redraw while a card change is being saved.
    private var shownSnapshot = ""
    func render(_ raw: String) {
        guard !dragging else { waiting = raw; return }
        guard raw != lastSnapshot else { return }
        guard let data = raw.data(using: .utf8),
              let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return }
        lastSnapshot = raw
        shownSnapshot = raw
        accounts = object["accounts"] as? [String: Any] ?? [:]
        poolLimits = object["pool_limits"] as? [String: Any]
        poolInstalled = object["pool_installed"] as? Bool != false
        let since = object["since"] as? String ?? ""
        sinceLine = since.isEmpty ? "" : "Usage since \(sinceText(since))"
        showPlugin(object["plugin"] as? [String: Any] ?? [:])
        cards = (object["cards"] as? [[String: Any]] ?? []).compactMap(CardInfo.init)
        if let state = object["ollama"] as? [String: Any] { ollama = state }
        let rows = normalize(object["services"] as? [[String: Any]] ?? [])
        let activity = object["activity"] as? [[String: Any]] ?? []
        let visible = cards.filter(\.visible), hidden = cards.filter { !$0.visible }
        grid.subviews.forEach { $0.removeFromSuperview() }
        cardViews = visible.enumerated().map { index, info in
            let row = rows.first { $0["name"] as? String == info.service } ?? [:]
            let view = card(info, row, activity: activity, frame: slot(index))
            view.showLive(live[info.id])
            view.onDrag = { [weak self] in self?.drag($0, $1) }
            view.contextMenu = { [weak self] in self?.contextMenu(for: info) ?? NSMenu() }
            if isEditing { view.edit(removeButton: BadgeButton(card: info.id, service: info.service, adds: false, target: self, action: #selector(toggleCard(_:)))) }
            grid.addSubview(view)
            return view
        }
        let addsTile = !isEditing && (visible.isEmpty || (visible.count % columns != 0 && !hidden.isEmpty))
        if addsTile { grid.addSubview(AddCardTile(frame: slot(visible.count), target: self, action: #selector(startEditing(_:)))) }
        let lines = (visible.count + (addsTile ? 1 : 0) + columns - 1) / columns
        var height = Double(lines) * (Self.cardHeight + Self.gap)
        if isEditing, !hidden.isEmpty {
            let heading = Design.label("Hidden cards", size: 12, weight: .medium, color: .secondaryLabelColor)
            heading.frame = NSRect(x: -2, y: height + 4, width: width, height: 16)
            grid.addSubview(heading)
            height += 26
            let step = Double(HiddenCardTile.height) + Self.gap
            for (index, info) in hidden.enumerated() {
                let frame = NSRect(x: slot(index % columns).minX, y: height + Double(index / columns) * step, width: Design.cardWidth, height: HiddenCardTile.height)
                grid.addSubview(HiddenCardTile(info: info, frame: frame, target: self, action: #selector(toggleCard(_:))))
            }
            height += Double((hidden.count + columns - 1) / columns) * step
        }
        resize(height: max(Double(HiddenCardTile.height), height - Self.gap))
        updateLine()
    }

    func setColumns(_ count: Int) {
        guard count != columns else { return }
        columns = count
        invalidateIntrinsicContentSize()
        redraw()
        updateLine()
    }

    @objc private func startEditing(_ sender: Any?) { isEditing = true }

    @objc private func toggleCard(_ sender: BadgeButton) {
        guard let info = cards.first(where: { $0.id == sender.card }) else { return }
        setVisible(info, !info.visible)
    }

    func showAvailableCards() { saveCards(order: cards.map(\.id), shown: [:]) }

    /// The line above the cards holds the counting period and the plugin hint. One column only has room for one of them.
    private func updateLine() {
        updatePluginHint()
        sinceLabel.stringValue = isEditing ? "Drag cards to arrange them" : sinceLine
        let covered = columns == 1 && (hidesPluginHint || !pluginLabel.isHidden)
        sinceLabel.isHidden = covered
        resetButton.isHidden = covered || isEditing || sinceLine.isEmpty
        resetButton.frame = NSRect(x: sinceLabel.fittingSize.width, y: -1, width: 20, height: 18)
    }

    private func showPlugin(_ plugin: [String: Any]) {
        pluginState = plugin["state"] as? String ?? ""
        pluginVersion = plugin["version"] as? String
        pluginHint = plugin["hint"] as? Bool == true
    }

    private func updatePluginHint() {
        let hidden = !pluginHint || hidesPluginHint || isEditing
        pluginLabel.isHidden = hidden
        pluginButton.isHidden = hidden
        guard !hidden else { return }
        let outdated = pluginState == "outdated"
        pluginLabel.stringValue = !outdated ? "The Claude Code plugin is not installed" : pluginVersion == About.version ? "The plugin files do not match this app" : "Plugin \(pluginVersion ?? "?") does not match app \(About.version)"
        pluginButton.title = outdated ? "Update plugin" : "Install plugin"
        pluginButton.sizeToFit()
        pluginButton.setFrameOrigin(NSPoint(x: width - pluginButton.frame.width + 4, y: -4))
        let start = columns == 1 ? 0.0 : 240
        pluginLabel.frame = NSRect(x: start, y: 0, width: pluginButton.frame.minX - 6 - start, height: 16)
        pluginLabel.toolTip = pluginLabel.stringValue
    }

    @objc private func installPlugin(_ sender: Any?) { onPluginInstall?() }

    /// Keeps the progress or the error on the card, because the next snapshot does not contain them.
    func showOllama(busy: String?, error: String? = nil) {
        ollamaBusy = busy
        ollamaError = error
        redraw()
    }

    private func slot(_ index: Int) -> NSRect {
        NSRect(x: Double(index % columns) * (Design.cardWidth + Self.gap), y: Double(index / columns) * (Self.cardHeight + Self.gap), width: Design.cardWidth, height: Self.cardHeight)
    }

    /// Grows with the number of cards and scrolls when the screen is too low for all of them.
    private func resize(height full: Double) {
        let screen = window?.screen ?? NSScreen.main
        let room = max(Self.cardHeight, (screen?.visibleFrame.height ?? 900) - Self.surroundings - Self.gridTop)
        grid.setFrameSize(NSSize(width: width, height: full))
        let height = min(full, room)
        scroller.frame = NSRect(x: 0, y: Self.gridTop, width: width, height: height)
        guard contentHeight != Self.gridTop + height else { return }
        contentHeight = Self.gridTop + height
        invalidateIntrinsicContentSize()
        onResize?()
    }

    private func drag(_ view: CardView, _ event: NSEvent) {
        guard let window, let start = cardViews.firstIndex(of: view), cardViews.count > 1 else { return }
        let origin = view.frame.origin, first = grid.convert(event.locationInWindow, from: nil)
        var moved = false
        dragging = true
        while let next = window.nextEvent(matching: [.leftMouseDragged, .leftMouseUp]) {
            if next.type == .leftMouseUp { break }
            let point = grid.convert(next.locationInWindow, from: nil)
            let delta = NSPoint(x: point.x - first.x, y: point.y - first.y)
            if !moved {
                guard hypot(delta.x, delta.y) > 4 else { continue }
                moved = true
                grid.addSubview(view, positioned: .above, relativeTo: nil)
                view.lifted = true
                NSCursor.closedHand.push()
            }
            view.setFrameOrigin(NSPoint(x: origin.x + delta.x, y: origin.y + delta.y))
            grid.autoscroll(with: next)
            let center = NSPoint(x: view.frame.midX, y: view.frame.midY)
            let target = cardViews.indices.min { distance(center, slot($0)) < distance(center, slot($1)) } ?? start
            if let current = cardViews.firstIndex(of: view), current != target {
                cardViews.insert(cardViews.remove(at: current), at: target)
                arrange(except: view)
            }
        }
        if moved {
            NSCursor.pop()
            view.lifted = false
            arrange()
        }
        dragging = false
        if cardViews.firstIndex(of: view) != start {
            waiting = nil
            saveOrder(cardViews.map(\.id))
        } else if let raw = waiting {
            waiting = nil
            render(raw)
        }
    }

    private func distance(_ point: NSPoint, _ frame: NSRect) -> Double { hypot(point.x - frame.midX, point.y - frame.midY) }

    private func arrange(except moving: CardView? = nil) {
        NSAnimationContext.runAnimationGroup { context in
            context.duration = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion ? 0 : 0.18
            for (index, view) in cardViews.enumerated() where view !== moving { view.animator().setFrameOrigin(slot(index).origin) }
        }
    }

    /// Hidden cards keep their place between the visible ones.
    private func saveOrder(_ visible: [String]) {
        var remaining = visible[...]
        saveCards(order: cards.map { $0.visible ? remaining.popFirst() ?? $0.id : $0.id }, shown: choices)
    }

    private var choices: [String: Bool] { Dictionary(uniqueKeysWithValues: cards.filter { !$0.automatic }.map { ($0.id, $0.visible) }) }

    private func saveCards(order: [String], shown: [String: Bool]) {
        guard let data = try? JSONSerialization.data(withJSONObject: ["order": order, "shown": shown] as [String: Any]) else { return }
        lastSnapshot = ""
        onCardsChange?(data)
    }

    private func setVisible(_ info: CardInfo, _ visible: Bool) {
        var shown = choices
        shown[info.id] = visible == info.ready ? nil : visible
        saveCards(order: cards.map(\.id), shown: shown)
    }

    private func item(_ title: String, enabled: Bool = true, _ action: @escaping () -> Void) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: enabled ? #selector(runMenuAction(_:)) : nil, keyEquivalent: "")
        item.target = self
        item.representedObject = action
        return item
    }

    @objc private func runMenuAction(_ sender: NSMenuItem) { (sender.representedObject as? () -> Void)?() }

    private func contextMenu(for info: CardInfo) -> NSMenu {
        let visible = cards.filter(\.visible).map(\.id)
        let menu = NSMenu()
        guard let index = visible.firstIndex(of: info.id) else { return menu }
        menu.addItem(item("Edit settings") { [weak self] in self?.onSettings?(info.id) })
        menu.addItem(.separator())
        func move(_ offset: Int) -> () -> Void {
            { [weak self] in
                var order = visible
                order.swapAt(index, index + offset)
                self?.saveOrder(order)
            }
        }
        menu.addItem(item("Move back", enabled: index > 0, move(-1)))
        menu.addItem(item("Move forward", enabled: index < visible.count - 1, move(1)))
        menu.addItem(.separator())
        menu.addItem(item("Hide \(info.service)") { [weak self] in self?.setVisible(info, false) })
        return menu
    }

    @objc private func openSettings(_ sender: GearButton) { onSettings?(sender.card) }

    private func sinceText(_ value: String) -> String {
        let parser = DateFormatter()
        parser.locale = Locale(identifier: "en_US_POSIX")
        parser.dateFormat = "yyyy-MM-dd"
        guard let date = parser.date(from: value) else { return value }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_GB")
        formatter.dateFormat = "d MMMM yyyy"
        return formatter.string(from: date)
    }

    private func normalize(_ input: [[String: Any]]) -> [[String: Any]] {
        var rows = input
        let poolRows = rows.filter { poolServices.contains($0["name"] as? String ?? "") }
        if var pool = poolRows.first, let index = rows.firstIndex(where: { poolServices.contains($0["name"] as? String ?? "") }) {
            for row in poolRows.dropFirst() {
                for key in ["input", "output", "requests", "errors", "measured", "cached", "cache_input", "cache_misses"] { pool[key] = sum(pool[key], row[key]) }
            }
            pool["name"] = "Codex Pool"
            rows.removeAll { poolServices.contains($0["name"] as? String ?? "") }
            rows.insert(pool, at: min(index, rows.count))
        }
        let proIndex = rows.firstIndex { ($0["name"] as? String) == "Claude Pro" }
        let codeIndex = rows.firstIndex { ($0["name"] as? String) == "Claude Code" }
        guard proIndex != nil || codeIndex != nil else { return rows }
        let pro = proIndex.map { rows[$0] } ?? [:], code = codeIndex.map { rows[$0] } ?? [:]
        var combined = pro.isEmpty ? code : pro
        combined["name"] = "Claude"
        combined["input"] = sum(pro["input"], code["input"])
        combined["output"] = sum(pro["output"], code["output"])
        for key in ["requests", "errors", "measured", "cached", "cache_input", "cache_misses"] { combined[key] = (number(pro[key]) ?? 0) + (number(code[key]) ?? 0) }
        var seen = Set<String>()
        combined["limits"] = ((pro["limits"] as? [[String: Any]] ?? []) + (code["limits"] as? [[String: Any]] ?? [])).filter {
            guard let label = $0["label"] as? String else { return false }
            return seen.insert(label).inserted
        }
        let first = min(proIndex ?? Int.max, codeIndex ?? Int.max)
        for index in [proIndex, codeIndex].compactMap({ $0 }).sorted(by: >) { rows.remove(at: index) }
        rows.insert(combined, at: min(first, rows.count))
        return rows
    }

    private func card(_ info: CardInfo, _ row: [String: Any], activity: [[String: Any]], frame: NSRect) -> CardView {
        let name = info.service
        let result = CardView(id: info.id, frame: frame)
        let content = FlippedView(frame: result.bounds.insetBy(dx: 14, dy: 10))
        result.addSubview(content)
        let width = content.bounds.width
        content.addSubview(IconTile(symbol: info.symbol, tint: info.tint, label: name))
        let title = Design.label(name, size: 14, weight: .semibold)
        let room = width - 35 - 16 - (info.kind == "api" && !info.ready ? 90 : 0)
        title.frame = NSRect(x: 35, y: 4, width: min(ceil(title.fittingSize.width), room), height: 18)
        content.addSubview(title)
        content.addSubview(GearButton(card: info.id, service: name, origin: NSPoint(x: title.frame.maxX, y: 5), target: self, action: #selector(openSettings(_:))))
        figures(row, width: width, in: content)
        cacheLine(row, y: 78, width: width, in: content)
        switch info.kind {
        case "subscription":
            accountButton(info.id, in: content)
            if info.ready { limitLines(row, in: content) }
            else { line("Account", "Not signed in", color: .secondaryLabelColor, y: 104, in: content) }
        case "pool": poolLines(in: content)
        case "local": ollamaLines(info, in: content)
        default:
            if !info.ready { keyButton(info, in: content) }
            if info.free { freeLines(info, row, in: content); break }
            line("Balance", info.ready ? clean(row["quota"] as? String) ?? "No data yet" : "No API key saved", color: info.ready ? .labelColor : .secondaryLabelColor, y: 104, in: content)
            line("Limits", "None, prepaid", color: .secondaryLabelColor, y: 124, in: content)
        }
        let names = info.kind == "pool" ? poolServices : [activityService(for: name)]
        let events = activity.filter { names.contains($0["service"] as? String ?? "") }
        lastRequest(events, kind: info.kind, in: content)
        let tips = [info.free ? freeTip(row) : nil, events.isEmpty ? nil : history(events, name: name)].compactMap { $0 }
        if !tips.isEmpty { result.details = tips.joined(separator: "\n\n") }
        return result
    }

    private func freeLines(_ info: CardInfo, _ row: [String: Any], in content: NSView) {
        guard info.ready else {
            line("Account", "No API key saved", color: .secondaryLabelColor, y: 104, in: content)
            return
        }
        let limits = row["free_limits"] as? [[String: Any]] ?? []
        var y = 104.0
        if let reset = row["quota_reset"] as? Double {
            line("Free requests used up", "Probably until " + clock(reset), color: Design.critical, y: y, in: content)
            y += 20
        } else if let until = row["cooldown_until"] as? Double {
            line("Limit reached", "Paused until " + clock(until), color: Design.critical, y: y, in: content)
            y += 20
        }
        if limits.isEmpty { line("Limits", row["free_use"] as? Bool == false ? "None reported" : "Not published", color: .secondaryLabelColor, y: y, in: content) }
        for item in limits.prefix(y > 104 ? 1 : 2) {
            guard let label = item["label"] as? String, let total = (item["limit"] as? NSNumber)?.doubleValue, total > 0 else { continue }
            let used = Double(number(item["used"]) ?? 0)
            // A day always ends within 24 hours, so the time is enough and leaves room for the source.
            let reset = label.hasSuffix("day") ? (item["resetAt"] as? Double).map { ", resets " + Date(timeIntervalSince1970: $0).formatted(date: .omitted, time: .shortened) } ?? "" : ""
            let source = item["counted"] as? Bool == true ? ", counted here" : ""
            meterLine(label + reset, "\(format(Int(used))) of \(amount(total))\(source)", used / total, loadColor(used / total * 100) ?? .systemBlue, alert: used >= total * 0.9, y: y, in: content)
            y += 26
        }
    }

    private func clock(_ time: Double) -> String {
        let date = Date(timeIntervalSince1970: time)
        return date.formatted(date: Calendar.current.isDateInToday(date) ? .omitted : .abbreviated, time: .shortened)
    }

    private func amount(_ value: Double) -> String { value == value.rounded() ? format(Int(value)) : String(value) }

    private func freeTip(_ row: [String: Any]) -> String? {
        var lines = (row["free_limits"] as? [[String: Any]] ?? []).compactMap { item -> String? in
            guard let label = item["label"] as? String, let total = (item["limit"] as? NSNumber)?.doubleValue else { return nil }
            let limit = item["source"] as? String == "reported" ? "limit from the service" : "limit from the documentation"
            let use = item["counted"] as? Bool == true ? "use counted by the Router" : "use reported by the service, newer requests added by the Router"
            return "\(label): \(text(item["used"])) of \(amount(total)) (\(limit), \(use))"
        }
        if let model = clean(row["limit_model"] as? String) { lines.insert("Model: \(model)", at: 0) }
        if let cap = number(row["request_cap"]), cap > 0 { lines.append("Largest free request: \(format(cap)) tokens") }
        if let cap = number(row["request_cap_kb"]), cap > 0 { lines.append("Largest free request: \(format(cap)) KB") }
        if let context = number(row["context"]), context > 0 { lines.append("Model context: \(format(context)) tokens") }
        if let free = row["free_only"] as? Bool { lines.append("Free Only: \(free ? "on" : "off")") }
        return row["free_limits"] == nil || lines.isEmpty ? nil : lines.joined(separator: "\n")
    }

    private func limitLines(_ row: [String: Any], in content: NSView) {
        let limits = row["limits"] as? [[String: Any]] ?? []
        let usual = ["5-hour limit", "7-day limit"]
        let reported = limits.compactMap { $0["label"] as? String }
        let labels = reported.allSatisfy(usual.contains) ? usual : Array(reported.prefix(2))
        for (index, label) in labels.enumerated() {
            let item = limits.first { $0["label"] as? String == label }
            let percent = item?["usedPercent"] as? Double
            let known = item?["resetUnknown"] as? Bool != true
            let reset = known ? (item?["resetAt"] as? Double).map { ", resets " + resetFormatter.string(from: Date(timeIntervalSince1970: $0)) } ?? "" : ""
            meterLine(label + reset, percent.map { "\(percentText($0 / 100)) used" }, (percent ?? 0) / 100, loadColor(percent ?? 0) ?? .systemBlue, alert: (percent ?? 0) >= 90, y: 104 + Double(index) * 26, in: content)
        }
    }

    private func loadColor(_ percent: Double) -> NSColor? { percent >= 90 ? Design.critical : percent >= 75 ? Design.warning : nil }

    private func lastRequest(_ events: [[String: Any]], kind: String, in content: NSView) {
        let bottom = content.bounds.height, width = content.bounds.width
        guard let latest = events.first else {
            let empty = Design.label("No recent requests", size: 11, color: .secondaryLabelColor)
            empty.frame = NSRect(x: -2, y: bottom - 15, width: width, height: 15)
            content.addSubview(empty)
            return
        }
        let actual = clean(latest["actual_model"] as? String)
        let model = actual ?? clean(latest["requested_model"] as? String).map { "\($0) (not confirmed)" } ?? "Unknown model"
        let failed = latest["error"] as? Bool == true
        let duration = number(latest["duration_ms"]).map { String(format: "%.1f s", Double($0) / 1000) }
        content.addSubview(Divider(frame: NSRect(x: 0, y: bottom - 36, width: width, height: 1)))
        let headline = Design.label("Last request: \(model)", size: 11, weight: .medium)
        headline.frame = NSRect(x: -2, y: bottom - 30, width: width - 110, height: 15)
        content.addSubview(headline)
        let state = Design.label([failed ? "Failed" : nil, duration].compactMap { $0 }.joined(separator: " after "), size: 11, color: failed ? Design.warning : .secondaryLabelColor, digits: true)
        state.alignment = .right
        state.frame = NSRect(x: width - 108, y: bottom - 30, width: 110, height: 15)
        content.addSubview(state)
        var notes: [String] = []
        if kind == "pool" {
            let started = number(latest["workers_started"]) ?? 0
            notes.append(started == 0 ? "No Luna workers" : "\(number(latest["workers_completed"]) ?? 0) of \(started) Luna workers succeeded")
        }
        if kind == "local", !failed, let output = number(latest["output"]), let time = number(latest["duration_ms"]), output > 0, time > 0 {
            notes.append(String(format: "%.1f tokens/s overall", Double(output) * 1000 / Double(time)))
        }
        if let cached = cachedText(latest) { notes.append(cached) }
        if notes.isEmpty { notes.append("No cache data") }
        let note = Design.label(notes.joined(separator: ". "), size: 11, color: ["missed", "unreported"].contains(latest["cache"] as? String ?? "") ? Design.critical : .secondaryLabelColor)
        note.frame = NSRect(x: -2, y: bottom - 15, width: width, height: 15)
        content.addSubview(note)
    }

    private func ollamaLines(_ info: CardInfo, in content: NSView) {
        let running = ollama["running"] as? Bool == true
        let enabled = ollama["enabled"] as? Bool != false
        if !running, enabled {
            line("Status", !info.ready ? "Not installed" : ollamaBusy != nil ? "Starting" : "Not reachable", color: info.ready && ollamaBusy == nil ? Design.warning : .secondaryLabelColor, y: 104, in: content)
            guard info.ready else { return }
            ollamaButton("Start", in: content)
            if let ollamaError, ollamaBusy == nil {
                let note = Design.label(ollamaError, size: 11, color: Design.critical)
                note.maximumNumberOfLines = 2
                note.lineBreakMode = .byWordWrapping
                note.cell?.truncatesLastVisibleLine = true
                note.toolTip = ollamaError
                note.frame = NSRect(x: -2, y: 122, width: content.bounds.width + 4, height: 30)
                content.addSubview(note)
            }
            return
        }
        let state = Design.label(!enabled ? "Turned off in Settings" : ollamaBusy ?? "Running on this Mac", size: 11, color: .secondaryLabelColor)
        state.alignment = .right
        let stop = running && enabled && ollama["managed"] as? Bool == true ? ollamaButton("Stop", in: content) : nil
        state.frame = NSRect(x: 110, y: 6, width: (stop.map { $0.frame.minX - 6 } ?? content.bounds.width + 2) - 110, height: 15)
        content.addSubview(state)
        guard running else {
            line("Loaded model", "None", color: .secondaryLabelColor, y: 104, in: content)
            return
        }
        let machine = ollama["machine"] as? [String: Any] ?? [:]
        let loaded = (ollama["models"] as? [[String: Any]] ?? []).filter { $0["loaded"] as? Bool == true }
        let used = loaded.compactMap { $0["size"] as? Double }.reduce(0, +)
        let total = machine["memory"] as? Double ?? 0
        let names = loaded.compactMap { $0["name"] as? String }.joined(separator: ", ")
        let share = total > 0 ? used / total : 0
        let amount = String(format: "%.1f", used / 1_073_741_824) + (total > 0 ? String(format: " of %.0f GB", total / 1_073_741_824) : " GB")
        meterLine(names.isEmpty ? "Memory, no model loaded" : names, amount, share, loadColor(share * 100) ?? .systemGreen, alert: share >= 0.9, y: 104, in: content)
        let gpu = number(machine["gpu"])
        let cpu = (machine["cpu"] as? Double).map { ", Ollama CPU \(String(format: "%.0f", $0))%" } ?? ""
        meterLine("GPU of this Mac" + cpu, gpu.map { "\($0)%" }, Double(gpu ?? 0) / 100, .systemGreen, alert: false, y: 130, in: content)
            .toolTip = "GPU load covers all apps on this Mac. The CPU value covers only Ollama, as a share of all cores."
    }

    private func keyButton(_ info: CardInfo, in content: NSView) {
        let button = headerButton("Add API key", action: #selector(addKey(_:)), in: content)
        button.identifier = .init(info.id)
        button.setAccessibilityLabel("Add \(info.service) API key")
    }

    @discardableResult
    private func ollamaButton(_ verb: String, in content: NSView) -> NSButton {
        let button = headerButton("\(verb) Ollama", action: #selector(ollamaAction(_:)), in: content)
        button.identifier = .init(verb.lowercased())
        button.isEnabled = ollamaBusy == nil
        return button
    }

    @discardableResult
    private func headerButton(_ title: String, action: Selector, in content: NSView) -> NSButton {
        let button = NSButton(title: title, target: self, action: action)
        button.controlSize = .small
        button.font = .systemFont(ofSize: 11)
        button.bezelStyle = .rounded
        button.sizeToFit()
        button.setFrameOrigin(NSPoint(x: content.bounds.width - button.frame.width + 4, y: 2))
        content.addSubview(button)
        return button
    }

    @objc private func ollamaAction(_ sender: NSButton) { sender.identifier.map { onOllamaAction?($0.rawValue) } }

    @objc private func addKey(_ sender: NSButton) {
        guard let info = cards.first(where: { $0.id == sender.identifier?.rawValue }) else { return }
        onKeyAction?(info.id, info.service)
    }

    private func figures(_ row: [String: Any], width: Double, in content: NSView) {
        let errors = number(row["errors"]) ?? 0
        let items: [(String, Any?, Double, Double, NSColor)] = [
            ("Input", row["input"], 0, 0.32, .labelColor), ("Output", row["output"], 0.32, 0.28, .labelColor),
            ("Requests", row["requests"], 0.60, 0.22, .labelColor), ("Errors", row["errors"], 0.82, 0.18, errors > 0 ? Design.warning : .labelColor)
        ]
        for (heading, value, offset, share, color) in items {
            let label = Design.label(heading, size: 11, color: .secondaryLabelColor)
            label.frame = NSRect(x: width * offset - 2, y: 38, width: width * share, height: 14)
            content.addSubview(label)
            let amount = Design.label(text(value), size: 15, weight: .medium, color: color, digits: true)
            amount.frame = NSRect(x: width * offset - 2, y: 53, width: width * share, height: 19)
            content.addSubview(amount)
        }
    }

    private func cacheLine(_ row: [String: Any], y: Double, width: Double, in content: NSView) {
        let misses = number(row["cache_misses"]) ?? 0
        let cached = share(row["cached"], of: row["cache_input"])
        let cacheText = cached.map { misses > 0 ? "\($0)%, ignored \(misses)×" : "\($0)%" }
        meterLine("Input from cache", cacheText, Double(cached ?? 0) / 100, misses > 0 ? Design.critical : .systemTeal, alert: misses > 0, y: y, width: width, in: content)
            .toolTip = "Share of the input that the service reused instead of reading it again. The first request of a chat always counts as 0%."
    }

    private func history(_ events: [[String: Any]], name: String) -> String {
        events.prefix(12).map { event in
                let date = number(event["timestamp"]).map { Date(timeIntervalSince1970: Double($0)).formatted(date: .numeric, time: .shortened) } ?? "Time unknown"
                let req = clean(event["requested_model"] as? String) ?? "—"
                let actual = clean(event["actual_model"] as? String) ?? "unconfirmed"
                let ms = number(event["duration_ms"]).map { String(format: "%.1f s", Double($0) / 1000) } ?? "—"
                let failed = (event["error"] as? Bool) == true ? ", failed" : ""
                let workers = name == "Codex Pool" ? ", Luna \(text(event["workers_completed"]))/\(text(event["workers_started"]))" : ""
                let tokens = ", in \(text(event["input"])), out \(text(event["output"]))"
                let cached = cachedText(event).map { ", \($0)" } ?? ""
                return "\(date): \(actual) (requested: \(req)), \(ms)\(workers)\(tokens)\(cached)\(failed)"
            }.joined(separator: "\n")
    }

    private func accountButton(_ provider: String, in content: NSView) {
        guard let known = accounts[provider] as? [String: Any], let items = known["items"] as? [[String: Any]] else { return }
        let selected = known["selected"] as? String
        let popup = NSPopUpButton(frame: NSRect(x: 104, y: 1, width: content.bounds.width - 104, height: 24), pullsDown: false)
        popup.controlSize = .small
        popup.font = .systemFont(ofSize: 11)
        popup.setAccessibilityLabel("\(provider == "claude" ? "Claude" : "Codex") account")
        popup.toolTip = "Account the Router uses for this service"
        (popup.cell as? NSPopUpButtonCell)?.lineBreakMode = .byTruncatingTail
        let menu = NSMenu()
        func add(_ title: String, _ action: AccountAction) {
            let item = NSMenuItem(title: title, action: #selector(accountSelected(_:)), keyEquivalent: "")
            item.target = self
            item.representedObject = action
            menu.addItem(item)
        }
        for item in items {
            guard let id = item["id"] as? String, let title = item["title"] as? String else { continue }
            add(title, AccountAction(kind: .select, provider: provider, account: id, title: title))
        }
        menu.addItem(.separator())
        add("Add account", AccountAction(kind: .add, provider: provider, account: "", title: ""))
        if let current = items.first(where: { $0["id"] as? String == selected }), selected != "default", let title = current["title"] as? String {
            add("Remove this account", AccountAction(kind: .remove, provider: provider, account: selected ?? "", title: title))
        }
        popup.menu = menu
        popup.selectItem(at: items.firstIndex { $0["id"] as? String == selected } ?? 0)
        content.addSubview(popup)
    }

    @objc private func accountSelected(_ sender: NSMenuItem) {
        guard let action = sender.representedObject as? AccountAction else { return }
        redraw()
        onAccountAction?(action)
    }

    func redraw() {
        lastSnapshot = ""
        render(shownSnapshot)
    }

    /// The most common window gets a meter, up to two others a text line. The tooltip lists all of them.
    private func poolLines(in content: NSView) {
        guard poolInstalled else {
            line("Needs CodexPool, an extra tool", "Not public yet", color: .secondaryLabelColor, y: 104, in: content)
            line("All other services work without it.", "", y: 124, in: content)
            return
        }
        let groups = poolLimits?["groups"] as? [[String: Any]] ?? []
        guard !groups.isEmpty else {
            line("Limits", "No data yet", color: .secondaryLabelColor, y: 104, in: content)
            return
        }
        let workers = number(poolLimits?["workers"]) ?? 0
        let existing = content.subviews.count
        var details: [String] = []
        for (index, group) in groups.enumerated() {
            let count = number(group["accounts"]) ?? 0
            let percent = (group["usedPercent"] as? Double ?? 0).rounded()
            let name = group["label"] as? String ?? "Limit"
            let reset = (group["nextReset"] as? Double).map { Date(timeIntervalSince1970: $0) }
            let used = (count > 1 ? "avg. " : "") + "\(Int(percent))% used"
            details.append("\(name): \(used), \(count) of \(workers) workers" + (reset.map { ", next reset " + resetFormatter.string(from: $0) } ?? ""))
            let label = "\(name), \(count) of \(workers) workers" + (reset.map { ", next reset " + dayFormatter.string(from: $0) } ?? "")
            let color = loadColor(percent)
            if index == 0 { meterLine(label, used, percent / 100, color ?? .systemBlue, alert: percent >= 90, y: 104, in: content) }
            else if index < 3 { line(label, used, color: color ?? .labelColor, y: 115 + Double(index) * 14, in: content) }
        }
        let tip = details.joined(separator: "\n") + "\nPercentages are averages across the workers in each group. A reset applies to one or more of them, not to the whole pool."
        content.subviews.dropFirst(existing).forEach { $0.toolTip = tip }
    }

    private func line(_ label: String, _ value: String, color: NSColor = .labelColor, x: Double = 0, y: Double, width: Double? = nil, in parent: NSView) {
        let width = width ?? parent.bounds.width
        let trailing = Design.label(value, size: 11, weight: .medium, color: color, digits: true)
        trailing.lineBreakMode = .byTruncatingMiddle
        let room = min(width - 80, ceil(trailing.intrinsicContentSize.width) + 4)
        trailing.alignment = .right
        trailing.frame = NSRect(x: x + width - room + 2, y: y, width: room, height: 15)
        let leading = Design.label(label, size: 11, color: .secondaryLabelColor)
        leading.frame = NSRect(x: x - 2, y: y, width: width - room - 6, height: 15)
        parent.addSubview(leading)
        parent.addSubview(trailing)
    }

    @discardableResult
    private func meterLine(_ label: String, _ value: String?, _ fraction: Double, _ tint: NSColor, alert: Bool, x: Double = 0, y: Double, width: Double? = nil, in parent: NSView) -> NSView {
        line(label, value ?? "No data yet", color: value == nil ? .secondaryLabelColor : alert ? Design.critical : .labelColor, x: x, y: y, width: width, in: parent)
        let meter = Meter(frame: NSRect(x: x, y: y + 17, width: width ?? parent.bounds.width, height: 5), fraction: fraction, tint: tint)
        meter.setAccessibilityLabel(label)
        parent.addSubview(meter)
        return meter
    }

    private func number(_ value: Any?) -> Int? { guard let n = value as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() else { return nil }; return n.intValue }
    private func cachedText(_ event: [String: Any]) -> String? {
        switch event["cache"] as? String {
        case "missed": return "Cache ignored"
        case "unreported": return "Cache not reported"
        case "new": return "New chat, nothing to reuse"
        case "changed": return "Tools or rules changed"
        default: return share(event["cached"], of: event["input"]).map { "\($0)% of input cached" }
        }
    }
    private func share(_ part: Any?, of whole: Any?) -> Int? {
        guard let part = number(part), let whole = number(whole), whole > 0 else { return nil }
        return min(100, part * 100 / whole)
    }
    private func sum(_ lhs: Any?, _ rhs: Any?) -> Int? { guard let a = number(lhs), let b = number(rhs) else { return number(lhs) ?? number(rhs) }; return a + b }
    private func text(_ value: Any?) -> String { number(value).map(format) ?? "—" }
    private func format(_ value: Int) -> String { value.formatted(.number.locale(Locale(identifier: "en_US"))) }
    private func percentText(_ fraction: Double) -> String { let p = min(100, max(0, fraction * 100)); if p > 0 && p < 0.01 { return "<0.01%" }; if p < 100 && p >= 99.995 { return "99.99%" }; let n = (p > 0 && p < 1) || (p > 99 && p < 100) ? 2 : 0; return "\(p.formatted(.number.precision(.fractionLength(n...2)).locale(Locale(identifier: "en_US"))))%" }
    private func clean(_ value: String?) -> String? { guard let value else { return nil }; let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines); return trimmed.isEmpty ? nil : trimmed }
    private func activityService(for name: String) -> String { name == "Claude" ? "Claude Code" : name }
}
