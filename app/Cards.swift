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

    /// While editing, the controls of the card rest and only the remove button reacts.
    private var removeButton: NSButton?
    func edit(removeButton button: NSButton) {
        removeButton = button
        button.setFrameOrigin(NSPoint(x: bounds.width - button.frame.width - 8, y: 8))
        subviews.forEach { $0.alphaValue = 0.45 }
        addSubview(button)
    }
    override func hitTest(_ point: NSPoint) -> NSView? {
        guard let removeButton, let hit = super.hitTest(point) else { return super.hitTest(point) }
        return hit.isDescendant(of: removeButton) ? hit : self
    }

    override func mouseDown(with event: NSEvent) { onDrag?(self, event) }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func menu(for event: NSEvent) -> NSMenu? { contextMenu?() }

    private var ring: LiveRing?
    /// Shows a pulsing ring while the Router waits for or receives an answer.
    func showLive(_ models: [String]?) {
        guard let models else { ring?.removeFromSuperview(); ring = nil; toolTip = details; return }
        let text = "Running now" + (models.isEmpty ? "" : ": " + models.joined(separator: ", "))
        toolTip = [text, details].compactMap { $0 }.joined(separator: "\n\n")
        guard ring == nil else { return }
        let view = LiveRing(frame: bounds)
        addSubview(view)
        ring = view
    }
    /// The tooltip without the running request.
    var details: String? { didSet { toolTip = details } }

    var lifted = false {
        didSet {
            wantsLayer = true
            layer?.masksToBounds = false
            shadow = lifted ? { let shadow = NSShadow(); shadow.shadowColor = .black.withAlphaComponent(0.35); shadow.shadowBlurRadius = 14; shadow.shadowOffset = NSSize(width: 0, height: -4); return shadow }() : nil
        }
    }
}

/// Red minus or green plus, as in the widget editor of macOS.
final class BadgeButton: NSButton {
    let card: String
    init(card: String, service: String, adds: Bool, target: AnyObject, action: Selector) {
        self.card = card
        super.init(frame: NSRect(x: 0, y: 0, width: 26, height: 26))
        self.target = target
        self.action = action
        isBordered = false
        title = ""
        let label = adds ? "Show \(service)" : "Hide \(service)"
        image = NSImage(systemSymbolName: adds ? "plus.circle.fill" : "minus.circle.fill", accessibilityDescription: label)?
            .withSymbolConfiguration(.init(pointSize: 19, weight: .medium).applying(.init(paletteColors: [.white, adds ? .systemGreen : .systemRed])))
        imagePosition = .imageOnly
        toolTip = label
        setAccessibilityLabel(label)
    }
    required init?(coder: NSCoder) { nil }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

/// Small gear next to the card title.
final class GearButton: NSButton {
    let card: String
    init(card: String, service: String, origin: NSPoint, target: AnyObject, action: Selector) {
        self.card = card
        super.init(frame: NSRect(origin: origin, size: NSSize(width: 16, height: 16)))
        self.target = target
        self.action = action
        isBordered = false
        title = ""
        let label = "Edit \(service) settings"
        image = NSImage(systemSymbolName: "gearshape", accessibilityDescription: label)?.withSymbolConfiguration(.init(pointSize: 10, weight: .regular))
        imagePosition = .imageOnly
        contentTintColor = .tertiaryLabelColor
        toolTip = label
        setAccessibilityLabel(label)
    }
    required init?(coder: NSCoder) { nil }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

/// A hidden card in the editor.
final class HiddenCardTile: Surface {
    static let height: CGFloat = 46
    init(info: CardInfo, frame: NSRect, target: AnyObject, action: Selector) {
        super.init(frame: frame)
        let icon = IconTile(symbol: info.symbol, tint: info.tint, label: info.service)
        icon.setFrameOrigin(NSPoint(x: 12, y: 10))
        let title = Design.label(info.service, size: 13, weight: .medium)
        title.frame = NSRect(x: 46, y: info.missing == nil ? 15 : 7, width: frame.width - 90, height: 17)
        let button = BadgeButton(card: info.id, service: info.service, adds: true, target: target, action: action)
        button.setFrameOrigin(NSPoint(x: frame.width - button.frame.width - 10, y: 10))
        for view in [icon, title, button] as [NSView] { addSubview(view) }
        if let missing = info.missing {
            let note = Design.label(missing.prefix(1).uppercased() + missing.dropFirst(), size: 11, color: .secondaryLabelColor)
            note.frame = NSRect(x: 46, y: 24, width: frame.width - 90, height: 15)
            addSubview(note)
        }
    }
    required init?(coder: NSCoder) { nil }
}

/// Changes the number of columns when dragged. It works in the borderless popup as well as in the window.
final class ColumnHandle: NSView {
    private let isRight: Bool
    private let begin: () -> Int
    private let change: (Int, Bool) -> Void

    init(isRight: Bool, begin: @escaping () -> Int, change: @escaping (Int, Bool) -> Void) {
        self.isRight = isRight
        self.begin = begin
        self.change = change
        super.init(frame: .zero)
        translatesAutoresizingMaskIntoConstraints = false
        toolTip = "Drag to change the number of columns"
    }
    required init?(coder: NSCoder) { nil }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override var mouseDownCanMoveWindow: Bool { false }
    override func resetCursorRects() { addCursorRect(bounds, cursor: .resizeLeftRight) }
    override func mouseDown(with event: NSEvent) {
        guard let window else { return }
        let start = NSEvent.mouseLocation.x, columns = begin()
        while let next = window.nextEvent(matching: [.leftMouseDragged, .leftMouseUp]), next.type != .leftMouseUp {
            let distance = (NSEvent.mouseLocation.x - start) * (isRight ? 1 : -1)
            change(columns + Int((distance / (Design.cardWidth + Design.gap)).rounded()), !isRight)
        }
    }
}

/// Fills a free place in the grid and opens the editor.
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
