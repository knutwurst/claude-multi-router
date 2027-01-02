import AppKit

enum Design {
    static let cardWidth: CGFloat = 379
    static let gap: CGFloat = 10
    static func width(columns: Int) -> CGFloat { CGFloat(columns) * (cardWidth + gap) - gap }
    static let margin: CGFloat = 22

    static func label(_ text: String, size: CGFloat, weight: NSFont.Weight = .regular, color: NSColor = .labelColor, digits: Bool = false) -> NSTextField {
        let field = NSTextField(labelWithString: text)
        field.font = digits ? .monospacedDigitSystemFont(ofSize: size, weight: weight) : .systemFont(ofSize: size, weight: weight)
        field.textColor = color
        field.lineBreakMode = .byTruncatingTail
        return field
    }

    /// System colors tuned to stay readable as small text on both appearances.
    static let warning = adaptive(light: (0.60, 0.29, 0.0), dark: (1.0, 0.70, 0.32))
    static let critical = adaptive(light: (0.75, 0.10, 0.10), dark: (1.0, 0.52, 0.49))

    private static func adaptive(light: (CGFloat, CGFloat, CGFloat), dark: (CGFloat, CGFloat, CGFloat)) -> NSColor {
        NSColor(name: nil) { appearance in
            let value = appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? dark : light
            return NSColor(srgbRed: value.0, green: value.1, blue: value.2, alpha: 1)
        }
    }

    static func paragraph(_ text: String) -> NSTextField {
        let field = NSTextField(wrappingLabelWithString: text)
        field.font = .systemFont(ofSize: 12)
        field.textColor = .secondaryLabelColor
        field.isSelectable = false
        field.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        return field
    }

    static func iconButton(_ symbol: String, _ label: String, toolTip: String? = nil) -> NSButton {
        let button = NSButton(title: "", target: nil, action: nil)
        button.image = NSImage(systemSymbolName: symbol, accessibilityDescription: label)?.withSymbolConfiguration(.init(pointSize: 14, weight: .regular))
        button.bezelStyle = .rounded
        button.contentTintColor = .labelColor
        button.toolTip = toolTip ?? label
        button.setAccessibilityLabel(label)
        button.widthAnchor.constraint(greaterThanOrEqualToConstant: 32).isActive = true
        return button
    }

    static func spinner() -> NSProgressIndicator {
        let spinner = NSProgressIndicator()
        spinner.style = .spinning
        spinner.controlSize = .small
        spinner.isDisplayedWhenStopped = false
        spinner.setAccessibilityLabel("Working")
        return spinner
    }

    /// Asks before an action. The action button names what happens; Return never triggers a destructive action.
    static func confirm(_ title: String, detail: String, action: String, destructive: Bool = false, in window: NSWindow?, completion: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = detail
        alert.alertStyle = destructive ? .warning : .informational
        let button = alert.addButton(withTitle: action)
        alert.addButton(withTitle: "Cancel")
        if destructive {
            button.hasDestructiveAction = true
            button.keyEquivalent = ""
        }
        if let window, window.isVisible, window.attachedSheet == nil {
            alert.beginSheetModal(for: window) { completion($0 == .alertFirstButtonReturn) }
        } else {
            NSApp.activate(ignoringOtherApps: true)
            completion(alert.runModal() == .alertFirstButtonReturn)
        }
    }

    /// Tells the user something that needs no decision.
    static func notice(_ title: String, detail: String, in window: NSWindow) {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = detail
        alert.alertStyle = .informational
        if window.isVisible, window.attachedSheet == nil {
            alert.beginSheetModal(for: window)
        } else {
            NSApp.activate(ignoringOtherApps: true)
            alert.runModal()
        }
    }

