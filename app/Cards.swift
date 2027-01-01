import AppKit

struct CardInfo {
    let id: String
    let service: String
    let kind: String
    let ready: Bool
    let visible: Bool
    let automatic: Bool
    let free: Bool
    let symbol: String
    let tint: NSColor

    private static let builtIn: [String: (String, NSColor)] = [
        "claude": ("sparkles", .systemOrange), "codex": ("chevron.left.forwardslash.chevron.right", .systemIndigo),
        "pool": ("person.2.fill", .systemTeal), "ollama": ("laptopcomputer", .systemGreen)
    ]
    private static let colors: [String: NSColor] = [
        "blue": .systemBlue, "pink": .systemPink, "purple": .systemPurple, "red": .systemRed, "yellow": .systemYellow, "brown": .systemBrown,
        "mint": .systemMint, "cyan": .systemCyan, "indigo": .systemIndigo, "gray": .systemGray
    ]

    init?(_ row: [String: Any]) {
        guard let id = row["id"] as? String, let service = row["service"] as? String else { return nil }
        self.id = id
        self.service = service
        kind = row["kind"] as? String ?? "api"
        ready = row["ready"] as? Bool == true
        visible = row["visible"] as? Bool == true
        automatic = row["automatic"] as? Bool != false
        free = row["free"] as? Bool == true
        let style = Self.builtIn[id]
        symbol = style?.0 ?? row["symbol"] as? String ?? "circle.grid.2x2"
        tint = style?.1 ?? Self.colors[row["color"] as? String ?? ""] ?? .secondaryLabelColor
    }

    var missing: String? {
        guard !ready else { return nil }
        switch kind {
        case "subscription": return "not signed in"
        case "api": return "no API key"
        default: return "not installed"
        }
    }
}

/// One tile of the dashboard. Dragging it is handled by the grid that owns it.
final class CardView: Surface {
    let id: String
    var onDrag: ((CardView, NSEvent) -> Void)?
    var contextMenu: (() -> NSMenu)?

    init(id: String, frame: NSRect) {
        self.id = id
        super.init(frame: frame)
    }
    required init?(coder: NSCoder) { nil }

    override func mouseDown(with event: NSEvent) { onDrag?(self, event) }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func menu(for event: NSEvent) -> NSMenu? { contextMenu?() }

    var lifted = false {
        didSet {
            wantsLayer = true
            layer?.masksToBounds = false
            shadow = lifted ? { let shadow = NSShadow(); shadow.shadowColor = .black.withAlphaComponent(0.35); shadow.shadowBlurRadius = 14; shadow.shadowOffset = NSSize(width: 0, height: -4); return shadow }() : nil
        }
    }
}

/// Fills a free place in the grid and opens the list of cards.
final class AddCardTile: NSButton {
    init(frame: NSRect, target: AnyObject, action: Selector) {
        super.init(frame: frame)
        self.target = target
        self.action = action
        isBordered = false
        title = "Add a card"
        image = NSImage(systemSymbolName: "plus", accessibilityDescription: nil)
        imagePosition = .imageLeading
        imageHugsTitle = true
        font = .systemFont(ofSize: 12)
        contentTintColor = .secondaryLabelColor
    }
    required init?(coder: NSCoder) { nil }

    override func draw(_ dirtyRect: NSRect) {
        let path = NSBezierPath(roundedRect: bounds.insetBy(dx: 1, dy: 1), xRadius: 10, yRadius: 10)
        path.setLineDash([5, 4], count: 2, phase: 0)
        NSColor.separatorColor.setStroke()
        path.stroke()
        super.draw(dirtyRect)
    }
}
