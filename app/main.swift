import Cocoa

final class RouterApp: NSObject, NSApplicationDelegate {
    private let app = NSApplication.shared
    private let statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    /// The detached window. The dashboard view moves between it and the popup.
    private var window: NSWindow!
    private let dashboardView = NSView()
    private lazy var popup = DashboardPopup(anchor: statusItem.button)
    private let detachButton = Design.iconButton("macwindow.on.rectangle", "Open in a separate window")
    private let dashboardStatus = NSTextField(labelWithString: "")
    private let usageView = UsageOverview()
    private let editButton = Design.iconButton("pencil", "Edit cards", toolTip: "Edit cards: show, hide and arrange them")
    private let refreshButton = Design.iconButton("arrow.clockwise", "Refresh", toolTip: "Load usage, limits and models again (Command-R)")
    private let automaticButton = NSButton(title: "Show available services only", target: nil, action: nil)
    private let doneButton = NSButton(title: "Done", target: nil, action: nil)
    private let byline = About.link("by Knutwurst", to: About.repository)
    private let headerRow = NSStackView()
    private let header = NSStackView()
    private var widths: [NSLayoutConstraint] = []
    private var statusWidth: NSLayoutConstraint?
    private var changingColumns = false
    private let activitySpinner = Design.spinner()
    private let modelSettings = ModelSettings()
    private let providerSettings = ProviderSettings()
    private let ollamaSettings = OllamaSettings()
    private var desktopDirectories: [String] = []
    private let quitButton = NSButton(title: "Stop and Quit", target: nil, action: nil)
    private let closeButton = NSButton(title: "Close", target: nil, action: nil)
    private let modeControl = NSSegmentedControl(labels: ["Plugin mode", "Third-party mode"], trackingMode: .selectOne, target: nil, action: nil)
    private let gatewayDot = StatusDot()
    private var quitRequested = false
    private var applicationTerminating = false
    private let gatewayLabel = NSTextField(labelWithString: "Router is starting")
    private var server: Process?
    private let activity = ActivityFeed()
    private lazy var iconAnimator = StatusIconAnimator(button: statusItem.button)
    private var modeTip = "Claude Multi Router"
    private var checkingGateway = false
    private var currentMode = -1
    private var installingPlugin = false
    private var profileRead = 0
    private var refreshPending = false
    private var actionInProgress = false {
        didSet {
            if !actionInProgress && refreshPending {
                refreshPending = false
                DispatchQueue.main.async { [weak self] in self?.refreshDashboard(nil) }
            }
            modeControl.isEnabled = !actionInProgress && currentMode >= 0
            for button in [refreshButton, usageView.resetButton] { button.isEnabled = !actionInProgress }
            if actionInProgress { activitySpinner.startAnimation(nil) } else { activitySpinner.stopAnimation(nil) }
        }
    }
    private var statsTimer: Timer?
    private var statsLoadInProgress = false
    /// Results of a statistics request that started before a card change are outdated.
    private var cardsVersion = 0
    private var savingCards = false
    private var waitingCards: Data?
    private var limitsLoadInProgress = false
    private var limitsLoaded = Date.distantPast
    private let backgroundMode = CommandLine.arguments.contains("--background")
    private let columnsKey = "RouterColumns"
    private let showDockKey = "RouterShowDockIcon"
    private let startPoolKey = "RouterStartPoolApp"

