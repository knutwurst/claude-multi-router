import AppKit

/// The CodexPool menu bar app. The codex-pool command lives inside its bundle.
enum PoolApp {
    static let identifier = "de.knutwurst.codexpool"

    static var isRunning: Bool {
        NSRunningApplication.runningApplications(withBundleIdentifier: identifier).contains { !$0.isTerminated }
    }

    /// Follows the command's symlink to the app around it. A standalone command or another app returns nil.
    static func bundle(containing binary: String) -> URL? {
        var url = URL(fileURLWithPath: binary).resolvingSymlinksInPath()
        while url.path != "/" {
            if url.pathExtension == "app" { return Bundle(url: url)?.bundleIdentifier == identifier ? url : nil }
            url.deleteLastPathComponent()
        }
        return nil
    }
}
