import Cocoa

final class RouterApp: NSObject, NSApplicationDelegate {
    private let app = NSApplication.shared
    private let statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    private var window: NSWindow!
    private let dashboardStatus = NSTextField(labelWithString: "")
    private let usageView = UsageOverview()
    private let refreshButton = NSButton(title: "Refresh", target: nil, action: nil)
    private let modelsButton = NSButton(title: "Models…", target: nil, action: nil)
    private let modelSettings = ModelSettings()
    private var desktopDirectories: [String] = []
    private let quitButton = NSButton(title: "Quit", target: nil, action: nil)
    private let modeControl = NSSegmentedControl(labels: ["Normal mode", "Router mode"], trackingMode: .selectOne, target: nil, action: nil)
    private let gatewayLabel = NSTextField(labelWithString: "Gateway: starting…")
    private var server: Process?
    private var currentMode = -1
    private var profileRead = 0
    private var actionInProgress = false {
        didSet {
            modeControl.isEnabled = !actionInProgress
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
        app.applicationIconImage = makeAppIcon()
        buildStatusMenu()
        if backgroundMode { refreshActiveService() }
        startServer()
        loadDesktopDirectories()
        if !backgroundMode { showWindow(nil) }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool {
        showWindow(nil)
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        if let server, server.isRunning { server.terminate() }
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
        guard let process = configuredProcess("serve") else { setStatus("Router not found", detail: "router.py is missing from the app bundle."); return }
        server = process
        process.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async { self?.gatewayLabel.stringValue = "Gateway: offline · Restart the app to start the router." }
        }
        do {
            try process.run()
            gatewayLabel.stringValue = "Gateway: checking…"
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { [weak self] in self?.refreshGatewayStatus() }
        } catch { gatewayLabel.stringValue = "Gateway: failed to start · \(error.localizedDescription)" }
    }

    private func refreshGatewayStatus() {
        runReadOnlyCommand("health-status") { [weak self] result in
            switch result {
            case .success(let address): self?.gatewayLabel.stringValue = "Gateway: running · \(address) · local connection"
            case .failure: self?.gatewayLabel.stringValue = "Gateway: offline · connection unavailable"
            }
        }
    }

    private func buildWindow() {
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 812, height: 630), styleMask: [.titled, .closable, .miniaturizable], backing: .buffered, defer: false)
        window.tabbingMode = .disallowed
        window.title = "Claude Multi Router"
        window.center()
        window.isReleasedWhenClosed = false
        let root = NSStackView()
        root.orientation = .vertical
        root.alignment = .leading
        root.spacing = 6
        root.edgeInsets = NSEdgeInsets(top: 17, left: 22, bottom: 14, right: 22)
        root.translatesAutoresizingMaskIntoConstraints = false

