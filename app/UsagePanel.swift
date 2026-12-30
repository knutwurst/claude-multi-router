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

private final class CardContent: NSView { override var isFlipped: Bool { true } }

final class UsageOverview: NSView {
    private let canvasSize = NSSize(width: 768, height: 472)

    override init(frame frameRect: NSRect) {
        super.init(frame: NSRect(origin: .zero, size: NSSize(width: 768, height: 472)))
    }

    convenience init() { self.init(frame: .zero) }
    required init?(coder: NSCoder) { nil }

    override var isFlipped: Bool { true }

    var onAccountAction: ((AccountAction) -> Void)?
    private let poolServices = ["Codex with Pool", "Pool only"]
    private var accounts: [String: Any] = [:]
    private let resetFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_GB")
        formatter.dateFormat = "d MMM, HH:mm"
        return formatter
    }()
    private var lastSnapshot = ""
    func render(_ raw: String) {
        guard raw != lastSnapshot else { return }
        guard let data = raw.data(using: .utf8),
              let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return }
        lastSnapshot = raw
        accounts = object["accounts"] as? [String: Any] ?? [:]
        subviews.forEach { $0.removeFromSuperview() }
        let since = object["since"] as? String ?? ""
        if !since.isEmpty {
            let label = NSTextField(labelWithString: "Since \(since)")
            label.font = .systemFont(ofSize: 10)
            label.textColor = .secondaryLabelColor
            label.frame = NSRect(x: 16, y: 7, width: 736, height: 15)
            addSubview(label)
        }
        var rows = normalize(object["services"] as? [[String: Any]] ?? [])
        rows = Array(rows.prefix(4))
        let activity = object["activity"] as? [[String: Any]] ?? []
        let top = since.isEmpty ? 12.0 : 28.0
        let cardHeight = (canvasSize.height - top - 12 - 10) / 2
        for index in 0..<4 {
            let column = index % 2, row = index / 2
            let x = 16.0 + Double(column) * 373.0
            let y = top + Double(row) * (cardHeight + 10)
            let rect = NSRect(x: x, y: y, width: 363, height: cardHeight)
            let serviceRow = index < rows.count ? rows[index] : [:]
            addSubview(index < rows.count ? card(serviceRow, activity: activity, frame: rect) : emptyCard(frame: rect))
        }
    }

    private func normalize(_ input: [[String: Any]]) -> [[String: Any]] {
        var rows = input.map { row -> [String: Any] in
            var value = row
            if (value["name"] as? String) == "Codex Pool" { value["name"] = "Codex with Pool" }
            return value
        }
        let poolRows = rows.filter { poolServices.contains($0["name"] as? String ?? "") }
        if var pool = poolRows.first, let index = rows.firstIndex(where: { poolServices.contains($0["name"] as? String ?? "") }) {
            for row in poolRows.dropFirst() {
                for key in ["input", "output", "requests", "errors", "measured"] { pool[key] = sum(pool[key], row[key]) }
            }
            pool["name"] = "Codex with Pool"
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
        for key in ["requests", "errors", "measured"] { combined[key] = (number(pro[key]) ?? 0) + (number(code[key]) ?? 0) }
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

    private func card(_ row: [String: Any], activity: [[String: Any]], frame: NSRect) -> NSView {
        let name = row["name"] as? String ?? "Service"
        let result = baseCard(frame: frame)
        let content = CardContent(frame: NSRect(x: 12, y: 9, width: frame.width - 24, height: frame.height - 18))
        result.addSubview(content)
        let symbols = ["Claude": "sparkles", "Codex": "chevron.left.forwardslash.chevron.right", "Codex with Pool": "person.3", "Pool only": "person.2", "DeepSeek": "water.waves"]
        let icon = NSImageView(frame: NSRect(x: 0, y: 0, width: 17, height: 17))
        icon.image = NSImage(systemSymbolName: symbols[name] ?? "circle.grid.2x2", accessibilityDescription: name)
        icon.contentTintColor = .secondaryLabelColor
        content.addSubview(icon)
        let title = NSTextField(labelWithString: name)
        title.font = .systemFont(ofSize: 14, weight: .semibold)
        title.frame = NSRect(x: 24, y: -1, width: content.bounds.width - 24, height: 19)
        content.addSubview(title)

        let input = number(row["input"]), output = number(row["output"])
        let total = max(1, (input ?? 0) + (output ?? 0))
        tokenLine("Input", input, total, .systemTeal, x: 0, y: 25, width: content.bounds.width, in: content)
        tokenLine("Output", output, total, .systemOrange, x: 0, y: 53, width: content.bounds.width, in: content)
        let details = NSTextField(labelWithString: "\(text(row["requests"])) requests  ·  \(text(row["errors"])) errors")
        details.font = .systemFont(ofSize: 11)
        details.textColor = .secondaryLabelColor
        details.frame = NSRect(x: 0, y: 80, width: content.bounds.width, height: 15)
        content.addSubview(details)
        if let provider = ["Claude": "claude", "Codex": "codex"][name] { accountButton(provider, in: content) }
        let names = name == "Codex with Pool" ? poolServices : [activityService(for: name)]
        let events = activity.filter { names.contains($0["service"] as? String ?? "") }
        if let latest = events.first {
            let requested = clean(latest["requested_model"] as? String)
            let actual = clean(latest["actual_model"] as? String)
            let confirmed = actual != nil
            let model = actual ?? requested
            let modelText = model.map { confirmed ? "Model: \($0)" : "Requested: \($0) · unconfirmed" } ?? "Model: unknown"
            let modelLabel = NSTextField(labelWithString: modelText)
            modelLabel.font = .systemFont(ofSize: 10, weight: confirmed ? .regular : .semibold)
            modelLabel.textColor = confirmed ? .secondaryLabelColor : .systemOrange
            modelLabel.lineBreakMode = .byTruncatingTail
            modelLabel.frame = NSRect(x: 0, y: 99, width: content.bounds.width, height: 15)
            content.addSubview(modelLabel)
            let duration = number(latest["duration_ms"]).map { String(format: "%.1f s", Double($0) / 1000) } ?? "—"
            var runText = (latest["error"] as? Bool == true ? "Error · " : "") + duration
            if name == "Codex with Pool" {
                let started = number(latest["workers_started"]) ?? 0
                let completed = number(latest["workers_completed"]) ?? 0
                runText += started == 0 ? "  ·  No Luna workers" : "  ·  Luna workers: \(completed) of \(started) succeeded"
            }
            if let cached = cachedText(latest) { runText += "  ·  \(cached)" }
            let runLabel = NSTextField(labelWithString: runText)
            runLabel.font = .systemFont(ofSize: 10)
            runLabel.textColor = .secondaryLabelColor
            runLabel.frame = NSRect(x: 0, y: 114, width: content.bounds.width, height: 15)
            content.addSubview(runLabel)
            result.toolTip = events.prefix(12).map { event in
                let date = number(event["timestamp"]).map { Date(timeIntervalSince1970: Double($0)).formatted(date: .numeric, time: .shortened) } ?? "Time unknown"
                let req = clean(event["requested_model"] as? String) ?? "—"
                let actual = clean(event["actual_model"] as? String) ?? "unconfirmed"
                let ms = number(event["duration_ms"]).map { String(format: "%.1f s", Double($0) / 1000) } ?? "—"
                let failed = (event["error"] as? Bool) == true ? " · Error" : ""
                let workers = name == "Codex with Pool" ? " · Luna \(text(event["workers_completed"]))/\(text(event["workers_started"]))" : ""
                let tokens = " · In \(text(event["input"])) / Out \(text(event["output"]))"
                let cached = cachedText(event).map { " · \($0)" } ?? ""
                return "\(date) · \(actual) (requested: \(req)) · \(ms)\(workers)\(tokens)\(cached)\(failed)"
            }.joined(separator: "\n")
        }
        if name == "Claude" || name == "Codex", let limits = row["limits"] as? [[String: Any]] {
            for (index, item) in limits.prefix(2).enumerated() {
                guard let label = item["label"] as? String, let percent = item["usedPercent"] as? Double else { continue }
                let known = item["resetUnknown"] as? Bool != true
                let reset = known ? (item["resetAt"] as? Double).map { " · resets " + resetFormatter.string(from: Date(timeIntervalSince1970: $0)) } ?? "" : ""
                quotaLine(label + reset, percent, x: 0, y: 132 + Double(index) * 31, width: content.bounds.width, in: content)
            }
        }
        if name == "DeepSeek", let balance = row["quota"] as? String, !balance.isEmpty {
            let label = NSTextField(labelWithString: "Balance  \(balance)")
            label.font = .systemFont(ofSize: 11)
            label.frame = NSRect(x: 0, y: 132, width: content.bounds.width, height: 16)
            content.addSubview(label)
        }
        return result
    }

    private func accountButton(_ provider: String, in content: NSView) {
        guard let known = accounts[provider] as? [String: Any], let items = known["items"] as? [[String: Any]] else { return }
        let selected = known["selected"] as? String
        let popup = NSPopUpButton(frame: NSRect(x: 92, y: -4, width: content.bounds.width - 92, height: 24), pullsDown: false)
        popup.controlSize = .small
        popup.font = .systemFont(ofSize: 11)
        popup.setAccessibilityLabel("Account for \(provider)")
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
        add("Add account…", AccountAction(kind: .add, provider: provider, account: "", title: ""))
        if let current = items.first(where: { $0["id"] as? String == selected }), selected != "default", let title = current["title"] as? String {
            add("Remove this account…", AccountAction(kind: .remove, provider: provider, account: selected ?? "", title: title))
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
        let snapshot = lastSnapshot
        lastSnapshot = ""
        render(snapshot)
    }

    private func baseCard(frame: NSRect) -> NSView {
        let view = NSView(frame: frame)
        view.wantsLayer = true
        view.layer?.backgroundColor = NSColor.controlBackgroundColor.cgColor
        view.layer?.cornerRadius = 11
        return view
    }

    private func emptyCard(frame: NSRect) -> NSView { baseCard(frame: frame) }

    private func tokenLine(_ label: String, _ amount: Int?, _ scale: Int, _ color: NSColor, x: Double, y: Double, width: Double, in parent: NSView) {
        let heading = NSTextField(labelWithString: label)
        heading.font = .systemFont(ofSize: 10)
        heading.textColor = .secondaryLabelColor
        heading.frame = NSRect(x: x, y: y, width: width / 2, height: 14)
        parent.addSubview(heading)
        let share = amount.map { percentText(Double($0) / Double(max(1, scale))) } ?? "—"
        let value = NSTextField(labelWithString: "\(amount.map(format) ?? "—")  ·  \(share)")
        value.font = .monospacedDigitSystemFont(ofSize: 11, weight: .regular)
        value.alignment = .right
        value.frame = NSRect(x: width / 2, y: y, width: width / 2, height: 14)
        parent.addSubview(value)
        guard let amount else { return }
        let track = NSView(frame: NSRect(x: x, y: y + 17, width: width, height: 6))
        track.identifier = NSUserInterfaceItemIdentifier("usage-token-track")
        track.wantsLayer = true
        track.layer?.backgroundColor = NSColor.separatorColor.withAlphaComponent(0.35).cgColor
        track.layer?.cornerRadius = 3
        parent.addSubview(track)
        let fraction = CGFloat(max(0, min(1, Double(amount) / Double(max(1, scale)))))
        let fill = NSView(frame: NSRect(x: 0, y: 0, width: width * Double(fraction), height: 6))
        fill.wantsLayer = true
        fill.layer?.backgroundColor = color.cgColor
        fill.layer?.cornerRadius = 3
        track.addSubview(fill)
    }

    private func quotaLine(_ label: String, _ raw: Double, x: Double, y: Double, width: Double, in parent: NSView) {
        let percent = min(100, max(0, raw))
        let name = NSTextField(labelWithString: label)
        name.font = .systemFont(ofSize: 10)
        name.textColor = .secondaryLabelColor
        name.frame = NSRect(x: x, y: y, width: width - 95, height: 14)
        parent.addSubview(name)
        let used = NSTextField(labelWithString: "\(percentText(percent / 100)) used")
        used.font = .systemFont(ofSize: 10)
        used.textColor = .secondaryLabelColor
        used.alignment = .right
        used.frame = NSRect(x: width - 95, y: y, width: 95, height: 14)
        parent.addSubview(used)
        let track = NSView(frame: NSRect(x: x, y: y + 17, width: width, height: 6))
        track.identifier = NSUserInterfaceItemIdentifier("usage-quota-track")
        track.wantsLayer = true
        track.layer?.backgroundColor = NSColor.separatorColor.withAlphaComponent(0.35).cgColor
        track.layer?.cornerRadius = 3
        parent.addSubview(track)
        let fill = NSView(frame: NSRect(x: 0, y: 0, width: width * percent / 100, height: 6))
        fill.wantsLayer = true
        fill.layer?.backgroundColor = (percent >= 90 ? NSColor.systemRed : NSColor.systemPurple).cgColor
        fill.layer?.cornerRadius = 3
        track.addSubview(fill)
    }

    private func number(_ value: Any?) -> Int? { guard let n = value as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() else { return nil }; return n.intValue }
    private func cachedText(_ event: [String: Any]) -> String? {
        guard let cached = number(event["cached"]), let input = number(event["input"]), input > 0 else { return nil }
        return "\(min(100, cached * 100 / input))% of input cached"
    }
    private func sum(_ lhs: Any?, _ rhs: Any?) -> Int? { guard let a = number(lhs), let b = number(rhs) else { return number(lhs) ?? number(rhs) }; return a + b }
    private func text(_ value: Any?) -> String { number(value).map(format) ?? "—" }
    private func format(_ value: Int) -> String { value.formatted(.number.locale(Locale(identifier: "en_US"))) }
    private func percentText(_ fraction: Double) -> String { let p = min(100, max(0, fraction * 100)); if p > 0 && p < 0.01 { return "<0.01%" }; if p < 100 && p >= 99.995 { return "99.99%" }; let n = (p > 0 && p < 1) || (p > 99 && p < 100) ? 2 : 0; return "\(p.formatted(.number.precision(.fractionLength(n...2)).locale(Locale(identifier: "en_US"))))%" }
    private func clean(_ value: String?) -> String? { guard let value else { return nil }; let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines); return trimmed.isEmpty ? nil : trimmed }
    private func activityService(for name: String) -> String { name == "Claude" ? "Claude Code" : name }
}
