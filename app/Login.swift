import Foundation

enum RouterLogin {
    private static let managedKey = "RouterLoginManagedBy"
    private static let managedValue = "io.github.claude-multi-router.desktop"

    private static var agentURL: URL {
        FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library", isDirectory: true)
            .appendingPathComponent("LaunchAgents", isDirectory: true)
            .appendingPathComponent("io.github.claude-multi-router.desktop.login.plist")
    }

    private static var bundlePath: String {
        Bundle.main.bundleURL.standardizedFileURL.path
    }

    static var enabled: Bool {
        guard let dictionary = readAgent() else { return false }
        return ownsAgent(dictionary)
            && dictionary["ProgramArguments"] as? [String] == ["/usr/bin/open", "-g", "-a", bundlePath, "--args", "--background"]
            && dictionary["RunAtLoad"] as? Bool == true
    }

    static func setEnabled(_ enabled: Bool) throws {
        let fm = FileManager.default
        let directory = agentURL.deletingLastPathComponent()
        let domain = "gui/\(getuid())"

        if enabled {
            try fm.createDirectory(at: directory, withIntermediateDirectories: true)
            if fm.fileExists(atPath: agentURL.path) {
                guard readAgent().map(ownsAgent) == true else {
                    throw RouterLoginError.foreignAgent(agentURL.path)
                }
            }
            let plist: [String: Any] = [
                managedKey: managedValue,
                "Label": "io.github.claude-multi-router.desktop.login",
                "ProgramArguments": ["/usr/bin/open", "-g", "-a", bundlePath, "--args", "--background"],
                "RunAtLoad": true
            ]
            let data = try PropertyListSerialization.data(fromPropertyList: plist, format: .xml, options: 0)
            try data.write(to: agentURL, options: .atomic)
            if !launchAgentIsLoaded(domain: domain) {
                try runLaunchctl(["bootstrap", domain, agentURL.path])
            }
        } else {
            guard fm.fileExists(atPath: agentURL.path) else { return }
            guard readAgent().map(ownsAgent) == true else {
                throw RouterLoginError.foreignAgent(agentURL.path)
            }
            if launchAgentIsLoaded(domain: domain) {
                try runLaunchctl(["bootout", domain + "/io.github.claude-multi-router.desktop.login"])
            }
            try fm.removeItem(at: agentURL)
        }
    }

    private static func readAgent() -> [String: Any]? {
        guard let data = try? Data(contentsOf: agentURL),
              let plist = try? PropertyListSerialization.propertyList(from: data, format: nil) else { return nil }
        return plist as? [String: Any]
    }

    private static func ownsAgent(_ dictionary: [String: Any]) -> Bool {
        dictionary[managedKey] as? String == managedValue
            && dictionary["Label"] as? String == "io.github.claude-multi-router.desktop.login"
    }

    private static func launchAgentIsLoaded(domain: String) -> Bool {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/bin/launchctl")
        process.arguments = ["print", domain + "/io.github.claude-multi-router.desktop.login"]
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        do {
            try process.run()
            process.waitUntilExit()
            return process.terminationStatus == 0
        } catch {
            return false
        }
    }

    private static func runLaunchctl(_ arguments: [String]) throws {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/bin/launchctl")
        process.arguments = arguments
        try process.run()
        process.waitUntilExit()
        guard process.terminationStatus == 0 else {
            throw RouterLoginError.launchctlFailed(arguments, process.terminationStatus)
        }
    }
}

private enum RouterLoginError: LocalizedError {
    case foreignAgent(String)
    case launchctlFailed([String], Int32)

    var errorDescription: String? {
        switch self {
        case .foreignAgent(let path):
            return "Refusing to replace an unmanaged LaunchAgent at \(path)."
        case .launchctlFailed(let arguments, let status):
            return "launchctl \(arguments.joined(separator: " ")) failed with status \(status)."
        }
    }
}
