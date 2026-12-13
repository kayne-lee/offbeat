import Foundation

public enum OffbeatCLIError: LocalizedError, Sendable {
    case executableNotFound
    case launchFailed(String)
    case commandFailed(code: String?, message: String)
    case decodingFailed(String)

    public var errorDescription: String? {
        switch self {
        case .executableNotFound:
            return "Could not find `offbeat` CLI. Install it with `uv tool install offbeat` or set its path in Settings."
        case .launchFailed(let msg):
            return "Failed to launch offbeat CLI: \(msg)"
        case .commandFailed(_, let msg):
            return msg
        case .decodingFailed(let msg):
            return "Could not parse offbeat CLI output: \(msg)"
        }
    }
}

public struct CLIInvocation: Equatable, Sendable {
    public let executablePath: String
    public let prefixArgs: [String]
    public let workingDirectory: String?

    public init(executablePath: String, prefixArgs: [String] = [], workingDirectory: String? = nil) {
        self.executablePath = executablePath
        self.prefixArgs = prefixArgs
        self.workingDirectory = workingDirectory
    }
}

/// Thin bridge over the local `offbeat` CLI via `Foundation.Process`.
/// Keeps all scoring, SQLite access, and BLE ACK ordering in the single Python source of truth.
public final class OffbeatCLI: Sendable {
    public let executableOverride: String?
    public let databasePathOverride: String?

