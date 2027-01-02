import AppKit

/// Reads the running requests that the Router reports, one JSON line for each change: {"kilo": ["model"]}.
final class ActivityFeed {
    /// A chat runs its tools between two requests. The light stays on across these short gaps.
    private static let linger = 4.0
    private var buffer = Data()
    private var running: [String: [String]] = [:]
    private var shown: [String: (models: [String], ended: Date?)] = [:]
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
        for card in running.keys where cards[card] == nil { shown[card]?.ended = Date() }
        running = cards
        for (card, models) in cards { shown[card] = (models, nil) }
        publish()
    }

    private func publish() {
        let now = Date()
        var next: Double?
        for (card, state) in shown where running[card] == nil {
            let rest = Self.linger - now.timeIntervalSince(state.ended ?? .distantPast)
            if rest <= 0 { shown[card] = nil } else { next = min(next ?? rest, rest) }
        }
        if let next { DispatchQueue.main.asyncAfter(deadline: .now() + next + 0.02) { [weak self] in self?.publish() } }
        let value = shown.mapValues(\.models)
        guard value != live else { return }
        live = value
        onChange?(value)
    }
}

/// Lets blue lights travel along the routes of the menu bar icon while requests are running.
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

/// A soft green ring that breathes along the edge of a card while its service is answering.
/// The glow goes inwards, because the scroll view cuts off everything outside the outer cards.
final class LiveRing: NSView {
    private static let period = 1.2, depth = 9
    private let glow = CALayer()

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        glow.frame = bounds
        layer?.addSublayer(glow)
        for step in 0..<Self.depth {
            let line = CALayer(), inset = step == 0 ? 0 : Double(step) + 1
            line.frame = bounds.insetBy(dx: inset, dy: inset)
            line.cornerRadius = max(2, 10 - inset)
            line.borderWidth = step == 0 ? 2 : 1
            line.opacity = step == 0 ? 1 : Float(0.5 * pow(1 - Double(step) / Double(Self.depth), 1.6))
            glow.addSublayer(line)
        }
    }
    required init?(coder: NSCoder) { nil }

    // Clicks and drags belong to the card below.
    override func hitTest(_ point: NSPoint) -> NSView? { nil }

    override var wantsUpdateLayer: Bool { true }
    override func updateLayer() {
        effectiveAppearance.performAsCurrentDrawingAppearance {
            glow.sublayers?.forEach { $0.borderColor = Design.live.cgColor }
        }
    }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        glow.removeAllAnimations()
        guard window != nil, !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion else { return }
        let pulse = CABasicAnimation(keyPath: "opacity")
        (pulse.fromValue, pulse.toValue) = (1, 0.3)
        pulse.duration = Self.period
        pulse.autoreverses = true
        pulse.repeatCount = .infinity
        pulse.isRemovedOnCompletion = false
        pulse.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
        // The cards are rebuilt every few seconds. A common clock keeps the pulse even.
        pulse.beginTime = (CACurrentMediaTime() / (Self.period * 2)).rounded(.down) * Self.period * 2
        glow.add(pulse, forKey: "pulse")
    }
}
