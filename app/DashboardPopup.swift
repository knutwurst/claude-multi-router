import AppKit

/// The dashboard below the menu bar icon. It closes when the user clicks elsewhere or presses Escape.
final class DashboardPopup: NSPanel, NSWindowDelegate {
    private weak var anchor: NSStatusBarButton?
    private let background = NSVisualEffectView()

    init(anchor: NSStatusBarButton?) {
        self.anchor = anchor
        super.init(contentRect: .zero, styleMask: [.borderless], backing: .buffered, defer: false)
        title = "Claude Multi Router"
        isReleasedWhenClosed = false
        isOpaque = false
        backgroundColor = .clear
        hasShadow = true
        level = .floating
        hidesOnDeactivate = false
        animationBehavior = .utilityWindow
        collectionBehavior = [.moveToActiveSpace, .fullScreenAuxiliary, .transient, .ignoresCycle]
        background.material = .popover
        background.state = .active
        background.wantsLayer = true
        background.layer?.cornerRadius = 14
        background.layer?.cornerCurve = .continuous
        background.layer?.masksToBounds = true
        contentView = background
        delegate = self
    }

    override var canBecomeKey: Bool { true }
    override func cancelOperation(_ sender: Any?) { dismiss() }
    override func performClose(_ sender: Any?) { dismiss() }

    /// False when the menu bar has no room for the icon, for example behind the notch.
    var canOpen: Bool {
        guard let anchor, let host = anchor.window, let screen = host.screen else { return false }
        return host.occlusionState.contains(.visible) && screen.frame.intersects(host.frame)
    }

    func open(_ view: NSView) {
        guard let anchor, let host = anchor.window, let screen = host.screen else { return }
        let size = view.fittingSize
        setContentSize(size)
        view.frame = NSRect(origin: .zero, size: size)
        if view.superview !== background { background.addSubview(view) }
        let icon = host.convertToScreen(anchor.convert(anchor.bounds, to: nil))
        let area = screen.visibleFrame.insetBy(dx: 8, dy: 0)
        let x = max(area.minX, min(icon.midX - size.width / 2, area.maxX - size.width))
        setFrameTopLeftPoint(NSPoint(x: x, y: min(icon.minY, area.maxY) - 6))
        NSApp.activate(ignoringOtherApps: true)
        makeKeyAndOrderFront(nil)
        invalidateShadow()
        DispatchQueue.main.async { [weak self] in if self?.isVisible == true { anchor.highlight(true) } }
    }

    func fit(_ view: NSView, keepsRightEdge: Bool = false) {
        guard isVisible, view.superview === background else { return }
        let size = view.fittingSize, top = frame.maxY
        var x = keepsRightEdge ? frame.maxX - size.width : frame.minX
        if let area = screen?.visibleFrame.insetBy(dx: 8, dy: 0) { x = max(area.minX, min(x, area.maxX - size.width)) }
        setFrame(NSRect(x: x, y: top - size.height, width: size.width, height: size.height), display: true)
        view.frame = NSRect(origin: .zero, size: size)
        invalidateShadow()
    }

    func dismiss() {
        guard isVisible, attachedSheet == nil else { return }
        orderOut(nil)
        anchor?.highlight(false)
    }

    /// Runs after AppKit has settled the new key window, so a dialog of the popup keeps it open.
    func dismissIfUnfocused() {
        DispatchQueue.main.async { [weak self] in
            guard let self, !(self.isKeyWindow && NSApp.isActive), NSApp.modalWindow == nil, !self.pointerIsOnIcon else { return }
            self.dismiss()
        }
    }

    /// A click on the icon toggles the popup through the button's own action.
    private var pointerIsOnIcon: Bool {
        guard NSEvent.pressedMouseButtons != 0, let anchor, let host = anchor.window else { return false }
        return host.convertToScreen(anchor.convert(anchor.bounds, to: nil)).contains(NSEvent.mouseLocation)
    }

    func windowDidResignKey(_ notification: Notification) { dismissIfUnfocused() }
    func windowDidEndSheet(_ notification: Notification) {
        // AppKit does not return the focus to a borderless panel on its own.
        if NSApp.isActive { makeKey() }
        dismissIfUnfocused()
    }
}