    static func drawRoutes(in rect: NSRect, color: NSColor, accent: NSColor, lineWidth: CGFloat, dot: CGFloat) {
        let start = NSPoint(x: rect.minX + dot, y: rect.midY)
        let ends = [rect.maxY - dot, rect.midY, rect.minY + dot].map { NSPoint(x: rect.maxX - dot, y: $0) }
        color.setStroke()
        for end in ends {
            let path = NSBezierPath()
            path.lineWidth = lineWidth
            path.lineCapStyle = .round
            path.move(to: start)
            path.curve(to: end, controlPoint1: NSPoint(x: rect.midX, y: start.y), controlPoint2: NSPoint(x: rect.midX, y: end.y))
            path.stroke()
        }
        func fill(_ center: NSPoint, _ radius: CGFloat, _ color: NSColor) {
            color.setFill()
            NSBezierPath(ovalIn: NSRect(x: center.x - radius, y: center.y - radius, width: radius * 2, height: radius * 2)).fill()
        }
        ends.forEach { fill($0, dot, color) }
        fill(start, dot * 1.25, accent)
    }

    static func statusIcon() -> NSImage {
        let image = NSImage(size: NSSize(width: 18, height: 16), flipped: false) { rect in
            // Gray while nothing runs. One layer, so the crossing lines do not add up.
            let context = NSGraphicsContext.current?.cgContext
            context?.setAlpha(0.55)
            context?.beginTransparencyLayer(auxiliaryInfo: nil)
            drawRoutes(in: rect.insetBy(dx: 1, dy: 1.5), color: .black, accent: .black, lineWidth: 1.4, dot: 1.9)
            context?.endTransparencyLayer()
            return true
        }
        image.isTemplate = true
        image.accessibilityDescription = "Claude Multi Router"
        return image
    }

    /// Green for running requests. The standard green has too little contrast on white (2.2:1, 3:1 is the minimum for symbols).
    static let live = NSColor(name: nil) { appearance in
        appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? .systemGreen : NSColor(srgbRed: 0.14, green: 0.54, blue: 0.24, alpha: 1)
    }

    /// The menu bar icon while requests are running. Without a phase it stands still.
    static func activeStatusIcon(phase: Double?, color: NSColor) -> NSImage {
        let image = NSImage(size: NSSize(width: 18, height: 16), flipped: false) { rect in
            let area = rect.insetBy(dx: 1, dy: 1.5), dot = 1.9
            // Full strength against the gray of the idle icon. Blue keeps a contrast of at least 3:1 on light and dark menu bars.
            drawRoutes(in: area, color: color, accent: color, lineWidth: 1.4, dot: dot)
            let start = NSPoint(x: area.minX + dot, y: area.midY)
            let ends = [area.maxY - dot, area.midY, area.minY + dot].map { NSPoint(x: area.maxX - dot, y: $0) }
            func spot(_ center: NSPoint, _ radius: CGFloat) {
                NSColor.systemBlue.setFill()
                NSBezierPath(ovalIn: NSRect(x: center.x - radius, y: center.y - radius, width: radius * 2, height: radius * 2)).fill()
            }
            spot(start, dot * 1.25)
            guard let phase else { return true }
            // One light after the other runs to the next target, which lights up when it arrives.
            let step = phase / 0.7, end = ends[Int(step) % ends.count], t = min(1, step.truncatingRemainder(dividingBy: 1) / 0.7)
            let u = 1 - t, a = u * u * u, c = t * t * t
            let point = NSPoint(x: a * start.x + 3 * u * t * area.midX + c * end.x, y: (a + 3 * u * u * t) * start.y + (3 * u * t * t + c) * end.y)
            spot(point, t < 1 ? 2.1 : 2.7)
            return true
        }
        image.accessibilityDescription = "Claude Multi Router, requests are running"
        return image
    }

