import AppKit

/// Reads the running requests that the Router reports, one JSON line for each change: {"kilo": ["model"]}.
final class ActivityFeed {
    /// Short requests stay visible for a moment.
    private static let minimum = 1.2
    private var buffer = Data()
    private var running: [String: [String]] = [:]
    private var shown: [String: (models: [String], since: Date)] = [:]
    private(set) var live: [String: [String]] = [:]
    var onChange: (([String: [String]]) -> Void)?

    /// Call on the main thread.
    func receive(_ data: Data) {
        buffer.append(data)
        while let end = buffer.firstIndex(of: 10) {
            let line = Data(buffer[buffer.startIndex..<end])
            buffer = Data(buffer[buffer.index(after: end)...])
            if let cards = (try? JSONSerialization.jsonObject(with: line)) as? [String: [String]] { update(cards) }
        }
    }

    func reset() { buffer = Data(); update([:]) }

    private func update(_ cards: [String: [String]]) {
        running = cards
        for (card, models) in cards { shown[card] = (models, shown[card]?.since ?? Date()) }
        publish()
    }

    private func publish() {
        let now = Date()
        var next: Double?
        for (card, state) in shown where running[card] == nil {
            let rest = Self.minimum - now.timeIntervalSince(state.since)
            if rest <= 0 { shown[card] = nil } else { next = min(next ?? rest, rest) }
        }
        if let next { DispatchQueue.main.asyncAfter(deadline: .now() + next + 0.02) { [weak self] in self?.publish() } }
        let value = shown.mapValues(\.models)
        guard value != live else { return }
        live = value
        onChange?(value)
    }
}

/// Lets green lights travel along the routes of the menu bar icon while requests are running.
final class StatusIconAnimator {
    private weak var button: NSStatusBarButton?
    private var timer: Timer?
    private var began = Date()

    init(button: NSStatusBarButton?) { self.button = button }

    var active = false {
        didSet {
            guard active != oldValue else { return }
            timer?.invalidate()
            timer = nil
            guard active else { button?.image = Design.statusIcon(); return }
            began = Date()
            draw()
            guard !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion else { return }
            let timer = Timer(timeInterval: 1.0 / 15, repeats: true) { [weak self] _ in self?.draw() }
            timer.tolerance = 0.01
            RunLoop.main.add(timer, forMode: .common)
            self.timer = timer
        }
    }

    private func draw() {
        guard let button else { return }
        let dark = button.effectiveAppearance.bestMatch(from: [.aqua, .darkAqua, .vibrantLight, .vibrantDark]).map { $0 == .darkAqua || $0 == .vibrantDark } ?? false
        let moving = !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        button.image = Design.activeStatusIcon(phase: moving ? Date().timeIntervalSince(began) : nil, color: dark ? .white : .black)
    }
}

/// A green dot with an expanding ring. It marks the card of a service that is answering right now.
final class LiveDot: NSView {
    private static let period = 1.4
    private let ring = CALayer(), dot = CALayer()

    init(center: NSPoint) {
        super.init(frame: NSRect(x: center.x - 5, y: center.y - 5, width: 10, height: 10))
        wantsLayer = true
        layer?.masksToBounds = false
        for part in [ring, dot] {
            part.frame = bounds
            part.cornerRadius = 5
            layer?.addSublayer(part)
        }
        dot.borderWidth = 1.5
        setAccessibilityElement(true)
        setAccessibilityRole(.image)
    }
    required init?(coder: NSCoder) { nil }

    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {
        effectiveAppearance.performAsCurrentDrawingAppearance {
            ring.backgroundColor = NSColor.systemGreen.cgColor
            dot.backgroundColor = NSColor.systemGreen.cgColor
            dot.borderColor = NSColor.controlBackgroundColor.cgColor
        }
    }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        ring.removeAllAnimations()
        ring.opacity = 0
        guard window != nil, !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion else { return }
        let scale = CABasicAnimation(keyPath: "transform.scale"), fade = CABasicAnimation(keyPath: "opacity")
        (scale.fromValue, scale.toValue) = (0.8, 2.2)
        (fade.fromValue, fade.toValue) = (0.7, 0)
        let pulse = CAAnimationGroup()
        pulse.animations = [scale, fade]
        pulse.duration = Self.period
        pulse.repeatCount = .infinity
        pulse.isRemovedOnCompletion = false
        pulse.timingFunction = CAMediaTimingFunction(name: .easeOut)
        // The cards are rebuilt every few seconds. A common clock keeps the pulse even.
        pulse.beginTime = (CACurrentMediaTime() / Self.period).rounded(.down) * Self.period
        ring.add(pulse, forKey: "pulse")
    }
}