        let title = NSTextField(labelWithString: "Claude Multi Router")
        title.font = .systemFont(ofSize: 21, weight: .semibold)
        modeControl.target = self; modeControl.action = #selector(modeSelected(_:)); modeControl.controlSize = .large
        modeControl.segmentStyle = .rounded
        modeControl.setImage(NSImage(systemSymbolName: "person.crop.circle", accessibilityDescription: "Normal mode"), forSegment: 0)
        modeControl.setImage(NSImage(systemSymbolName: "point.3.connected.trianglepath.dotted", accessibilityDescription: "Router mode"), forSegment: 1)
        modeControl.segmentDistribution = .fillEqually
        modeControl.font = .systemFont(ofSize: 14, weight: .semibold)
        modeControl.isEnabled = false
        modeControl.selectedSegment = -1
        modeControl.setToolTip("Use Claude Desktop without the local gateway. The /router plugin works in this mode.", forSegment: 0)
        modeControl.setToolTip("Send all Claude Desktop requests through the local router", forSegment: 1)
        let gear = NSButton(title: "", target: self, action: #selector(settingsAction(_:)))
        gear.image = NSImage(systemSymbolName: "gearshape", accessibilityDescription: "Settings")
        gear.bezelStyle = .texturedRounded; gear.toolTip = "Settings"
        refreshButton.target = self; refreshButton.action = #selector(refreshDashboard(_:)); refreshButton.bezelStyle = .rounded
        modelsButton.target = self; modelsButton.action = #selector(modelsAction(_:)); modelsButton.bezelStyle = .rounded
        modelsButton.toolTip = "Choose which services and models appear in the list"
        let header = NSStackView(views: [title, NSView(), gatewayLabel, gear, modelsButton, refreshButton])
        header.orientation = .horizontal; header.alignment = .centerY; header.spacing = 8
        header.widthAnchor.constraint(equalToConstant: 768).isActive = true
        root.addArrangedSubview(header)
        modeControl.widthAnchor.constraint(equalToConstant: 768).isActive = true
        root.addArrangedSubview(modeControl)
        gatewayLabel.font = .systemFont(ofSize: 11)
        gatewayLabel.textColor = .secondaryLabelColor
        gatewayLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        let overview = NSView()
        overview.addSubview(usageView)
        usageView.onAccountAction = { [weak self] in self?.changeAccount($0) }
        usageView.translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            overview.widthAnchor.constraint(equalToConstant: 768), overview.heightAnchor.constraint(equalToConstant: 472),
            usageView.leadingAnchor.constraint(equalTo: overview.leadingAnchor), usageView.trailingAnchor.constraint(equalTo: overview.trailingAnchor),
            usageView.topAnchor.constraint(equalTo: overview.topAnchor), usageView.bottomAnchor.constraint(equalTo: overview.bottomAnchor)
        ])
        root.addArrangedSubview(overview)
        let footer = NSStackView()
        footer.orientation = .horizontal; footer.alignment = .centerY; footer.spacing = 8
        dashboardStatus.font = .systemFont(ofSize: 11); dashboardStatus.textColor = .secondaryLabelColor
        dashboardStatus.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        quitButton.target = self; quitButton.action = #selector(quit(_:)); quitButton.bezelStyle = .rounded
        footer.addArrangedSubview(dashboardStatus); footer.addArrangedSubview(NSView()); footer.addArrangedSubview(quitButton)
        footer.widthAnchor.constraint(equalToConstant: 768).isActive = true
        root.addArrangedSubview(footer)
        window.contentView = NSView()
        window.contentView?.addSubview(root)
        NSLayoutConstraint.activate([
            root.leadingAnchor.constraint(equalTo: window.contentView!.leadingAnchor),
            root.trailingAnchor.constraint(equalTo: window.contentView!.trailingAnchor),
            root.topAnchor.constraint(equalTo: window.contentView!.topAnchor),
            root.bottomAnchor.constraint(lessThanOrEqualTo: window.contentView!.bottomAnchor)
        ])
        window.contentMinSize = NSSize(width: 812, height: 630)
    }

    private func symbol(_ name: String, color: NSColor) -> NSImageView {
        let view = NSImageView()
        view.image = NSImage(systemSymbolName: name, accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 15, weight: .semibold))
        view.contentTintColor = color
        view.translatesAutoresizingMaskIntoConstraints = false
        view.widthAnchor.constraint(equalToConstant: 20).isActive = true
        return view
    }

    private func buildStatusMenu() {
        statusItem.length = 18
        if let image = NSImage(systemSymbolName: "arrow.triangle.2.circlepath", accessibilityDescription: nil) {
            image.isTemplate = true
            image.size = NSSize(width: 12, height: 12)
            statusItem.button?.image = image
        }
        statusItem.button?.title = ""
        statusItem.button?.toolTip = "Active profile: checking…"
        statusItem.button?.target = self
        statusItem.button?.action = #selector(statusIconClicked(_:))
        statusItem.button?.sendAction(on: [.leftMouseUp, .rightMouseUp])
    }

    private func buildApplicationMenu() {
        let main = NSMenu()
        let appMenuItem = NSMenuItem()
        main.addItem(appMenuItem)
        let appMenu = NSMenu()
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

    private func makeAppIcon() -> NSImage {
        let image = NSImage(size: NSSize(width: 128, height: 128))
        image.lockFocus()
        let bounds = NSRect(x: 8, y: 8, width: 112, height: 112)
        let shape = NSBezierPath(roundedRect: bounds, xRadius: 25, yRadius: 25)
        NSColor(calibratedRed: 0.12, green: 0.32, blue: 0.58, alpha: 1).setFill(); shape.fill()
        let ring = NSBezierPath(ovalIn: NSRect(x: 29, y: 29, width: 70, height: 70))
        ring.lineWidth = 9
        NSColor.white.setStroke(); ring.stroke()
        let dot = NSBezierPath(ovalIn: NSRect(x: 53, y: 53, width: 22, height: 22))
        NSColor(calibratedRed: 0.48, green: 0.82, blue: 0.98, alpha: 1).setFill(); dot.fill()
        image.unlockFocus()
        return image
    }

    @objc private func showWindow(_ sender: Any?) {
        refreshActiveService()
        app.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
        loadStats()
        refreshLimits()
        startStatsTimer()
    }
    @objc private func quit(_ sender: Any?) { app.terminate(nil) }

    @objc private func statusIconClicked(_ sender: Any?) {
        if NSApp.currentEvent?.type == .rightMouseUp {
            let menu = NSMenu(); menu.addItem(withTitle: "Quit", action: #selector(quit(_:)), keyEquivalent: "q").target = self
            menu.popUp(positioning: nil, at: NSEvent.mouseLocation, in: nil)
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

    @objc private func modeSelected(_ sender: NSSegmentedControl) {
        let selection = sender.selectedSegment
        sender.selectedSegment = currentMode
        guard !actionInProgress, selection >= 0, selection != currentMode else { return }
        let normal = selection == 0
        let proceed: () -> Void = { [weak self] in
            self?.run(normal ? "pro" : "all", success: normal ? "Normal mode is active." : "Router mode is active. Choose a model in Claude Desktop.")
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
            self.modeControl.selectedSegment = self.currentMode
            self.modeControl.isEnabled = !self.actionInProgress
            self.statusItem.button?.toolTip = "Active profile: \(service)"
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