    func applicationDidFinishLaunching(_ notification: Notification) {
        app.setActivationPolicy(UserDefaults.standard.bool(forKey: showDockKey) ? .regular : .accessory)
        buildWindow()
        buildApplicationMenu()
        app.applicationIconImage = Design.appIcon(256)
        buildStatusMenu()
        if backgroundMode { refreshActiveService() }
        runReadOnlyCommand("health-status") { [weak self] result in
            switch result {
            case .success(let address): self?.showGateway("Router is running on " + address, .systemGreen)
            case .failure: self?.startServer()
            }
        }
        launchOllama()
        if startsPoolApp { launchPoolApp() }
        loadDesktopDirectories()
        // The menu bar places the icon shortly after launch.
        if !backgroundMode { DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { [weak self] in self?.showDashboard(nil) } }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool {
        showDashboard(nil)
        return false
    }

    func applicationDidResignActive(_ notification: Notification) { popup.dismissIfUnfocused() }

    func applicationWillTerminate(_ notification: Notification) {
        applicationTerminating = true
        if let server, server.isRunning { server.terminate() }
        guard let process = configuredProcess("ollama") else { return }
        process.arguments?.append("quit")
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        if (try? process.run()) != nil { process.waitUntilExit() }
    }

    private func launchOllama(attempts: Int = 20) {
        runReadOnlyCommand("ollama", arguments: ["launch"]) { [weak self] result in
            guard case .failure = result, attempts > 1 else { return }
            DispatchQueue.main.asyncAfter(deadline: .now() + 30) { self?.launchOllama(attempts: attempts - 1) }
        }
    }

    /// On unless the user turned it off.
    private var startsPoolApp: Bool { UserDefaults.standard.object(forKey: startPoolKey) as? Bool ?? true }

    /// Opens the CodexPool menu bar app that ships the codex-pool command in use. Nothing happens if there is none.
    private func launchPoolApp() {
        runReadOnlyCommand("provider-paths") { [weak self] result in
            guard let raw = try? result.get(),
                  let object = (try? JSONSerialization.jsonObject(with: Data(raw.utf8))) as? [String: Any],
                  let binary = (object["effective"] as? [String: Any])?["pool_binary"] as? String,
                  let bundle = PoolApp.bundle(containing: binary), !PoolApp.isRunning else { return }
            let options = NSWorkspace.OpenConfiguration()
            options.activates = false
            options.addsToRecentItems = false
            NSWorkspace.shared.openApplication(at: bundle, configuration: options) { _, error in
                guard let error else { return }
                DispatchQueue.main.async { self?.setStatus("CodexPool did not start", detail: error.localizedDescription, failed: true) }
            }
        }
    }

    private var routerURL: URL? { Bundle.main.resourceURL?.appendingPathComponent("router.py") }

    private func configuredProcess(_ mode: String) -> Process? {
        guard let routerURL else { return nil }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        process.arguments = ["python3", routerURL.path, mode]
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:" + NSHomeDirectory() + "/.local/bin"
        process.environment = env
        return process
    }

    private func startServer() {
        guard let process = configuredProcess("serve") else {
            showGateway("Router not found: router.py is missing from the app bundle.", .systemRed)
            return
        }
        server = process
        process.arguments?.append("report-activity")
        let reports = Pipe()
        process.standardOutput = reports
        reports.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil }
            DispatchQueue.main.async { if data.isEmpty { self?.activity.reset() } else { self?.activity.receive(data) } }
        }
        process.terminationHandler = { [weak self, weak process] _ in
            DispatchQueue.main.async {
                guard let self, let process, !self.applicationTerminating, self.server === process else { return }
                self.server = nil
                self.refreshGatewayStatus()
            }
        }
        do {
            try process.run()
            showGateway("Router is starting", .systemOrange)
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { [weak self] in self?.refreshGatewayStatus() }
        } catch {
            server = nil
            showGateway("Router did not start: \(error.localizedDescription)", .systemRed)
        }
    }

    private func refreshGatewayStatus() {
        guard !checkingGateway else { return }
        checkingGateway = true
        runReadOnlyCommand("health-status") { [weak self] result in
            guard let self else { return }
            self.checkingGateway = false
            switch result {
            case .success(let address): self.showGateway("Router is running on " + address, .systemGreen)
            case .failure: self.showGateway("Router is not reachable", .systemRed)
            }
        }
    }

    private func showGateway(_ text: String, _ color: NSColor) {
        gatewayLabel.stringValue = text
        gatewayDot.color = color
    }

    private func showMode() {
        modeControl.selectedSegment = currentMode
        modeControl.isEnabled = !actionInProgress && currentMode >= 0
    }

    private func buildWindow() {
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 812, height: 630), styleMask: [.titled, .closable, .miniaturizable], backing: .buffered, defer: false)
        window.tabbingMode = .disallowed
        window.title = "Claude Multi Router"
        window.isReleasedWhenClosed = false
        let title = Design.label("Claude Multi Router", size: 19, weight: .semibold)
        gatewayLabel.font = .systemFont(ofSize: 12)
        gatewayLabel.textColor = .secondaryLabelColor
        gatewayLabel.lineBreakMode = .byTruncatingTail
        gatewayLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        let gateway = NSStackView(views: [gatewayDot, gatewayLabel])
        gateway.spacing = 8
        let name = NSStackView(views: [title, byline])
        name.alignment = .firstBaseline
        name.spacing = 8
        let identity = NSStackView(views: [name, gateway])
        identity.orientation = .vertical
        identity.alignment = .leading
        identity.spacing = 3
        modeControl.target = self
        modeControl.action = #selector(modeSelected(_:))
        modeControl.setAccessibilityLabel("Claude Desktop mode")
        modeControl.setToolTip("Claude Desktop keeps your usual profile, projects and chats. You choose other models with /router in Claude Code.", forSegment: 0)
        modeControl.setToolTip("Claude Desktop switches to its third-party version with a separate profile. All its requests go through the Router.", forSegment: 1)
        showMode()
        let gear = Design.iconButton("gearshape", "Settings", toolTip: "Settings (Command-comma)")
        for (button, action) in [(gear, #selector(settingsAction(_:))), (detachButton, #selector(showWindow(_:))), (editButton, #selector(editAction(_:))), (refreshButton, #selector(refreshDashboard(_:)))] {
            button.target = self
            button.action = action
        }
        let tools = NSStackView(views: [editButton, refreshButton, detachButton, gear])
        tools.spacing = 6
        for view in [identity, NSView(), modeControl, tools] { headerRow.addArrangedSubview(view) }
        headerRow.alignment = .centerY
        headerRow.setCustomSpacing(12, after: modeControl)
        header.addArrangedSubview(headerRow)
        header.orientation = .vertical
        header.alignment = .leading
        header.spacing = 12

        usageView.onAccountAction = { [weak self] in self?.changeAccount($0) }
        usageView.onKeyAction = { [weak self] in self?.keyAction($0, label: $1) }
        usageView.onSettings = { [weak self] card in
            self?.settingsAction(nil)
            self?.providerSettings.show(card: card)
        }
        usageView.onCardsChange = { [weak self] in self?.saveCards($0) }
        usageView.onOllamaAction = { [weak self] in self?.ollamaCardAction($0) }
        usageView.onPluginInstall = { [weak self] in self?.installPlugin() }
        usageView.onResize = { [weak self] in if self?.changingColumns == false { self?.fitDashboard() } }

        for (button, action) in [(automaticButton, #selector(automaticCards(_:))), (doneButton, #selector(editAction(_:))), (quitButton, #selector(quit(_:))), (closeButton, #selector(closeWindow(_:)))] {
            button.target = self
            button.action = action
            button.bezelStyle = .rounded
            button.setContentCompressionResistancePriority(.required, for: .horizontal)
        }
        usageView.resetButton.target = self
        usageView.resetButton.action = #selector(resetUsage(_:))
        automaticButton.toolTip = "Shows a card for each service you can use and hides the rest"
        doneButton.keyEquivalent = "\r"
        refreshButton.keyEquivalent = "r"
        refreshButton.keyEquivalentModifierMask = .command
        quitButton.toolTip = "Stops the Router and closes the app"
        closeButton.toolTip = "Closes this window. The Router keeps running in the menu bar."
        closeButton.keyEquivalent = "\r"
        dashboardStatus.font = .systemFont(ofSize: 12)
        dashboardStatus.textColor = .secondaryLabelColor
        dashboardStatus.lineBreakMode = .byTruncatingTail
        dashboardStatus.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        let actions = NSStackView(views: [About.coffeeButton("Donate"), NSView(), closeButton, quitButton])
        let editing = NSStackView(views: [automaticButton, NSView(), doneButton])
        editing.isHidden = true
        let footer = NSStackView(views: [actions, editing])
        footer.orientation = .vertical
        usageView.onEditing = { [weak self] on in
            actions.isHidden = on
            editing.isHidden = !on
            self?.editButton.contentTintColor = on ? .controlAccentColor : .labelColor
            self?.fitDashboard()
        }
        // Messages share the "Usage since" line, where long errors have room.
        let status = NSStackView(views: [activitySpinner, dashboardStatus])
        status.spacing = 6
        status.translatesAutoresizingMaskIntoConstraints = false

        let root = NSStackView(views: [header, usageView, footer])
        root.orientation = .vertical
        root.alignment = .leading
        root.spacing = 16
        root.edgeInsets = NSEdgeInsets(top: 16, left: Design.margin, bottom: 18, right: Design.margin)
        root.translatesAutoresizingMaskIntoConstraints = false
        let content = dashboardView
        content.addSubview(root)
        content.addSubview(status)
        // Sits in the bottom margin, so it takes no room from the buttons.
        let version = Design.label(About.fullVersion, size: 9, color: .tertiaryLabelColor, digits: true)
        version.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(version)
        window.contentView = content
        NSLayoutConstraint.activate([
            root.leadingAnchor.constraint(equalTo: content.leadingAnchor), root.trailingAnchor.constraint(equalTo: content.trailingAnchor),
            status.trailingAnchor.constraint(equalTo: usageView.trailingAnchor), status.centerYAnchor.constraint(equalTo: usageView.topAnchor, constant: 8),
            version.centerXAnchor.constraint(equalTo: content.centerXAnchor), version.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -3),
            root.topAnchor.constraint(equalTo: content.topAnchor), root.bottomAnchor.constraint(equalTo: content.bottomAnchor),
            headerRow.widthAnchor.constraint(equalTo: header.widthAnchor),
            actions.widthAnchor.constraint(equalTo: footer.widthAnchor), editing.widthAnchor.constraint(equalTo: footer.widthAnchor)
        ])
        widths = [header, footer, usageView].map { $0.widthAnchor.constraint(equalToConstant: Design.width(columns: 2)) }
        let limit = status.widthAnchor.constraint(lessThanOrEqualToConstant: 530)
        statusWidth = limit
        NSLayoutConstraint.activate(widths + [limit])
        for isRight in [false, true] {
            let handle = ColumnHandle(isRight: isRight, begin: { [weak self] in self?.usageView.columns ?? 2 }) { [weak self] in self?.dragColumns($0, keepsRightEdge: $1) }
            content.addSubview(handle)
            NSLayoutConstraint.activate([
                handle.widthAnchor.constraint(equalToConstant: 8), handle.topAnchor.constraint(equalTo: content.topAnchor), handle.bottomAnchor.constraint(equalTo: content.bottomAnchor),
                isRight ? handle.trailingAnchor.constraint(equalTo: content.trailingAnchor) : handle.leadingAnchor.constraint(equalTo: content.leadingAnchor)
            ])
        }
        layoutColumns(savedColumns)
        window.setContentSize(content.fittingSize)
        window.center()
    }

    private func buildStatusMenu() {
        statusItem.length = 24
        statusItem.button?.image = Design.statusIcon()
        statusItem.button?.title = ""
        showStatusTip()
        activity.onChange = { [weak self] cards in
            guard let self else { return }
            self.iconAnimator.active = !cards.isEmpty
            self.usageView.live = cards
            self.showStatusTip()
        }
        statusItem.button?.target = self
        statusItem.button?.action = #selector(statusIconClicked(_:))
        statusItem.button?.sendAction(on: [.leftMouseUp, .rightMouseUp])
    }

    private func buildApplicationMenu() {
        let main = NSMenu()
        let appMenuItem = NSMenuItem()
        main.addItem(appMenuItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "About Claude Multi Router", action: #selector(aboutAction(_:)), keyEquivalent: "").target = self
        appMenu.addItem(withTitle: "Donate", action: #selector(donateAction(_:)), keyEquivalent: "").target = self
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Settings", action: #selector(settingsAction(_:)), keyEquivalent: ",").target = self
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Close Window", action: #selector(closeWindow(_:)), keyEquivalent: "w").target = self
        appMenu.addItem(withTitle: "Quit Claude Multi Router", action: #selector(quit(_:)), keyEquivalent: "q").target = self
        appMenuItem.submenu = appMenu
        let editItem = NSMenuItem()
        main.addItem(editItem)
        let edit = NSMenu(title: "Edit")
        for (title, action, key) in [("Undo", #selector(UndoManager.undo), "z"), ("Redo", #selector(UndoManager.redo), "Z"), ("Cut", #selector(NSText.cut(_:)), "x"), ("Copy", #selector(NSText.copy(_:)), "c"), ("Paste", #selector(NSText.paste(_:)), "v"), ("Select All", #selector(NSText.selectAll(_:)), "a")] {
            edit.addItem(withTitle: title, action: action, keyEquivalent: key)
        }
        editItem.submenu = edit
        app.mainMenu = main
    }

    private var savedColumns: Int { UserDefaults.standard.object(forKey: columnsKey) as? Int ?? 2 }

    /// The header moves the mode switch to its own line when one column leaves no room for it.
    private func layoutColumns(_ wanted: Int, on screen: NSScreen? = nil) {
        let room = (screen ?? NSScreen.main)?.visibleFrame.width ?? 1280
        let most = Int((room - 16 - 2 * Design.margin + Design.gap) / (Design.cardWidth + Design.gap))
        let columns = max(1, min(wanted, most))
        let width = Design.width(columns: columns), narrow = columns == 1
        widths.forEach { $0.constant = width }
        statusWidth?.constant = narrow ? width : width - 238
        byline.isHidden = narrow
        if narrow != (modeControl.superview === header) {
            modeControl.removeFromSuperview()
            if narrow { header.addArrangedSubview(modeControl) } else {
                headerRow.insertArrangedSubview(modeControl, at: 2)
                headerRow.setCustomSpacing(12, after: modeControl)
            }
        }
        usageView.setColumns(columns)
    }

    private func dragColumns(_ wanted: Int, keepsRightEdge: Bool) {
        let before = usageView.columns
        // The height changes along the way, which would move the edge that has to stay.
        changingColumns = true
        layoutColumns(wanted, on: dashboardView.window?.screen)
        changingColumns = false
        guard usageView.columns != before else { return }
        UserDefaults.standard.set(usageView.columns, forKey: columnsKey)
        fitDashboard(keepsRightEdge: keepsRightEdge)
    }

    @objc private func editAction(_ sender: Any?) { usageView.isEditing.toggle() }
    @objc private func automaticCards(_ sender: Any?) { usageView.showAvailableCards() }

    private var dashboardIsVisible: Bool { window.isVisible || popup.isVisible }

    /// Opens the popup. A visible window stays in use, and so does the window for people who keep a Dock icon.
    @objc private func showDashboard(_ sender: Any?) {
        guard !window.isVisible, !UserDefaults.standard.bool(forKey: showDockKey), popup.canOpen else { showWindow(sender); return }
        usageView.isEditing = false
        detachButton.isHidden = false
        closeButton.isHidden = true
        layoutColumns(savedColumns, on: statusItem.button?.window?.screen)
        popup.open(dashboardView)
        refreshDashboardData()
    }

    @objc private func showWindow(_ sender: Any?) {
        guard popup.attachedSheet == nil else { return }
        popup.dismiss()
        detachButton.isHidden = true
        closeButton.isHidden = false
        if window.contentView !== dashboardView {
            dashboardView.removeFromSuperview()
            window.contentView = dashboardView
            layoutColumns(savedColumns, on: window.screen)
            window.setContentSize(dashboardView.fittingSize)
        }
        app.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
        refreshDashboardData()
    }

    private func refreshDashboardData() {
        refreshActiveService()
        loadStats()
        refreshLimits()
        startStatsTimer()
    }

    @objc private func closeWindow(_ sender: Any?) {
        // The menu command closes the window in front; the footer button and status icon close the detached window.
        if sender is NSMenuItem, let key = app.keyWindow { key.performClose(nil) } else { window.performClose(nil) }
    }

    @objc private func quit(_ sender: Any?) {
        guard !quitRequested else { return }
        quitRequested = true
        runReadOnlyCommand("quit-status") { [weak self] result in
            guard let self else { return }
            let state = (try? result.get()).flatMap { $0.data(using: .utf8) }.flatMap { (try? JSONSerialization.jsonObject(with: $0)) as? [String: Any] } ?? [:]
            self.confirmQuit(active: state["active"] as? Int ?? 0, models: state["models"] as? [String] ?? [])
        }
    }

    private func confirmQuit(active: Int, models: [String]) {
        var lines = [active > 0 ? (active == 1 ? "1 request is running. Quitting cuts off its answer." : "\(active) requests are running. Quitting cuts off their answers.") : "Chats that use the Router stop working until you open the app again."]
        if !models.isEmpty { lines.append("Ollama stops too and unloads \(models.joined(separator: " and ")). If it is writing an answer, that answer is cut off.") }
        lines.append("The Router keeps running in the menu bar when you close its window. Choose Cancel to keep it running.")
        Design.confirm(active > 0 ? "A model is still working. Quit anyway?" : "Quit Claude Multi Router?", detail: lines.joined(separator: "\n\n"), action: "Stop and Quit", destructive: true, in: dialogWindow) { [weak self] accepted in
            self?.quitRequested = false
            if accepted { self?.app.terminate(nil) }
        }
    }

    @objc private func statusIconClicked(_ sender: Any?) {
        if NSApp.currentEvent?.type == .rightMouseUp {
            let menu = NSMenu()
            menu.addItem(withTitle: "Open Claude Multi Router", action: #selector(showDashboard(_:)), keyEquivalent: "").target = self
            menu.addItem(withTitle: "Open in a separate window", action: #selector(showWindow(_:)), keyEquivalent: "").target = self
            menu.addItem(withTitle: "Settings", action: #selector(settingsAction(_:)), keyEquivalent: ",").target = self
            menu.addItem(.separator())
            menu.addItem(withTitle: "About Claude Multi Router", action: #selector(aboutAction(_:)), keyEquivalent: "").target = self
            menu.addItem(withTitle: "Donate", action: #selector(donateAction(_:)), keyEquivalent: "").target = self
            menu.addItem(.separator())
            menu.addItem(withTitle: "Stop and Quit", action: #selector(quit(_:)), keyEquivalent: "q").target = self
            menu.popUp(positioning: nil, at: NSEvent.mouseLocation, in: nil)
        } else if window.isVisible, window.attachedSheet == nil, window.occlusionState.contains(.visible) {
            closeWindow(sender)
        } else if popup.isVisible {
            popup.dismiss()
        } else { showDashboard(sender) }
    }

    private func loadStats() {
        guard !statsLoadInProgress else { return }
        statsLoadInProgress = true
        let version = cardsVersion
        runReadOnlyCommand("stats") { [weak self] result in
            guard let self else { return }
            self.statsLoadInProgress = false
            if case .success(let raw) = result, version == self.cardsVersion { self.usageView.render(raw) }
        }
    }

    private func ollamaCardAction(_ action: String) {
        let starts = action == "start"
        usageView.showOllama(busy: starts ? "Starting" : "Stopping")
        runReadOnlyCommand("ollama", arguments: [action]) { [weak self] result in
            guard let self else { return }
            var problem: String?
            if case .failure(let error) = result { problem = self.conciseError(error.localizedDescription, fallback: starts ? "Ollama did not start." : "Ollama did not stop.") }
            if let problem, !starts { self.setStatus("Ollama", detail: problem, failed: true) }
            // A snapshot that is already loading can still contain the old state.
            self.cardsVersion += 1
            self.runReadOnlyCommand("stats") { [weak self] result in
                guard let self else { return }
                if case .success(let raw) = result { self.cardsVersion += 1; self.usageView.render(raw) }
                self.usageView.showOllama(busy: nil, error: starts ? problem : nil)
            }
        }
    }

    private func saveCards(_ settings: Data) {
        cardsVersion += 1
        guard !savingCards else { waitingCards = settings; return }
        savingCards = true
        runReadOnlyCommand("set-cards", input: settings) { [weak self] result in
            guard let self else { return }
            self.savingCards = false
            if let next = self.waitingCards { self.waitingCards = nil; self.saveCards(next); return }
            switch result {
            case .success(let raw): self.cardsVersion += 1; self.usageView.render(raw)
            case .failure(let error):
                self.setStatus("Cards not saved", detail: self.conciseError(error.localizedDescription, fallback: "Unknown error"), failed: true)
                self.loadStats()
            }
        }
    }

    /// Keeps the top edge in place when cards appear or disappear.
    private func fitDashboard(keepsRightEdge: Bool = false) {
        dashboardView.layoutSubtreeIfNeeded()
        let size = dashboardView.fittingSize
        if window.contentView === dashboardView {
            var frame = window.frameRect(forContentRect: NSRect(origin: .zero, size: size))
            var x = keepsRightEdge ? window.frame.maxX - frame.width : window.frame.minX
            if frame.width != window.frame.width, let area = window.screen?.visibleFrame { x = max(area.minX, min(x, area.maxX - frame.width)) }
            frame.origin = NSPoint(x: x, y: window.frame.maxY - frame.height)
            window.setFrame(frame, display: true)
        } else { popup.fit(dashboardView, keepsRightEdge: keepsRightEdge) }
    }

    private func refreshLimits() {
        guard !limitsLoadInProgress, !actionInProgress, Date().timeIntervalSince(limitsLoaded) > 60 else { return }
        limitsLoadInProgress = true
        runReadOnlyCommand("limits-refresh") { [weak self] _ in
            self?.limitsLoadInProgress = false
            self?.limitsLoaded = Date()
            self?.loadStats()
        }
    }

    private func changeAccount(_ action: AccountAction) {
        guard !actionInProgress else { setStatus("Working", detail: "Please wait a moment."); return }
        let service = action.provider == "codex" ? "Codex" : "Claude"
        switch action.kind {
        case .select:
            runAccount(["account-select", action.provider, action.account], status: "Switching account", detail: "", success: "\(service) now uses \(action.title).")
        case .add:
            confirm("Add a \(service) account?", action: "Open sign-in page", detail: "Your browser opens the sign-in page. Choose the account or workspace you want the Router to use. Your current login stays as it is.") { [weak self] in
                self?.runAccount(["account-add", action.provider], status: "Waiting for sign-in", detail: "Finish it in your browser.", success: "The new \(service) account is active.")
            }
        case .remove:
            confirm("Remove \(action.title)?", action: "Remove account", destructive: true, detail: "This signs the Router out of this account and deletes its local login. You can add it again later.") { [weak self] in
                self?.runAccount(["account-remove", action.provider, action.account], status: "Removing account", detail: "", success: "Account removed.")
            }
        }
    }

    private func runAccount(_ arguments: [String], status: String, detail: String, success: String) {
        actionInProgress = true
        setStatus(status, detail: detail)
        runReadOnlyCommand(arguments[0], arguments: Array(arguments.dropFirst())) { [weak self] result in
            guard let self else { return }
            self.actionInProgress = false
            switch result {
            case .success(let raw):
                self.limitsLoaded = Date()
                self.usageView.render(raw)
                self.setStatus("Done", detail: success)
            case .failure(let error):
                self.setStatus("Account not changed", detail: self.conciseError(error.localizedDescription, fallback: "Unknown error"), failed: true)
            }
        }
    }

    private func startStatsTimer() {
        guard statsTimer == nil else { return }
        statsTimer = Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [weak self] _ in
            guard let self, self.dashboardIsVisible, !self.actionInProgress else { return }
            self.loadStats()
            self.refreshLimits()
            self.refreshGatewayStatus()
        }
    }

    @objc private func refreshDashboard(_ sender: Any?) {
        guard !actionInProgress else {
            if sender == nil { refreshPending = true } else { setStatus("Working", detail: "Please wait a moment.") }
            return
        }
        actionInProgress = true
        refreshButton.isEnabled = false
        runReadOnlyCommand("stats-refresh") { [weak self] result in
            guard let self else { return }
            if case .success(let raw) = result { self.usageView.render(raw) } else { self.loadStats() }
            let statsError: String? = { if case .failure(let error) = result { return self.conciseError(error.localizedDescription, fallback: "Could not refresh statistics.") }; return nil }()
            self.runReadOnlyCommand("refresh-catalog") { catalogResult in
                let catalogError: String? = { if case .failure(let error) = catalogResult { return self.conciseError(error.localizedDescription, fallback: "Could not refresh the catalog.") }; return nil }()
                self.actionInProgress = false
                self.refreshButton.isEnabled = true
                self.providerSettings.apis.load()
                let errors = [statsError, catalogError].compactMap { $0 }
                if errors.isEmpty {
                    self.refreshActiveService()
                    self.setStatus("Refreshed", detail: "Statistics and model catalog loaded.")
                } else {
                    self.setStatus("Partly refreshed", detail: errors.joined(separator: " "), failed: true)
                }
            }
        }
    }

    @objc private func modeSelected(_ sender: NSSegmentedControl) {
        let selection = sender.selectedSegment
        showMode()
        guard !actionInProgress, selection >= 0, selection != currentMode else { return }
        let plugin = selection == 0
        let proceed: () -> Void = { [weak self] in
            self?.run(plugin ? "pro" : "all", success: plugin ? "Plugin mode is active." : "Third-party mode is active. Choose a model in Claude Desktop.")
        }
        if claudeDesktopIsRunning {
            confirm(plugin ? "Switch to Plugin mode?" : "Switch to Third-party mode?", action: "Switch mode", detail: "Claude Desktop is running. The change takes effect after you restart it.", then: proceed)
        } else { proceed() }
    }

    private var claudeDesktopIsRunning: Bool {
        let apps = NSWorkspace.shared.runningApplications.filter { $0.bundleIdentifier == "com.anthropic.claudefordesktop" && !$0.isTerminated }
        guard !apps.isEmpty else { return false }
        guard !desktopDirectories.isEmpty else { return true }
        for app in apps {
            let task = Process(); task.executableURL = URL(fileURLWithPath: "/bin/ps"); task.arguments = ["-ww", "-p", String(app.processIdentifier), "-o", "command="]
            let pipe = Pipe(); task.standardOutput = pipe; task.standardError = Pipe()
            do {
                try task.run(); let command = String(decoding: pipe.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self); task.waitUntilExit()
                guard task.terminationStatus == 0 else { return true }
                let args = command.split(whereSeparator: \.isWhitespace).map(String.init)
                var i = 0
                while i < args.count {
                    let arg = args[i]
                    if arg == "--user-data-dir", i + 1 < args.count {
                        if desktopDirectories.contains(args[i + 1].trimmingCharacters(in: CharacterSet(charactersIn: "\"'"))) { return true }
                        i += 2; continue
                    }
                    if arg.hasPrefix("--user-data-dir=") {
                        let value = String(arg.dropFirst("--user-data-dir=".count)).trimmingCharacters(in: CharacterSet(charactersIn: "\"'"))
                        if desktopDirectories.contains(value) { return true }
                    }
                    i += 1
                }
                if !args.contains(where: { $0 == "--user-data-dir" || $0.hasPrefix("--user-data-dir=") }) { return true }
            } catch { return true }
        }
        return false
    }

    /// Dialogs opened from Settings stay on that window instead of jumping back to the dashboard.
    private var dialogWindow: NSWindow {
        let dashboard: NSWindow = popup.isVisible ? popup : window
        return dashboard.isKeyWindow ? dashboard : providerSettings.activeWindow ?? dashboard
    }

    private func confirm(_ title: String, action label: String, destructive: Bool = false, detail: String, then action: @escaping () -> Void) {
        Design.confirm(title, detail: detail, action: label, destructive: destructive, in: dialogWindow) { if $0 { action() } }
    }

    private func run(_ mode: String, extra: String? = nil, success: String) {
        guard !actionInProgress else { return }
        actionInProgress = true
        setStatus("Working", detail: "Updating the profile.")
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self else { return }
            guard let process = self.configuredProcess(mode) else {
                DispatchQueue.main.async { self.actionInProgress = false; self.setStatus("Action failed", detail: "router.py is missing from the app bundle.", failed: true) }
                return
            }
            if let extra { process.arguments?.append(extra) }
            let pipe = Pipe()
            process.standardOutput = pipe
            process.standardError = pipe
            do {
                try process.run()
                let output = pipe.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
                DispatchQueue.main.async {
                    self.actionInProgress = false
                    self.refreshActiveService()
                    self.loadStats()
                    if process.terminationStatus == 0 { self.setStatus("Done", detail: success) }
                    else { self.setStatus("Action failed", detail: self.conciseError(String(decoding: output, as: UTF8.self), fallback: "Exit code \(process.terminationStatus)"), failed: true) }
                }
            } catch { DispatchQueue.main.async { self.actionInProgress = false; self.setStatus("Could not start", detail: error.localizedDescription, failed: true) } }
        }
    }

    private func setStatus(_ status: String, detail: String, failed: Bool = false) {
        let text = detail.isEmpty ? status : status.isEmpty ? detail : "\(status): \(detail)"
        dashboardStatus.stringValue = text
        dashboardStatus.textColor = failed ? Design.critical : .secondaryLabelColor
        dashboardStatus.toolTip = text.isEmpty ? nil : text
        usageView.hidesPluginHint = installingPlugin || !text.isEmpty
        if !failed, !text.isEmpty { clearStatus(text) }
        providerSettings.report(text, failed: failed)
    }

    /// Finished messages leave after a few seconds. Errors stay until the next action.
    private func clearStatus(_ text: String) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 6) { [weak self] in
            guard let self, self.dashboardStatus.stringValue == text else { return }
            if self.actionInProgress { self.clearStatus(text) } else { self.setStatus("", detail: "") }
        }
    }

    private func conciseError(_ output: String, fallback: String) -> String {
        let lines = output.split(whereSeparator: \.isNewline).map(String.init)
        let message = lines.first(where: { $0.hasPrefix("Traceback") }) == nil ? lines.joined(separator: " ") : (lines.last ?? "")
        var trimmed = message.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.hasPrefix("ValueError: ") { trimmed.removeFirst("ValueError: ".count) }
        guard !trimmed.isEmpty else { return fallback }
        return trimmed.count > 240 ? String(trimmed.prefix(237)) + "…" : trimmed
    }

    private func showStatusTip() {
        let names = activity.live.keys.sorted().map { card in usageView.name(of: card) + (activity.live[card].map { $0.isEmpty ? "" : " (\($0.joined(separator: ", ")))" } ?? "") }
        statusItem.button?.toolTip = modeTip + (names.isEmpty ? "" : "\nRunning now: " + names.joined(separator: ", "))
    }

    private func refreshActiveService() {
        profileRead += 1
        let request = profileRead
        runReadOnlyCommand("active-service") { [weak self] result in
            guard let self, request == self.profileRead else { return }
            let service = (try? result.get()) ?? "Unknown"
            self.currentMode = service == "Claude Desktop" ? 0 : (service == "All models" ? 1 : -1)
            self.showMode()
            self.modeTip = self.currentMode == 0 ? "Claude Multi Router: Plugin mode" : self.currentMode == 1 ? "Claude Multi Router: Third-party mode" : "Claude Multi Router"
            self.showStatusTip()
        }
    }

    private func loadDesktopDirectories() {
        runReadOnlyCommand("desktop-dirs") { [weak self] result in
            guard case .success(let raw) = result, let data = raw.data(using: .utf8),
                  let paths = (try? JSONSerialization.jsonObject(with: data)) as? [String] else { return }
            self?.desktopDirectories = paths
        }
    }

    @objc private func modelsAction(_ sender: Any?) {
        guard !actionInProgress else { return }
        actionInProgress = true
        setStatus("Loading models", detail: "")
        runReadOnlyCommand("model-options") { [weak self] result in
            guard let self else { return }
            self.actionInProgress = false
            switch result {
            case .success(let raw):
                self.setStatus("", detail: "")
                let parent = self.dialogWindow
                guard parent.isVisible else { return }
                if !self.modelSettings.show(raw, in: parent, save: { [weak self] in self?.saveModels($0) }) {
                    self.setStatus("Could not load models", detail: "The router returned an invalid list.", failed: true)
                }
            case .failure(let error):
                self.setStatus("Could not load models", detail: self.conciseError(error.localizedDescription, fallback: "Unknown error"), failed: true)
            }
        }
    }

    private func saveModels(_ selection: Data) {
        actionInProgress = true
        runReadOnlyCommand("set-visibility", input: selection) { [weak self] result in
            guard let self else { return }
            self.actionInProgress = false
            switch result {
            case .success(let raw):
                self.modelSettings.finish(error: nil)
                let restart = raw.contains("\"active\": true") && self.claudeDesktopIsRunning
                self.setStatus("Models saved", detail: restart ? "Restart Claude Desktop to update its list." : "The plugin shows the new list the next time you open it.")
            case .failure(let error):
                self.modelSettings.finish(error: self.conciseError(error.localizedDescription, fallback: "Could not save the selection."))
            }
        }
    }

    @objc private func ollamaAction(_ sender: Any?) {
        ollamaSettings.show(in: dialogWindow) { [weak self] arguments, completion in
            self?.runReadOnlyCommand("ollama", arguments: arguments) { result in
                completion(result.mapError { NSError(domain: "Router", code: 1, userInfo: [NSLocalizedDescriptionKey: self?.conciseError($0.localizedDescription, fallback: "Ollama command failed.") ?? $0.localizedDescription]) })
            }
        }
    }

    private var pluginDetail: String {
        switch usageView.pluginState {
        case "current": return "Version \(usageView.pluginVersion ?? "?") is installed and matches the app. It adds the /router command to Claude Code."
        case "outdated" where usageView.pluginVersion == About.version: return "The installed files do not match this app. Install the plugin again."
        case "outdated": return "Version \(usageView.pluginVersion ?? "?") is installed, but app \(About.version) needs its own version. Install the plugin again."
        case "disabled": return "Installed, but turned off in Claude Code."
        case "missing": return "Not installed. It adds the /router command to Claude Code."
        default: return "Add the /router command to Claude Code or update it."
        }
    }

    @objc private func installPluginAction(_ sender: Any?) {
        confirm("Install the Claude Code plugin?", action: "Install plugin", detail: "This adds the /router command to your Claude Code profile or updates it. Restart open sessions or run /reload-plugins afterwards.") { [weak self] in
            self?.installPlugin()
        }
    }

    private func installPlugin() {
        guard !actionInProgress else { return }
        actionInProgress = true
        installingPlugin = true
        setStatus("", detail: "")
        runReadOnlyCommand("install-plugin") { [weak self] result in
            guard let self else { return }
            // A snapshot that is already loading still contains the old plugin.
            self.cardsVersion += 1
            self.runReadOnlyCommand("stats") { [weak self] stats in
                guard let self else { return }
                if case .success(let raw) = stats { self.cardsVersion += 1; self.usageView.render(raw) }
                self.actionInProgress = false
                self.installingPlugin = false
                switch result {
                case .success:
                    self.setStatus("", detail: "")
                    Design.notice("Plugin installed", detail: "Run /reload-plugins in open Claude Code sessions.", in: self.dialogWindow)
                case .failure(let error):
                    self.setStatus("Plugin not installed", detail: self.conciseError(error.localizedDescription, fallback: "Unknown error"), failed: true)
                }
            }
        }
    }

    private func runReadOnlyCommand(_ mode: String, arguments: [String] = [], input: Data? = nil, completion: @escaping (Result<String, Error>) -> Void) {
        DispatchQueue.global(qos: .utility).async { [weak self] in
            guard let process = self?.configuredProcess(mode) else { DispatchQueue.main.async { completion(.failure(NSError(domain: "Router", code: 1, userInfo: [NSLocalizedDescriptionKey: "router.py is missing from the app bundle."]))) }; return }
            process.arguments?.append(contentsOf: arguments)
            let pipe = Pipe(); process.standardOutput = pipe; process.standardError = pipe
            let source = input.map { _ in Pipe() }
            if let source { process.standardInput = source }
            do {
                try process.run()
                if let source, let input { source.fileHandleForWriting.write(input); source.fileHandleForWriting.closeFile() }
                let data = pipe.fileHandleForReading.readDataToEndOfFile(); process.waitUntilExit()
                let value = String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
                DispatchQueue.main.async {
                    if process.terminationStatus == 0 { completion(.success(value)) }
                    else { completion(.failure(NSError(domain: "Router", code: Int(process.terminationStatus), userInfo: [NSLocalizedDescriptionKey: value.isEmpty ? "Router command \(mode) failed." : value]))) }
                }
            } catch { DispatchQueue.main.async { completion(.failure(error)) } }
        }
    }

    @objc private func donateAction(_ sender: Any?) { LinkButton.open(About.donation) }

    @objc private func aboutAction(_ sender: Any?) {
        settingsAction(sender)
        providerSettings.showAbout()
    }

    @objc private func settingsAction(_ sender: Any?) {
        providerSettings.apis.command = { [weak self] arguments, input, completion in
            self?.runReadOnlyCommand(arguments[0], arguments: Array(arguments.dropFirst()), input: input, completion: completion)
        }
        providerSettings.apis.onSaved = { [weak self] in self?.refreshDashboard(nil) }
        providerSettings.show(command: { [weak self] mode, input, completion in
            self?.runReadOnlyCommand(mode, input: input, completion: completion)
        }, general: [
            .init(title: "Start at login", detail: "Open the Router in the menu bar when you sign in.", checked: { RouterLogin.enabled }) { [weak self] in self?.toggleLogin(nil) },
            .init(title: "Show Dock icon", detail: "Keep the app in the Dock as well as in the menu bar.", checked: { [weak self] in
                guard let self else { return false }
                return UserDefaults.standard.bool(forKey: self.showDockKey)
            }) { [weak self] in self?.toggleDockIcon(nil) },
            .init(title: "Models in the menus", detail: "Hide services and models you don't use from /router and Third-party mode.", button: "Select models") { [weak self] in self?.modelsAction(nil) },
            .init(title: "Claude Code plugin", detail: pluginDetail, button: usageView.pluginState == "outdated" ? "Update plugin" : "Install plugin") { [weak self] in self?.installPluginAction(nil) },
            .init(title: "Original configuration", detail: "Bring back the Claude files saved before the first mode change.", button: "Restore") { [weak self] in self?.restoreAction(nil) },
        ], providers: [
            "Codex Pool": [.init(title: "Start CodexPool with the Router", detail: "Open the CodexPool menu bar app when the Router starts.", checked: { [weak self] in self?.startsPoolApp ?? false }) { [weak self] in self?.togglePoolApp() }],
            "DeepSeek": [apiKeyAction("deepseek", "DeepSeek")],
            "Kimi": [apiKeyAction("kimi", "Kimi")],
            "Ollama": [.init(title: "Local models", detail: "Load or unload models and choose how long they stay in memory.", button: "Manage models", needsSavedPaths: true) { [weak self] in self?.ollamaAction(nil) }],
        ])
    }

    private func apiKeyAction(_ provider: String, _ label: String) -> ProviderSettings.Action {
        .init(title: "API key", detail: "Save a key for the address in use.", button: "Save key", needsSavedPaths: true) { [weak self] in self?.keyAction(provider, label: label) }
    }

    @objc private func toggleLogin(_ sender: Any?) {
        do { try RouterLogin.setEnabled(!RouterLogin.enabled) }
        catch { setStatus("Could not change the login setting", detail: error.localizedDescription, failed: true) }
    }

    private func togglePoolApp() {
        let start = !startsPoolApp
        UserDefaults.standard.set(start, forKey: startPoolKey)
        if start { launchPoolApp() }
    }

    @objc private func toggleDockIcon(_ sender: Any?) {
        let show = !UserDefaults.standard.bool(forKey: showDockKey)
        UserDefaults.standard.set(show, forKey: showDockKey)
        app.setActivationPolicy(show ? .regular : .accessory)
    }

    @objc private func resetUsage(_ sender: Any?) {
        confirm("Reset usage totals?", action: "Reset totals", destructive: true, detail: "This clears request and token totals and starts a new Usage since date. Provider limits, accounts and recent requests are kept.") { [weak self] in
            guard let self, !self.actionInProgress else { return }
            self.actionInProgress = true
            self.runReadOnlyCommand("reset-usage") { [weak self] result in
                guard let self else { return }
                self.actionInProgress = false
                switch result {
                case .success(let raw):
                    self.usageView.render(raw)
                    self.setStatus("Usage totals reset", detail: "Counting starts now.")
                case .failure(let error):
                    self.setStatus("Usage totals not reset", detail: self.conciseError(error.localizedDescription, fallback: "Could not reset usage."), failed: true)
                }
            }
        }
    }

    @objc private func restoreAction(_ sender: Any?) {
        confirm("Restore the original configuration?", action: "Restore configuration", destructive: true, detail: "This restores the Claude configuration files saved before the first mode change.") { [weak self] in
            self?.run("restore", success: "Original configuration restored.")
        }
    }

    private func keyAction(_ provider: String, label: String) {
        guard !actionInProgress else { setStatus("Working", detail: "Please wait a moment."); return }
        let alert = NSAlert()
        alert.messageText = "Save a \(label) key"
        alert.informativeText = "The key applies to the API address in use. " + (["deepseek", "kimi"].contains(provider) ? "It is stored in config.json on this Mac. Only your user account can read the file." : "It is stored in the macOS Keychain.")
        let field = NSSecureTextField(frame: NSRect(x: 0, y: 0, width: 350, height: 24))
        alert.accessoryView = field
        field.placeholderString = "API key"
        field.setAccessibilityLabel("\(label) API key")
        alert.addButton(withTitle: "Save key")
        alert.addButton(withTitle: "Cancel")
        alert.window.initialFirstResponder = field
        alert.beginSheetModal(for: dialogWindow) { [weak self] response in
            guard response == .alertFirstButtonReturn else { return }
            let key = field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
            field.stringValue = ""
            guard !key.isEmpty else { return }
            guard let self, let process = self.configuredProcess("set-key") else { return }
            process.arguments?.append(provider)
            self.actionInProgress = true
            self.setStatus("Saving key", detail: "Updating the local configuration.")
            DispatchQueue.global(qos: .userInitiated).async {
                let input = Pipe(); process.standardInput = input
                do {
                    try process.run()
                    input.fileHandleForWriting.write(Data(key.utf8))
                    input.fileHandleForWriting.closeFile()
                    process.waitUntilExit()
                    let success = process.terminationStatus == 0
                    DispatchQueue.main.async {
                        self.actionInProgress = false
                        guard success else { self.setStatus("Could not save", detail: "The configuration could not be updated.", failed: true); return }
                        self.refreshDashboard(nil)
                        self.providerSettings.apis.load()
                    }
                } catch { DispatchQueue.main.async { self.actionInProgress = false; self.setStatus("Could not save", detail: error.localizedDescription, failed: true) } }
            }
        }
    }

}

if let index = CommandLine.arguments.firstIndex(of: "--export-icon"), index + 1 < CommandLine.arguments.count {
    do { try Design.exportIcon(to: CommandLine.arguments[index + 1]); exit(EXIT_SUCCESS) }
    catch { fputs("Could not write the icon: \(error.localizedDescription)\n", stderr); exit(EXIT_FAILURE) }
}

if CommandLine.arguments.contains("--enable-login") {
    do { try RouterLogin.setEnabled(true); exit(EXIT_SUCCESS) }
    catch { fputs("Could not register the login item: \(error.localizedDescription)\n", stderr); exit(EXIT_FAILURE) }
}

NSWindow.allowsAutomaticWindowTabbing = false
let application = NSApplication.shared
let delegate = RouterApp()
application.delegate = delegate
application.setActivationPolicy(UserDefaults.standard.bool(forKey: "RouterShowDockIcon") ? .regular : .accessory)
application.run()
