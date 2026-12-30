import Cocoa

final class RouterApp: NSObject, NSApplicationDelegate {
    private let app = NSApplication.shared
    private let statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    private var window: NSWindow!
    private let dashboardStatus = NSTextField(labelWithString: "")
    private let usageView = UsageOverview()
    private let refreshButton = NSButton(title: "Refresh", target: nil, action: nil)
    private let modelsButton = NSButton(title: "Select models", target: nil, action: nil)
    private let modelSettings = ModelSettings()
    private let ollamaSettings = OllamaSettings()
    private var desktopDirectories: [String] = []
    private let quitButton = NSButton(title: "Quit Router", target: nil, action: nil)
    private let closeButton = NSButton(title: "Close", target: nil, action: nil)
    private let modeSwitch = NSSwitch()
    private let pluginLabel = Design.label("Plugin mode", size: 12)
    private let thirdPartyLabel = Design.label("Third-party mode", size: 12)
    private let gatewayDot = StatusDot()
    private let routerToggleButton = NSButton(title: "Start Router", target: nil, action: nil)
    private var quitRequested = false
    private var applicationTerminating = false
    private var routerTransitionInProgress = false
    private let gatewayLabel = NSTextField(labelWithString: "Router is starting")
    private var server: Process?
    private var currentMode = -1
    private var profileRead = 0
    private var actionInProgress = false {
        didSet {
            modeSwitch.isEnabled = !actionInProgress && currentMode >= 0
            refreshButton.isEnabled = !actionInProgress
            modelsButton.isEnabled = !actionInProgress
        }
    }
    private var statsTimer: Timer?
    private var statsLoadInProgress = false
    private var limitsLoadInProgress = false
    private var limitsLoaded = Date.distantPast
    private let backgroundMode = CommandLine.arguments.contains("--background")
    private let showDockKey = "RouterShowDockIcon"

    func applicationDidFinishLaunching(_ notification: Notification) {
        app.setActivationPolicy(UserDefaults.standard.bool(forKey: showDockKey) ? .regular : .accessory)
        buildWindow()
        buildApplicationMenu()
        app.applicationIconImage = Design.appIcon(256)
        buildStatusMenu()
        if backgroundMode { refreshActiveService() }
        startServer()
        launchOllama()
        loadDesktopDirectories()
        if !backgroundMode { showWindow(nil) }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool {
        showWindow(nil)
        return true
    }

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
        routerTransitionInProgress = true
        updateRouterToggle()
        guard let process = configuredProcess("serve") else {
            routerTransitionInProgress = false
            showGateway("Router not found: router.py is missing from the app bundle.", .systemRed)
            updateRouterToggle()
            return
        }
        server = process
        process.terminationHandler = { [weak self, weak process] _ in
            DispatchQueue.main.async {
                guard let self, let process, !self.applicationTerminating, self.server === process else { return }
                self.server = nil
                self.routerTransitionInProgress = false
                self.showGateway("Router stopped.", .secondaryLabelColor)
                self.updateRouterToggle()
            }
        }
        do {
            try process.run()
            showGateway("Router is starting", .systemOrange)
            routerTransitionInProgress = false
            updateRouterToggle()
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { [weak self] in self?.refreshGatewayStatus() }
        } catch {
            server = nil
            routerTransitionInProgress = false
            showGateway("Router did not start: \(error.localizedDescription)", .systemRed)
            updateRouterToggle()
        }
    }

    @objc private func toggleRouter(_ sender: Any?) {
        guard !routerTransitionInProgress else { return }
        guard let server, server.isRunning else {
            startServer()
            return
        }
        routerTransitionInProgress = true
        updateRouterToggle()
        showGateway("Router is stopping", .systemOrange)
        server.terminate()
    }

    private func updateRouterToggle() {
        let isRunning = server?.isRunning == true
        routerToggleButton.title = isRunning ? "Stop Router" : "Start Router"
        routerToggleButton.isEnabled = !routerTransitionInProgress
    }

    private func refreshGatewayStatus() {
        guard server?.isRunning == true else { return }
        runReadOnlyCommand("health-status") { [weak self] result in
            guard let self, self.server?.isRunning == true else { return }
            switch result {
            case .success(let address): self.showGateway("Router is running on \(address)", .systemGreen)
            case .failure: self.showGateway("Router is not reachable", .systemRed)
            }
            self.updateRouterToggle()
        }
    }

    private func showGateway(_ text: String, _ color: NSColor) {
        gatewayLabel.stringValue = text
        gatewayDot.color = color
    }

