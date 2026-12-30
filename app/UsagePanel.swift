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
    private let canvasSize = NSSize(width: 768, height: 500)

    override init(frame frameRect: NSRect) {
        super.init(frame: NSRect(origin: .zero, size: NSSize(width: 768, height: 500)))
    }

    convenience init() { self.init(frame: .zero) }
    required init?(coder: NSCoder) { nil }

    override var isFlipped: Bool { true }

    var onAccountAction: ((AccountAction) -> Void)?
    private let poolServices = ["Codex with Pool", "Pool only"]
    private let styles: [String: (String, NSColor)] = [
        "Claude": ("sparkles", .systemOrange), "Codex": ("chevron.left.forwardslash.chevron.right", .systemIndigo),
        "Codex with Pool": ("person.2.fill", .systemTeal), "DeepSeek": ("water.waves", .systemBlue)
    ]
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
            let label = Design.label("Usage since \(sinceText(since))", size: 12, weight: .medium, color: .secondaryLabelColor)
            label.frame = NSRect(x: -2, y: 0, width: canvasSize.width, height: 16)
            addSubview(label)
        }
        var rows = normalize(object["services"] as? [[String: Any]] ?? [])
        rows = Array(rows.prefix(4))
        let activity = object["activity"] as? [[String: Any]] ?? []
        let top = 24.0, gap = 12.0
        let size = NSSize(width: (canvasSize.width - gap) / 2, height: (canvasSize.height - top - gap) / 2)
        for (index, row) in rows.enumerated() {
            let origin = NSPoint(x: Double(index % 2) * (size.width + gap), y: top + Double(index / 2) * (size.height + gap))
            addSubview(card(row, activity: activity, frame: NSRect(origin: origin, size: size)))
        }
    }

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
        var rows = input.map { row -> [String: Any] in
            var value = row
            if (value["name"] as? String) == "Codex Pool" { value["name"] = "Codex with Pool" }
            return value
        }
        let poolRows = rows.filter { poolServices.contains($0["name"] as? String ?? "") }
        if var pool = poolRows.first, let index = rows.firstIndex(where: { poolServices.contains($0["name"] as? String ?? "") }) {
            for row in poolRows.dropFirst() {
                for key in ["input", "output", "requests", "errors", "measured", "cached", "cache_input", "cache_misses"] { pool[key] = sum(pool[key], row[key]) }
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

    private func card(_ row: [String: Any], activity: [[String: Any]], frame: NSRect) -> NSView {
        let name = row["name"] as? String ?? "Service"
        let result = Surface(frame: frame)
        let content = FlippedView(frame: result.bounds.insetBy(dx: 14, dy: 12))
        result.addSubview(content)
        let width = content.bounds.width
        let (symbol, tint) = styles[name] ?? ("circle.grid.2x2", NSColor.secondaryLabelColor)
        content.addSubview(IconTile(symbol: symbol, tint: tint, label: name))
        let title = Design.label(name, size: 14, weight: .semibold)
        title.frame = NSRect(x: 35, y: 4, width: width - 35, height: 18)
        content.addSubview(title)
        if let provider = ["Claude": "claude", "Codex": "codex"][name] { accountButton(provider, in: content) }

        let errors = number(row["errors"]) ?? 0
        let figures: [(String, Any?, Double, Double, NSColor)] = [
            ("Input", row["input"], 0, 0.32, .labelColor), ("Output", row["output"], 0.32, 0.28, .labelColor),
            ("Requests", row["requests"], 0.60, 0.22, .labelColor), ("Errors", row["errors"], 0.82, 0.18, errors > 0 ? .systemOrange : .labelColor)
        ]
        for (heading, value, offset, share, color) in figures {
            let label = Design.label(heading, size: 11, color: .secondaryLabelColor)
            label.frame = NSRect(x: width * offset - 2, y: 38, width: width * share, height: 14)
            content.addSubview(label)
            let amount = Design.label(text(value), size: 15, weight: .medium, color: color, digits: true)
            amount.frame = NSRect(x: width * offset - 2, y: 53, width: width * share, height: 19)
            content.addSubview(amount)
        }

        let misses = number(row["cache_misses"]) ?? 0
        let cached = share(row["cached"], of: row["cache_input"])
        let cacheText = cached.map { misses > 0 ? "\($0)%, ignored \(misses)×" : "\($0)%" }
        meterLine("Input from cache", cacheText, Double(cached ?? 0) / 100, misses > 0 ? .systemRed : .systemTeal, alert: misses > 0, y: 82, in: content)
            .toolTip = "Share of the input that the service reused instead of reading it again. The first request of a chat always counts as 0%."
        if name == "Claude" || name == "Codex" {
            let limits = row["limits"] as? [[String: Any]] ?? []
            for (index, label) in ["5-hour limit", "7-day limit"].enumerated() {
                let item = limits.first { $0["label"] as? String == label }
                let percent = item?["usedPercent"] as? Double
                let known = item?["resetUnknown"] as? Bool != true
                let reset = known ? (item?["resetAt"] as? Double).map { ", resets " + resetFormatter.string(from: Date(timeIntervalSince1970: $0)) } ?? "" : ""
                let color: NSColor = (percent ?? 0) >= 90 ? .systemRed : (percent ?? 0) >= 75 ? .systemOrange : .systemBlue
                meterLine(label + reset, percent.map { "\(percentText($0 / 100)) used" }, (percent ?? 0) / 100, color, alert: (percent ?? 0) >= 90, y: 110 + Double(index) * 28, in: content)
            }
        } else if name == "DeepSeek" {
            line("Balance", clean(row["quota"] as? String) ?? "No data yet", y: 110, in: content)
            line("Limits", "None, prepaid", color: .secondaryLabelColor, y: 130, in: content)
        } else {
            line("Limits", "Not reported for pool accounts", color: .secondaryLabelColor, y: 110, in: content)
        }

        let names = name == "Codex with Pool" ? poolServices : [activityService(for: name)]
        let events = activity.filter { names.contains($0["service"] as? String ?? "") }
        let bottom = content.bounds.height
        guard let latest = events.first else {
            let empty = Design.label("No recent requests", size: 11, color: .tertiaryLabelColor)
            empty.frame = NSRect(x: -2, y: bottom - 15, width: width, height: 15)
            content.addSubview(empty)
            return result
        }
        let actual = clean(latest["actual_model"] as? String)
        let model = actual ?? clean(latest["requested_model"] as? String).map { "\($0) (not confirmed)" } ?? "Unknown model"
        let failed = latest["error"] as? Bool == true
        let duration = number(latest["duration_ms"]).map { String(format: "%.1f s", Double($0) / 1000) }
        let divider = Divider(frame: NSRect(x: 0, y: bottom - 39, width: width, height: 1))
        content.addSubview(divider)
        let headline = Design.label("Last request: \(model)", size: 11, weight: .medium)
        headline.frame = NSRect(x: -2, y: bottom - 31, width: width - 110, height: 15)
        content.addSubview(headline)
        let state = Design.label([failed ? "Failed" : nil, duration].compactMap { $0 }.joined(separator: " after "), size: 11, color: failed ? .systemOrange : .secondaryLabelColor, digits: true)
        state.alignment = .right
        state.frame = NSRect(x: width - 108, y: bottom - 31, width: 110, height: 15)
        content.addSubview(state)
        var notes: [String] = []
        if name == "Codex with Pool" {
            let started = number(latest["workers_started"]) ?? 0
            notes.append(started == 0 ? "No Luna workers" : "\(number(latest["workers_completed"]) ?? 0) of \(started) Luna workers succeeded")
        }
        if let cached = cachedText(latest) { notes.append(cached) }
        if notes.isEmpty { notes.append("No cache data") }
        let note = Design.label(notes.joined(separator: ", "), size: 11, color: ["missed", "unreported"].contains(latest["cache"] as? String ?? "") ? .systemRed : .secondaryLabelColor)
        note.frame = NSRect(x: -2, y: bottom - 15, width: width, height: 15)
        content.addSubview(note)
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
        return result
    }

    private func accountButton(_ provider: String, in content: NSView) {
        guard let known = accounts[provider] as? [String: Any], let items = known["items"] as? [[String: Any]] else { return }
        let selected = known["selected"] as? String
        let popup = NSPopUpButton(frame: NSRect(x: 104, y: 1, width: content.bounds.width - 104, height: 24), pullsDown: false)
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

    private func line(_ label: String, _ value: String, color: NSColor = .labelColor, y: Double, in parent: NSView) {
        let trailing = Design.label(value, size: 11, weight: .medium, color: color, digits: true)
        let room = min(parent.bounds.width / 2, ceil(trailing.intrinsicContentSize.width) + 4)
        trailing.alignment = .right
        trailing.frame = NSRect(x: parent.bounds.width - room + 2, y: y, width: room, height: 15)
        let leading = Design.label(label, size: 11, color: .secondaryLabelColor)
        leading.frame = NSRect(x: -2, y: y, width: parent.bounds.width - room - 6, height: 15)
        parent.addSubview(leading)
        parent.addSubview(trailing)
    }

    @discardableResult
    private func meterLine(_ label: String, _ value: String?, _ fraction: Double, _ tint: NSColor, alert: Bool, y: Double, in parent: NSView) -> NSView {
        line(label, value ?? "No data yet", color: value == nil ? .secondaryLabelColor : alert ? .systemRed : .labelColor, y: y, in: parent)
        let meter = Meter(frame: NSRect(x: 0, y: y + 17, width: parent.bounds.width, height: 5), fraction: fraction, tint: tint)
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