    public init(executableOverride: String? = nil, databasePathOverride: String? = nil) {
        self.executableOverride = executableOverride?.trimmingCharacters(in: .whitespacesAndNewlines)
        self.databasePathOverride = databasePathOverride?.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    public static func defaultDatabasePath() -> String {
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        return "\(home)/Library/Application Support/offbeat/offbeat.db"
    }

    public func resolveInvocation() -> CLIInvocation? {
        let fm = FileManager.default

        if let override = executableOverride, !override.isEmpty {
            let expanded = (override as NSString).expandingTildeInPath
            if fm.isExecutableFile(atPath: expanded) {
                return CLIInvocation(executablePath: expanded)
            }
            return nil
        }

        let home = fm.homeDirectoryForCurrentUser.path
        let directCandidates = [
            "\(home)/.local/bin/offbeat",
            "/opt/homebrew/bin/offbeat",
            "/usr/local/bin/offbeat",
            "\(home)/.cargo/bin/offbeat"
        ]
        for path in directCandidates where fm.isExecutableFile(atPath: path) {
            return CLIInvocation(executablePath: path)
        }

        // Check PATH for `offbeat`
        if let fromPath = findInPATH("offbeat") {
            return CLIInvocation(executablePath: fromPath)
        }

        // Fallback to `uv run offbeat` if running from a repo checkout or `uvx offbeat`
        let uvCandidates = [
            "\(home)/.local/bin/uv",
            "/opt/homebrew/bin/uv",
            "/usr/local/bin/uv",
            "\(home)/.cargo/bin/uv"
        ]
        let uvPath = uvCandidates.first(where: { fm.isExecutableFile(atPath: $0) }) ?? findInPATH("uv")
        if let uvPath {
            if let repoDir = findLocalRepoRoot() {
                return CLIInvocation(executablePath: uvPath, prefixArgs: ["run", "--directory", repoDir, "offbeat"])
            }
            return CLIInvocation(executablePath: uvPath, prefixArgs: ["tool", "run", "offbeat"])
        }

        return nil
    }

    public func fetchStatus(offline: Bool = true) async throws -> StatusDocument {
        var args = ["status", "--json"]
        if offline { args.append("--offline") }
        let data = try await run(args: args)
        let doc = try decode(StatusDocument.self, from: data)
        if !doc.ok, let err = doc.error, doc.database == nil {
            throw OffbeatCLIError.commandFailed(code: err.code, message: err.message)
        }
        return doc
    }

    public func fetchReport(days: Int = 90) async throws -> ReportDocument {
        let data = try await run(args: ["report", "--json", "--days", String(days)])
        let doc = try decode(ReportDocument.self, from: data)
        if !doc.ok, let err = doc.error {
            throw OffbeatCLIError.commandFailed(code: err.code, message: err.message)
        }
        return doc
    }

    public func fetchLife(days: Int = 90) async throws -> LifeOverview {
        let data = try await run(args: ["life", "--json", "--days", String(days)])
        return try decode(LifeOverview.self, from: data)
    }

    public func syncStrap(maxMinutes: Int = 15) async throws -> SyncDocument {
        let data = try await run(args: ["sync", "--json", "--max-minutes", String(maxMinutes)])
        let doc = try decode(SyncDocument.self, from: data)
        if !doc.ok, let err = doc.error {
            throw OffbeatCLIError.commandFailed(code: err.code, message: err.message)
        }
        return doc
    }

    // MARK: - Process runner

    private func run(args: [String]) async throws -> Data {
        guard let invocation = resolveInvocation() else {
            throw OffbeatCLIError.executableNotFound
        }

        var fullArgs = invocation.prefixArgs
        if let db = databasePathOverride, !db.isEmpty {
            fullArgs += ["--db", (db as NSString).expandingTildeInPath]
        }
        fullArgs += args

        return try await withCheckedThrowingContinuation { continuation in
            let process = Process()
            process.executableURL = URL(fileURLWithPath: invocation.executablePath)
            process.arguments = fullArgs
            if let cwd = invocation.workingDirectory {
                process.currentDirectoryURL = URL(fileURLWithPath: cwd)
            }

            // Ensure common macOS tool paths are available even when launched from Finder/Dock.
            var env = ProcessInfo.processInfo.environment
            let home = FileManager.default.homeDirectoryForCurrentUser.path
            let extraPaths = ["\(home)/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"]
            let currentPath = env["PATH"] ?? ""
            env["PATH"] = (extraPaths + [currentPath]).filter { !$0.isEmpty }.joined(separator: ":")
            process.environment = env

            let outPipe = Pipe()
            let errPipe = Pipe()
            process.standardOutput = outPipe
            process.standardError = errPipe

            // Drain stdout and stderr concurrently so >64 KB JSON output can never deadlock the pipe buffer.
            final class Capture: @unchecked Sendable {
                var stdout = Data()
                var stderr = Data()
            }
            let capture = Capture()
            let group = DispatchGroup()

            group.enter()
            process.terminationHandler = { _ in
                group.leave()
            }

            do {
                try process.run()
            } catch {
                process.terminationHandler = nil
                group.leave()
                continuation.resume(throwing: OffbeatCLIError.launchFailed(error.localizedDescription))
                return
            }

            group.enter()
            DispatchQueue.global(qos: .userInitiated).async {
                capture.stdout = outPipe.fileHandleForReading.readDataToEndOfFile()
                group.leave()
            }

            group.enter()
            DispatchQueue.global(qos: .userInitiated).async {
                capture.stderr = errPipe.fileHandleForReading.readDataToEndOfFile()
                group.leave()
            }

            group.notify(queue: DispatchQueue.global(qos: .userInitiated)) {
                let exitStatus = process.terminationStatus
                // Offbeat emits structured JSON even on exit code 2; prefer stdout if it looks like JSON.
                let trimmedOut = String(data: capture.stdout, encoding: .utf8)?
                    .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
                if !trimmedOut.isEmpty, trimmedOut.first == "{" || trimmedOut.first == "[" {
                    continuation.resume(returning: Data(trimmedOut.utf8))
                    return
                }

                if exitStatus != 0 {
                    let errMsg = String(data: capture.stderr, encoding: .utf8)?
                        .trimmingCharacters(in: .whitespacesAndNewlines) ?? "Command exited with status \(exitStatus)."
                    continuation.resume(throwing: OffbeatCLIError.commandFailed(code: nil, message: errMsg))
                    return
                }
                continuation.resume(returning: capture.stdout)
            }
        }
    }

    private func decode<T: Decodable>(_ type: T.Type, from data: Data) throws -> T {
        do {
            return try JSONDecoder().decode(T.self, from: data)
        } catch {
            throw OffbeatCLIError.decodingFailed(error.localizedDescription)
        }
    }

    private func findInPATH(_ binary: String) -> String? {
        let envPath = ProcessInfo.processInfo.environment["PATH"] ?? ""
        for dir in envPath.split(separator: ":") {
            let candidate = "\(dir)/\(binary)"
            if FileManager.default.isExecutableFile(atPath: candidate) {
                return candidate
            }
        }
        return nil
    }

    private func findLocalRepoRoot() -> String? {
        let fm = FileManager.default
        var url = URL(fileURLWithPath: fm.currentDirectoryPath)
        for _ in 0..<5 {
            let pyproject = url.appendingPathComponent("pyproject.toml").path
            let srcOffbeat = url.appendingPathComponent("src/offbeat/cli.py").path
            if fm.fileExists(atPath: pyproject) && fm.fileExists(atPath: srcOffbeat) {
                return url.path
            }
            url.deleteLastPathComponent()
        }
        return nil
    }
}