    private func showMode() {
        modeSwitch.state = currentMode == 1 ? .on : .off
        modeSwitch.isEnabled = !actionInProgress && currentMode >= 0
        pluginLabel.textColor = currentMode == 0 ? .labelColor : .secondaryLabelColor
        thirdPartyLabel.textColor = currentMode == 1 ? .labelColor : .secondaryLabelColor
        pluginLabel.font = .systemFont(ofSize: 12, weight: currentMode == 0 ? .semibold : .regular)
        thirdPartyLabel.font = .systemFont(ofSize: 12, weight: currentMode == 1 ? .semibold : .regular)
    }

    private func buildWindow() {
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 812, height: 630), styleMask: [.titled, .closable, .miniaturizable], backing: .buffered, defer: false)
        window.tabbingMode = .disallowed
        window.title = "Claude Multi Router"
        window.isReleasedWhenClosed = false
        let title = Design.label("Claude Multi Router", size: 19, weight: .semibold)
        gatewayLabel.font = .systemFont(ofSize: 11)
        gatewayLabel.textColor = .secondaryLabelColor
        gatewayLabel.lineBreakMode = .byTruncatingTail
        gatewayLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        routerToggleButton.controlSize = .small
        routerToggleButton.target = self
        routerToggleButton.action = #selector(toggleRouter(_:))
        routerToggleButton.toolTip = "Start or stop the Router without quitting the app"
        updateRouterToggle()
        let gateway = NSStackView(views: [gatewayDot, gatewayLabel, routerToggleButton])
        gateway.spacing = 8
        let identity = NSStackView(views: [title, gateway])
        identity.orientation = .vertical
        identity.alignment = .leading
        identity.spacing = 3
        modeSwitch.controlSize = .mini
        modeSwitch.target = self
        modeSwitch.action = #selector(modeSelected(_:))
        modeSwitch.setAccessibilityLabel("Third-party mode")
        pluginLabel.toolTip = "Claude Desktop keeps your usual profile, projects and chats. You choose other models with /router in Claude Code."
        thirdPartyLabel.toolTip = "Claude Desktop switches to its third-party version with a separate profile. All its requests go through the Router."
        modeSwitch.toolTip = "Switch Claude Desktop between Plugin mode and Third-party mode"
        let mode = NSStackView(views: [pluginLabel, modeSwitch, thirdPartyLabel])
        mode.spacing = 8
        showMode()
        let gear = NSButton(title: "", target: self, action: #selector(settingsAction(_:)))
        gear.image = NSImage(systemSymbolName: "gearshape", accessibilityDescription: "Settings")?.withSymbolConfiguration(.init(pointSize: 15, weight: .regular))
        gear.isBordered = false
        gear.contentTintColor = .secondaryLabelColor
        gear.toolTip = "Settings"
        gear.widthAnchor.constraint(equalToConstant: 28).isActive = true
        gear.heightAnchor.constraint(equalToConstant: 28).isActive = true
        let header = NSStackView(views: [identity, NSView(), mode, gear])
        header.alignment = .centerY
        header.setCustomSpacing(16, after: mode)

        usageView.onAccountAction = { [weak self] in self?.changeAccount($0) }

        for (button, action) in [(modelsButton, #selector(modelsAction(_:))), (refreshButton, #selector(refreshDashboard(_:))), (quitButton, #selector(quit(_:))), (closeButton, #selector(closeWindow(_:)))] {
            button.target = self
            button.action = action
            button.bezelStyle = .rounded
            button.setContentCompressionResistancePriority(.required, for: .horizontal)
        }
        modelsButton.toolTip = "Choose which services and models appear in the list"
        refreshButton.toolTip = "Load usage, limits and models again"
        quitButton.toolTip = "Stops the Router"
        closeButton.toolTip = "Closes this window. The Router keeps running in the menu bar."
        closeButton.keyEquivalent = "\r"
        dashboardStatus.font = .systemFont(ofSize: 11)
        dashboardStatus.textColor = .secondaryLabelColor
        dashboardStatus.lineBreakMode = .byTruncatingTail
        dashboardStatus.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        let footer = NSStackView(views: [modelsButton, refreshButton, dashboardStatus, NSView(), quitButton, closeButton])
        footer.alignment = .centerY
        footer.setCustomSpacing(12, after: refreshButton)

        let root = NSStackView(views: [header, usageView, footer])
        root.orientation = .vertical
        root.alignment = .leading
        root.spacing = 16
        root.edgeInsets = NSEdgeInsets(top: 16, left: Design.margin, bottom: 18, right: Design.margin)
        root.translatesAutoresizingMaskIntoConstraints = false
        let content = NSView()
        content.addSubview(root)
        window.contentView = content
        NSLayoutConstraint.activate([
            root.leadingAnchor.constraint(equalTo: content.leadingAnchor), root.trailingAnchor.constraint(equalTo: content.trailingAnchor),
            root.topAnchor.constraint(equalTo: content.topAnchor), root.bottomAnchor.constraint(equalTo: content.bottomAnchor),
            header.widthAnchor.constraint(equalToConstant: Design.width), footer.widthAnchor.constraint(equalToConstant: Design.width),
            usageView.widthAnchor.constraint(equalToConstant: Design.width), usageView.heightAnchor.constraint(equalToConstant: UsageOverview.height)
        ])
        window.setContentSize(content.fittingSize)
        window.center()
    }

    private func buildStatusMenu() {
        statusItem.length = 24
        statusItem.button?.image = Design.statusIcon()
        statusItem.button?.title = ""
        statusItem.button?.toolTip = "Claude Multi Router"
        statusItem.button?.target = self
        statusItem.button?.action = #selector(statusIconClicked(_:))
        statusItem.button?.sendAction(on: [.leftMouseUp, .rightMouseUp])
    }

    private func buildApplicationMenu() {
        let main = NSMenu()
        let appMenuItem = NSMenuItem()
        main.addItem(appMenuItem)
        let appMenu = NSMenu()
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

    @objc private func showWindow(_ sender: Any?) {
        refreshActiveService()
        app.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
        loadStats()
        refreshLimits()
        startStatsTimer()
    }

    @objc private func closeWindow(_ sender: Any?) { window.performClose(nil) }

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
        let alert = NSAlert()
        alert.messageText = active > 0 ? "A model is still working. Quit anyway?" : "Quit Claude Multi Router?"
        var lines = [active > 0 ? (active == 1 ? "1 request is running. Quitting cuts off its answer." : "\(active) requests are running. Quitting cuts off their answers.") : "Chats that use the Router stop working until you open the app again."]
        if !models.isEmpty { lines.append("Ollama stops too and unloads \(models.joined(separator: " and ")). If it is writing an answer, that answer is cut off.") }
        lines.append("To hide the window and keep the Router running, choose Close.")
        alert.informativeText = lines.joined(separator: "\n\n")
        alert.alertStyle = active > 0 ? .warning : .informational
        alert.addButton(withTitle: "Cancel")
        alert.addButton(withTitle: "Quit Router").hasDestructiveAction = true
        let finish: (NSApplication.ModalResponse) -> Void = { [weak self] response in
            self?.quitRequested = false
            if response == .alertSecondButtonReturn { self?.app.terminate(nil) }
        }
        if window.isVisible, window.attachedSheet == nil { alert.beginSheetModal(for: window, completionHandler: finish) }
        else { app.activate(ignoringOtherApps: true); finish(alert.runModal()) }
    }

    @objc private func statusIconClicked(_ sender: Any?) {
        if NSApp.currentEvent?.type == .rightMouseUp {
            let menu = NSMenu(); menu.addItem(withTitle: "Quit Router…", action: #selector(quit(_:)), keyEquivalent: "q").target = self
            menu.popUp(positioning: nil, at: NSEvent.mouseLocation, in: nil)
        } else if window.isVisible, window.attachedSheet == nil, window.occlusionState.contains(.visible) {
            closeWindow(sender)
        } else { showWindow(sender) }
    }

    private func loadStats() {
        guard !statsLoadInProgress else { return }
        statsLoadInProgress = true
        runReadOnlyCommand("stats") { [weak self] result in
            self?.statsLoadInProgress = false
            switch result {
            case .success(let raw): self?.usageView.render(raw)
            case .failure: break
            }
        }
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
            runAccount(["account-select", action.provider, action.account], status: "Switching account…", detail: "", success: "\(service) now uses \(action.title).")
        case .add:
            confirm("Add a \(service) account", detail: "Your browser opens the sign-in page. Choose the account or workspace you want the Router to use. Your current login stays as it is.") { [weak self] in
                self?.runAccount(["account-add", action.provider], status: "Waiting for sign-in…", detail: "Finish it in your browser.", success: "The new \(service) account is active.")
            }
        case .remove:
            confirm("Remove \(action.title)?", detail: "This signs the Router out of this account and deletes its local login. You can add it again later.") { [weak self] in
                self?.runAccount(["account-remove", action.provider, action.account], status: "Removing account…", detail: "", success: "Account removed.")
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
                self.setStatus("Account not changed", detail: self.conciseError(error.localizedDescription, fallback: "Unknown error"))
            }
        }
    }

    private func startStatsTimer() {
        guard statsTimer == nil else { return }
        statsTimer = Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [weak self] _ in
            guard let self, self.window.isVisible, !self.actionInProgress else { return }
            self.loadStats()
            self.refreshLimits()
            self.refreshGatewayStatus()
        }
    }

    @objc private func refreshDashboard(_ sender: Any?) {
        guard !actionInProgress else { setStatus("Working", detail: "Please wait a moment."); return }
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
                let errors = [statsError, catalogError].compactMap { $0 }
                if errors.isEmpty {
                    self.refreshActiveService()
                    self.setStatus("Refreshed", detail: "Statistics and model catalog loaded.")
                } else {
                    self.setStatus("Partly refreshed", detail: errors.joined(separator: " · "))
                }
            }
        }
    }

    @objc private func modeSelected(_ sender: NSSwitch) {
        let selection = sender.state == .on ? 1 : 0
        showMode()
        guard !actionInProgress, selection >= 0, selection != currentMode else { return }
        let plugin = selection == 0
        let proceed: () -> Void = { [weak self] in
            self?.run(plugin ? "pro" : "all", success: plugin ? "Plugin mode is active." : "Third-party mode is active. Choose a model in Claude Desktop.")
        }
        if claudeDesktopIsRunning {
            confirm("Claude Desktop is running", detail: "The change takes effect after you restart Claude Desktop. Switch now?", then: proceed)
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

    private func confirm(_ title: String, detail: String, then action: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = detail
        alert.addButton(withTitle: "Cancel")
        alert.addButton(withTitle: "Continue")
        alert.beginSheetModal(for: window) { response in if response == .alertSecondButtonReturn { action() } }
    }

    private func run(_ mode: String, extra: String? = nil, success: String) {
        guard !actionInProgress else { return }
        actionInProgress = true
        setStatus("Working…", detail: "Updating the profile.")
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self else { return }
            guard let process = self.configuredProcess(mode) else {
                DispatchQueue.main.async { self.actionInProgress = false; self.setStatus("Action failed", detail: "router.py is missing from the app bundle.") }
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
                    if process.terminationStatus == 0 { self.setStatus("Done", detail: success) }
                    else { self.setStatus("Action failed", detail: self.conciseError(String(decoding: output, as: UTF8.self), fallback: "Exit code \(process.terminationStatus)")) }
                }
            } catch { DispatchQueue.main.async { self.actionInProgress = false; self.setStatus("Could not start", detail: error.localizedDescription) } }
        }
    }

    private func setStatus(_ status: String, detail: String) {
        dashboardStatus.stringValue = detail.isEmpty ? status : "\(status) · \(detail)"
    }

    private func conciseError(_ output: String, fallback: String) -> String {
        let lines = output.split(whereSeparator: \.isNewline).map(String.init)
        let message = lines.first(where: { $0.hasPrefix("Traceback") }) == nil ? lines.joined(separator: " ") : (lines.last ?? "")
        var trimmed = message.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.hasPrefix("ValueError: ") { trimmed.removeFirst("ValueError: ".count) }
        guard !trimmed.isEmpty else { return fallback }
        return trimmed.count > 240 ? String(trimmed.prefix(237)) + "…" : trimmed
    }

    private func refreshActiveService() {
        profileRead += 1
        let request = profileRead
        runReadOnlyCommand("active-service") { [weak self] result in
            guard let self, request == self.profileRead else { return }
            let service = (try? result.get()) ?? "Unknown"
            self.currentMode = service == "Claude Desktop" ? 0 : (service == "All models" ? 1 : -1)
            self.showMode()
            self.statusItem.button?.toolTip = self.currentMode == 0 ? "Claude Multi Router: Plugin mode" : self.currentMode == 1 ? "Claude Multi Router: Third-party mode" : "Claude Multi Router"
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
        setStatus("Loading models…", detail: "")
        runReadOnlyCommand("model-options") { [weak self] result in
            guard let self else { return }
            self.actionInProgress = false
            switch result {
            case .success(let raw):
                self.setStatus("", detail: "")
                if !self.modelSettings.show(raw, in: self.window, save: { [weak self] in self?.saveModels($0) }) {
                    self.setStatus("Could not load models", detail: "The router returned an invalid list.")
                }
            case .failure(let error):
                self.setStatus("Could not load models", detail: self.conciseError(error.localizedDescription, fallback: "Unknown error"))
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
        ollamaSettings.show(in: window) { [weak self] arguments, completion in
            self?.runReadOnlyCommand("ollama", arguments: arguments) { result in
                completion(result.mapError { NSError(domain: "Router", code: 1, userInfo: [NSLocalizedDescriptionKey: self?.conciseError($0.localizedDescription, fallback: "Ollama command failed.") ?? $0.localizedDescription]) })
            }
        }
    }

    @objc private func installPluginAction(_ sender: Any?) {
        confirm("Install the Claude Code plugin", detail: "This adds the /router command to your Claude Code profile or updates it. Restart open sessions or run /reload-plugins afterwards.") { [weak self] in
            self?.run("install-plugin", success: "Plugin installed. Run /reload-plugins in open sessions.")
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

    @objc private func settingsAction(_ sender: NSButton) {
        let menu = NSMenu()
        let login = NSMenuItem(title: RouterLogin.enabled ? "Start at login ✓" : "Start at login", action: #selector(toggleLogin(_:)), keyEquivalent: "")
        login.target = self; menu.addItem(login)
        let dockVisible = UserDefaults.standard.bool(forKey: showDockKey)
        let dock = NSMenuItem(title: dockVisible ? "Show Dock icon ✓" : "Show Dock icon", action: #selector(toggleDockIcon(_:)), keyEquivalent: "")
        dock.target = self; menu.addItem(dock)
        menu.addItem(.separator())
        let key = NSMenuItem(title: "Save DeepSeek key…", action: #selector(keyAction(_:)), keyEquivalent: "")
        key.target = self; menu.addItem(key)
        let local = NSMenuItem(title: "Local models (Ollama)…", action: #selector(ollamaAction(_:)), keyEquivalent: "")
        local.target = self; menu.addItem(local)
        let plugin = NSMenuItem(title: "Install Claude Code plugin…", action: #selector(installPluginAction(_:)), keyEquivalent: "")
        plugin.target = self; menu.addItem(plugin)
        let restore = NSMenuItem(title: "Restore original configuration…", action: #selector(restoreAction(_:)), keyEquivalent: "")
        restore.target = self; menu.addItem(restore)
        menu.popUp(positioning: nil, at: NSPoint(x: 0, y: sender.bounds.height), in: sender)
    }

    @objc private func toggleLogin(_ sender: Any?) {
        do { try RouterLogin.setEnabled(!RouterLogin.enabled) }
        catch { setStatus("Could not change the login setting", detail: error.localizedDescription) }
    }

    @objc private func toggleDockIcon(_ sender: Any?) {
        let show = !UserDefaults.standard.bool(forKey: showDockKey)
        UserDefaults.standard.set(show, forKey: showDockKey)
        app.setActivationPolicy(show ? .regular : .accessory)
    }

    @objc private func restoreAction(_ sender: Any?) {
        confirm("Restore original configuration", detail: "This restores the Claude configuration files saved before the first mode change.") { [weak self] in
            self?.run("restore", success: "Original configuration restored.")
        }
    }

    @objc private func keyAction(_ sender: Any?) {
        guard !actionInProgress else { setStatus("Working", detail: "Please wait a moment."); return }
        let alert = NSAlert()
        alert.messageText = "Save DeepSeek key locally"
        alert.informativeText = "The key is stored in config.json on this Mac. Only your user account can read the file."
        let field = NSSecureTextField(frame: NSRect(x: 0, y: 0, width: 350, height: 24))
        alert.accessoryView = field
        alert.addButton(withTitle: "Save")
        alert.addButton(withTitle: "Cancel")
        alert.beginSheetModal(for: window) { [weak self] response in
            guard response == .alertFirstButtonReturn else { return }
            let key = field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
            field.stringValue = ""
            guard !key.isEmpty else { return }
            guard let self, let process = self.configuredProcess("set-key") else { return }
            self.actionInProgress = true
            self.setStatus("Saving key…", detail: "Updating the local configuration.")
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
                        self.setStatus(success ? "Key saved" : "Could not save", detail: success ? "The key is stored in the local config.json." : "The configuration could not be updated.")
                    }
                } catch { DispatchQueue.main.async { self.actionInProgress = false; self.setStatus("Could not save", detail: error.localizedDescription) } }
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
