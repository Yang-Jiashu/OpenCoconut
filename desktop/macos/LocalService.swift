import Foundation

@MainActor
final class LocalService {
    private let process = Process()
    private var stopped = false

    static func project(near application: URL) -> URL? {
        let parent = application.deletingLastPathComponent()
        // Avoid launching an unrelated run.py on the Desktop.
        let markers = ["run.py", "backend/server.py", "frontend/index.html", "desktop/macos/Info.plist"]
        return [parent, parent.appendingPathComponent("OpenCoconut")].first { folder in
            markers.allSatisfy { FileManager.default.isReadableFile(atPath: folder.appendingPathComponent($0).path) }
        }
    }

    // Only the server's own complete readiness line can identify the origin.
    static func endpoint(_ line: String) -> URL? {
        guard let port = UInt16(line.split(separator: ":").last ?? ""), port > 0,
              line == "http://127.0.0.1:\(port)" else { return nil }
        return URL(string: line)
    }

    func start(in project: URL, onLine: @escaping (String) -> Void,
               onExit: @escaping () -> Void) throws {
        let bin = ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"]
        let python = bin.map { $0 + "/python3" }.first { FileManager.default.isExecutableFile(atPath: $0) }
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = (bin + [env["PATH"] ?? "/bin:/usr/sbin:/sbin"]).joined(separator: ":")
        process.environment = env
        process.executableURL = URL(fileURLWithPath: python ?? "/usr/bin/python3")
        process.arguments = ["-X", "utf8", "-u", "run.py", "--no-browser"]
        process.currentDirectoryURL = project
        process.standardInput = FileHandle.nullDevice
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe
        try process.run()

        // Drain output for the full lifetime of the server, including build logs.
        Task {
            do {
                for try await line in pipe.fileHandleForReading.bytes.lines {
                    if !stopped { onLine(line) }
                }
            } catch { /* Report a closed service through the same UI. */ }
            if !stopped { onExit() }
        }
    }

    func stop() {
        stopped = true
        guard process.isRunning else { return }
        let pid = process.processIdentifier
        // Include compiler children only when this child leads its own group.
        if pid > 1 && getpgid(pid) == pid {
            kill(-pid, SIGTERM)
        } else {
            process.terminate()
        }
        for _ in 0..<20 where process.isRunning { usleep(10_000) }
        if process.isRunning { kill(pid, SIGKILL) }
    }
}