    static func appIcon(_ side: CGFloat) -> NSImage {
        NSImage(size: NSSize(width: side, height: side), flipped: false) { rect in
            let unit = side / 128
            let shape = NSBezierPath(roundedRect: rect.insetBy(dx: 12 * unit, dy: 12 * unit), xRadius: 24 * unit, yRadius: 24 * unit)
            NSGradient(starting: NSColor(srgbRed: 0.17, green: 0.30, blue: 0.47, alpha: 1), ending: NSColor(srgbRed: 0.07, green: 0.13, blue: 0.23, alpha: 1))?.draw(in: shape, angle: -90)
            drawRoutes(in: rect.insetBy(dx: 33 * unit, dy: 37 * unit), color: .white, accent: NSColor(srgbRed: 0.36, green: 0.84, blue: 0.74, alpha: 1), lineWidth: 5.5 * unit, dot: 6.5 * unit)
            return true
        }
    }

    static func exportIcon(to folder: String) throws {
        for size in [16, 32, 128, 256, 512] {
            for scale in [1, 2] {
                let pixels = size * scale
                guard let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0) else { continue }
                NSGraphicsContext.saveGraphicsState()
                NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
                appIcon(CGFloat(pixels)).draw(in: NSRect(x: 0, y: 0, width: pixels, height: pixels))
                NSGraphicsContext.restoreGraphicsState()
                let name = "icon_\(size)x\(size)\(scale == 2 ? "@2x" : "").png"
                try bitmap.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: folder).appendingPathComponent(name))
            }
        }
    }
}

class Surface: NSView {
    override var isFlipped: Bool { true }
    override func draw(_ dirtyRect: NSRect) {
        let path = NSBezierPath(roundedRect: bounds.insetBy(dx: 0.5, dy: 0.5), xRadius: 10, yRadius: 10)
        NSColor.controlBackgroundColor.setFill()
        path.fill()
        NSColor.separatorColor.setStroke()
        path.stroke()
    }
}

final class Divider: NSView {
    override func draw(_ dirtyRect: NSRect) {
        NSColor.separatorColor.setFill()
        bounds.fill()
    }
}

final class IconTile: NSView {
    private let tint: NSColor
    init(symbol: String, tint: NSColor, label: String) {
        self.tint = tint
        super.init(frame: NSRect(x: 0, y: 0, width: 26, height: 26))
        let icon = NSImageView(frame: bounds)
        icon.image = NSImage(systemSymbolName: symbol, accessibilityDescription: label)?.withSymbolConfiguration(.init(pointSize: 12, weight: .semibold))
        icon.contentTintColor = tint
        icon.imageScaling = .scaleNone
        addSubview(icon)
    }
    required init?(coder: NSCoder) { nil }
    override func draw(_ dirtyRect: NSRect) {
        tint.withAlphaComponent(0.16).setFill()
        NSBezierPath(roundedRect: bounds, xRadius: 7, yRadius: 7).fill()
    }
}

final class Meter: NSView {
    private let fraction: Double
    private let tint: NSColor
    init(frame: NSRect, fraction: Double, tint: NSColor) {
        self.fraction = min(1, max(0, fraction))
        self.tint = tint
        super.init(frame: frame)
        setAccessibilityElement(true)
        setAccessibilityRole(.levelIndicator)
        setAccessibilityValue("\(Int(self.fraction * 100)) percent")
    }
    required init?(coder: NSCoder) { nil }
    override func draw(_ dirtyRect: NSRect) {
        let radius = bounds.height / 2
        NSColor.labelColor.withAlphaComponent(0.1).setFill()
        NSBezierPath(roundedRect: bounds, xRadius: radius, yRadius: radius).fill()
        guard fraction > 0 else { return }
        tint.setFill()
        NSBezierPath(roundedRect: NSRect(x: 0, y: 0, width: max(bounds.height, bounds.width * fraction), height: bounds.height), xRadius: radius, yRadius: radius).fill()
    }
}

final class StatusDot: NSView {
    var color: NSColor = .tertiaryLabelColor { didSet { needsDisplay = true } }
    override var intrinsicContentSize: NSSize { NSSize(width: 8, height: 8) }
    override func draw(_ dirtyRect: NSRect) {
        color.setFill()
        NSBezierPath(ovalIn: NSRect(x: 0, y: bounds.midY - 4, width: 8, height: 8)).fill()
    }
}
