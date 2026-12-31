import AppKit

/// Author, license and links. NOTICE requires the attribution.
enum About {
    static let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "?"
    static let copyright = "Copyright © 2026 Knutwurst"
    static let repository = URL(string: "https://github.com/knutwurst/claude-multi-router")!
    static let license = URL(string: "https://github.com/knutwurst/claude-multi-router/blob/main/LICENSE")!
    static let notice = URL(string: "https://github.com/knutwurst/claude-multi-router/blob/main/NOTICE")!
    static let donation = URL(string: "https://ko-fi.com/knutwurst")!
    static let donationNote = "It doesn't have to be a big donation. A few cents show me who uses the tool and cares about where it goes next. That keeps me motivated, and I know I'm not coding for the bin ;)"

    static func coffeeButton(_ title: String = "Buy me a coffee") -> NSButton {
        let button = LinkButton(title: title, url: donation)
        button.image = NSImage(systemSymbolName: "cup.and.saucer.fill", accessibilityDescription: nil)
        button.imagePosition = .imageLeading
        button.contentTintColor = .systemTeal
        button.bezelStyle = .rounded
        button.toolTip = "Support the development on Ko-fi"
        return button
    }

    static func link(_ title: String, to url: URL, size: CGFloat = 12) -> NSButton {
        let button = LinkButton(title: title, url: url)
        button.isBordered = false
        button.attributedTitle = NSAttributedString(string: title, attributes: [.foregroundColor: NSColor.linkColor, .font: NSFont.systemFont(ofSize: size)])
        button.toolTip = url.absoluteString
        button.setAccessibilityRole(.link)
        return button
    }
}

/// Opens its address in the browser.
final class LinkButton: NSButton {
    private(set) var url: URL?
    static var open: (URL) -> Void = { NSWorkspace.shared.open($0) }

    convenience init(title: String, url: URL) {
        self.init(title: title, target: nil, action: nil)
        self.url = url
        target = self
        action = #selector(follow)
        setContentCompressionResistancePriority(.required, for: .horizontal)
    }

    @objc private func follow() { if let url { Self.open(url) } }

    override func resetCursorRects() {
        if isBordered { super.resetCursorRects() } else { addCursorRect(bounds, cursor: .pointingHand) }
    }
}
