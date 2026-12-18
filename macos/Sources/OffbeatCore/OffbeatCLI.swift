import Darwin
import Foundation

public enum OffbeatCLIError: LocalizedError, Equatable, Sendable {
    case executableNotFound
    case overrideNotExecutable(String)
    case launchFailed(String)
    case commandFailed(code: String?, message: String)
    case decodingFailed(String)
    case timedOut(seconds: Int)
    case cancelled

    public var code: String? {
        switch self {
        case .executableNotFound: return "cli_not_found"
        case .overrideNotExecutable: return "cli_override_invalid"
        case .launchFailed: return "launch_failed"
        case .commandFailed(let code, _): return code
        case .decodingFailed: return "decoding_failed"
        case .timedOut: return "timeout"
        case .cancelled: return "cancelled"
        }
    }

    public var errorDescription: String? {
        switch self {
        case .executableNotFound:
            return "Could not find `offbeat` CLI. Install it with `uv tool install offbeat` or set its path in Settings."
        case .overrideNotExecutable(let path):
            return "Configured Offbeat CLI path is not executable: \(path). Update or clear the override in Settings."
        case .launchFailed(let msg):
            return "Failed to launch offbeat CLI: \(msg)"
        case .commandFailed(_, let msg):
            return msg
        case .decodingFailed(let msg):
            return "Could not parse offbeat CLI output: \(msg)"
        case .timedOut(let seconds):
            return "Offbeat command timed out after \(seconds)s."
        case .cancelled:
            return "Offbeat command was cancelled."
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

    public var displayCommand: String {
        ([executablePath] + prefixArgs).joined(separator: " ")
    }
}

/// Thread-safe registry of running child `Process`es so app quit and cancellation clean up every subprocess.
private final class ActiveProcessRegistry: @unchecked Sendable {
    static let shared = ActiveProcessRegistry()

    private let lock = NSLock()
    private var processes: [ObjectIdentifier: Process] = [:]

    func register(_ process: Process) {
        lock.lock()
        processes[ObjectIdentifier(process)] = process
        lock.unlock()
    }

    func unregister(_ process: Process) {
        lock.lock()
        processes.removeValue(forKey: ObjectIdentifier(process))
        lock.unlock()
    }

    func snapshot() -> [Process] {
        lock.lock()
        let copy = Array(processes.values)
        lock.unlock()
        return copy
    }

    /// Sends SIGTERM first so Python finishes any SQLite commit before BLE ACK, then SIGKILL after grace period.
    func terminateGracefully(_ process: Process, graceSeconds: TimeInterval = 3.0) {
        guard process.isRunning else { return }
        let pid = process.processIdentifier
        process.terminate()
        let deadline = Date().addingTimeInterval(graceSeconds)
        while process.isRunning && Date() < deadline {
            Thread.sleep(forTimeInterval: 0.05)
        }
        if process.isRunning && pid > 0 {
            Darwin.kill(pid, SIGKILL)
        }
    }

    func terminateAll(graceSeconds: TimeInterval = 2.0) {
        let running = snapshot().filter { $0.isRunning }
        guard !running.isEmpty else { return }
        for proc in running {
            proc.terminate()
        }
        let deadline = Date().addingTimeInterval(graceSeconds)
        while Date() < deadline && running.contains(where: { $0.isRunning }) {
            Thread.sleep(forTimeInterval: 0.05)
        }
        for proc in running where proc.isRunning {
            let pid = proc.processIdentifier
            if pid > 0 {
                Darwin.kill(pid, SIGKILL)
            }
        }
    }
}

/// Thin bridge over the local `offbeat` CLI via `Foundation.Process`.
/// Keeps all scoring, SQLite access, and BLE ACK ordering in the single Python source of truth.
public final class OffbeatCLI: Sendable {
    public static let offlineReadTimeout: TimeInterval = 30
    public static let onlineStrapTimeout: TimeInterval = 120
    public static let gracefulTerminateSeconds: TimeInterval = 3.0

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

    /// Gracefully terminates all in-flight child CLI processes (call on app quit).
    public static func terminateActiveProcesses() {
        ActiveProcessRegistry.shared.terminateAll()
    }

    public func terminateActiveProcesses() {
        Self.terminateActiveProcesses()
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
        let uvCandidates = [
            "\(home)/.local/bin/uv",
            "/opt/homebrew/bin/uv",
            "/usr/local/bin/uv",
            "\(home)/.cargo/bin/uv"
        ]
        let uvPath = uvCandidates.first(where: { fm.isExecutableFile(atPath: $0) }) ?? findInPATH("uv")

        // Prefer the local repo checkout's CLI over stale global shims (e.g. pyenv) when running from source.
        if let repoDir = findLocalRepoRoot() {
            let repoVenvBin = "\(repoDir)/.venv/bin/offbeat"
            if fm.isExecutableFile(atPath: repoVenvBin) {
                return CLIInvocation(executablePath: repoVenvBin, workingDirectory: repoDir)
            }
            if let uvPath {
                return CLIInvocation(executablePath: uvPath, prefixArgs: ["run", "--directory", repoDir, "offbeat"])
            }
        }

        let directCandidates = [
            "\(home)/.local/bin/offbeat",
            "/opt/homebrew/bin/offbeat",
            "/usr/local/bin/offbeat",
            "\(home)/.cargo/bin/offbeat"
        ]
        for path in directCandidates where fm.isExecutableFile(atPath: path) {
            return CLIInvocation(executablePath: path)
        }

        if let fromPath = findInPATH("offbeat") {
            return CLIInvocation(executablePath: fromPath)
        }

        if let uvPath {
            return CLIInvocation(executablePath: uvPath, prefixArgs: ["tool", "run", "offbeat"])
        }

        return nil
    }

    public var resolvedInvocationDescription: String {
        if let override = executableOverride, !override.isEmpty {
            let expanded = (override as NSString).expandingTildeInPath
            if FileManager.default.isExecutableFile(atPath: expanded) {
                return expanded
            }
            return "Override not executable: \(expanded)"
        }
        return resolveInvocation()?.displayCommand ?? "Not found"
    }

    // MARK: - Core reads & sync

    public func fetchStatus(offline: Bool = true) async throws -> StatusDocument {
        var args = ["status", "--json"]
        if offline { args.append("--offline") }
        let data = try await run(args: args, timeout: offline ? Self.offlineReadTimeout : Self.onlineStrapTimeout)
        let doc = try decode(StatusDocument.self, from: data)
        if !doc.ok {
            let err = doc.error ?? CLIErrorPayload(code: "status_error", message: "Status check failed.")
            throw OffbeatCLIError.commandFailed(code: err.code, message: err.message)
        }
        return doc
    }

    public func fetchReport(days: Int = 365, withNormals: Bool = true) async throws -> ReportDocument {
        var args = ["report", "--json", "--days", String(days)]
        if withNormals { args.append("--with-normals") }
        do {
            let data = try await run(args: args, timeout: Self.offlineReadTimeout)
            return try decode(ReportDocument.self, from: data)
        } catch let OffbeatCLIError.commandFailed(_, msg) where withNormals && msg.contains("unrecognized arguments") && msg.contains("--with-normals") {
            let data = try await run(args: ["report", "--json", "--days", String(days)], timeout: Self.offlineReadTimeout)
            return try decode(ReportDocument.self, from: data)
        }
    }

    public func fetchLife(days: Int = 90, date: String? = nil, wake: String? = nil) async throws -> LifeOverview {
        var args = ["life", "--json", "--days", String(days)]
        if let date, !date.isEmpty { args += ["--date", date] }
        if let wake, !wake.isEmpty { args += ["--wake", wake] }
        let data = try await run(args: args, timeout: Self.offlineReadTimeout)
        return try decode(LifeOverview.self, from: data)
    }

    public func fetchDayDetail(date: String) async throws -> DayDetailDocument {
        let data = try await run(args: ["day", date, "--json"], timeout: Self.offlineReadTimeout)
        return try decode(DayDetailDocument.self, from: data)
    }

    public func syncStrap(maxMinutes: Int = 15, skipIfLocked: Bool = false,
                          onProgress: (@Sendable (SyncProgressEvent) -> Void)? = nil) async throws -> SyncDocument {
        var args = ["sync", "--json", "--max-minutes", String(maxMinutes)]
        if skipIfLocked { args.append("--skip-if-locked") }
        let timeout = TimeInterval(max(1, maxMinutes) * 60 + 180)
        let lineHandler: (@Sendable (String) -> Void)?
        if let onProgress {
            lineHandler = { line in
                if let event = SyncProgressEvent.parse(line: line) {
                    onProgress(event)
                }
            }
        } else {
            lineHandler = nil
        }
        let data = try await run(args: args, timeout: timeout, onStderrLine: lineHandler)
        return try decode(SyncDocument.self, from: data)
    }

    // MARK: - Diagnostics, Alarm, Live HR

    public func fetchDoctor(noBluetooth: Bool = false, noConnect: Bool = false) async throws -> DoctorDocument {
        var args = ["doctor", "--json"]
        if noBluetooth { args.append("--no-bluetooth") }
        if noConnect { args.append("--no-connect") }
        let data = try await run(args: args, timeout: noBluetooth ? Self.offlineReadTimeout : Self.onlineStrapTimeout)
        return try decode(DoctorDocument.self, from: data)
    }

    public func fetchAlarm() async throws -> AlarmDocument {
        let data = try await run(args: ["alarm", "show", "--json"], timeout: Self.onlineStrapTimeout)
        return try decode(AlarmDocument.self, from: data)
    }

    public func setAlarm(time: String) async throws -> AlarmDocument {
        let data = try await run(args: ["alarm", "set", time, "--json"], timeout: Self.onlineStrapTimeout)
        return try decode(AlarmDocument.self, from: data)
    }

    public func disableAlarm() async throws -> AlarmDocument {
        let data = try await run(args: ["alarm", "off", "--json"], timeout: Self.onlineStrapTimeout)
        return try decode(AlarmDocument.self, from: data)
    }

    /// Streams NDJSON live HR events from `offbeat live --seconds N --json`.
    public func streamLiveHR(seconds: Int = 300) -> AsyncThrowingStream<LiveEvent, Error> {
        AsyncThrowingStream { continuation in
            let invocation: CLIInvocation
            do {
                invocation = try requireInvocation()
            } catch {
                continuation.finish(throwing: error)
                return
            }

            final class StreamState: @unchecked Sendable {
                let lock = NSLock()
                var terminated = false
                var process: Process?
            }
            let streamState = StreamState()

            continuation.onTermination = { @Sendable _ in
                streamState.lock.lock()
                streamState.terminated = true
                let proc = streamState.process
                streamState.lock.unlock()
                if let proc, proc.isRunning {
                    DispatchQueue.global(qos: .utility).async {
                        ActiveProcessRegistry.shared.terminateGracefully(proc, graceSeconds: 2.0)
                    }
                }
            }

            DispatchQueue.global(qos: .userInitiated).async {
                streamState.lock.lock()
                let cancelledBeforeLaunch = streamState.terminated
                streamState.lock.unlock()
                if cancelledBeforeLaunch {
                    continuation.finish()
                    return
                }

                let process = self.buildProcess(invocation: invocation, args: ["live", "--seconds", String(seconds), "--json"])
                let outPipe = Pipe()
                let errPipe = Pipe()
                process.standardOutput = outPipe
                process.standardError = errPipe

                ActiveProcessRegistry.shared.register(process)
                defer { ActiveProcessRegistry.shared.unregister(process) }

                do {
                    try process.run()
                } catch {
                    continuation.finish(throwing: OffbeatCLIError.launchFailed(error.localizedDescription))
                    return
                }

                streamState.lock.lock()
                streamState.process = process
                let cancelledDuringLaunch = streamState.terminated
                streamState.lock.unlock()
                if cancelledDuringLaunch {
                    ActiveProcessRegistry.shared.terminateGracefully(process, graceSeconds: 2.0)
                    continuation.finish()
                    return
                }

                let decoder = JSONDecoder()
                var buffer = Data()
                var sawStructuredError = false
                let handle = outPipe.fileHandleForReading
                while true {
                    let chunk = handle.availableData
                    if chunk.isEmpty { break }
                    buffer.append(chunk)
                    while let nl = buffer.firstIndex(of: 0x0A) {
                        let lineData = buffer[..<nl]
                        buffer.removeSubrange(...nl)
                        if !lineData.isEmpty, let event = try? decoder.decode(LiveEvent.self, from: Data(lineData)) {
                            if event.error != nil { sawStructuredError = true }
                            continuation.yield(event)
                        }
                    }
                }
                if !buffer.isEmpty, let event = try? decoder.decode(LiveEvent.self, from: buffer) {
                    if event.error != nil { sawStructuredError = true }
                    continuation.yield(event)
                }

                let stderrData = errPipe.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()

                if Self.isBluetoothAbort(process: process) {
                    continuation.finish(throwing: Self.bluetoothAbortError())
                    return
                }
                if sawStructuredError {
                    continuation.finish()
                    return
                }
                if let crash = Self.classifyFailure(process: process, stderr: stderrData) {
                    continuation.finish(throwing: crash)
                    return
                }
                continuation.finish()
            }
        }
    }

    // MARK: - Life mutations (Profile, Journal, Workouts, Cycle)

    public func updateProfile(
        birthYear: Int? = nil,
        age: Int? = nil,
        sex: String? = nil,
        heightCm: Double? = nil,
        weightKg: Double? = nil,
        maxHr: Int? = nil,
        sleepBaselineH: Double? = nil,
        wakeTime: String? = nil,
        cycleTracking: Bool? = nil
    ) async throws -> UserProfile {
        var args = ["profile", "--json"]
        if let birthYear { args += ["--birth-year", String(birthYear)] }
        if let age { args += ["--age", String(age)] }
        if let sex, !sex.isEmpty { args += ["--sex", sex] }
        if let heightCm { args += ["--height-cm", String(heightCm)] }
        if let weightKg { args += ["--weight-kg", String(weightKg)] }
        if let maxHr { args += ["--max-hr", String(maxHr)] }
        if let sleepBaselineH { args += ["--sleep-baseline-h", String(sleepBaselineH)] }
        if let wakeTime, !wakeTime.isEmpty { args += ["--wake-time", wakeTime] }
        if let cycleTracking { args.append(cycleTracking ? "--cycle-tracking" : "--no-cycle-tracking") }
        let data = try await run(args: args, timeout: Self.offlineReadTimeout)
        return try decode(UserProfile.self, from: data)
    }

    public func clearProfile() async throws -> UserProfile {
        let data = try await run(args: ["profile", "--clear", "--json"], timeout: Self.offlineReadTimeout)
        return try decode(UserProfile.self, from: data)
    }

    public func logJournal(behavior: String, value: Bool, date: String? = nil, notes: String? = nil) async throws -> JournalEntry {
        var args = ["journal", "log", behavior, value ? "yes" : "no", "--json"]
        if let date, !date.isEmpty { args += ["--date", date] }
        if let notes, !notes.isEmpty { args += ["--notes", notes] }
        let data = try await run(args: args, timeout: Self.offlineReadTimeout)
        return try decode(JournalEntry.self, from: data)
    }

    public func confirmWorkout(id: String) async throws -> WorkoutFeedbackResult {
        let data = try await run(args: ["workouts", "--confirm", id, "--json"], timeout: Self.offlineReadTimeout)
        return try decode(WorkoutFeedbackResult.self, from: data)
    }

    public func relabelWorkout(id: String, label: String) async throws -> WorkoutFeedbackResult {
        let data = try await run(args: ["workouts", "--set-label", id, label, "--json"], timeout: Self.offlineReadTimeout)
        return try decode(WorkoutFeedbackResult.self, from: data)
    }

    public func dismissWorkout(id: String) async throws -> WorkoutFeedbackResult {
        let data = try await run(args: ["workouts", "--dismiss", id, "--json"], timeout: Self.offlineReadTimeout)
        return try decode(WorkoutFeedbackResult.self, from: data)
    }

    public func restoreWorkout(id: String) async throws -> WorkoutFeedbackResult {
        let data = try await run(args: ["workouts", "--restore", id, "--json"], timeout: Self.offlineReadTimeout)
        return try decode(WorkoutFeedbackResult.self, from: data)
    }

    public func mergeWorkouts(id1: String, id2: String) async throws -> WorkoutFeedbackResult {
        let data = try await run(args: ["workouts", "--merge", id1, id2, "--json"], timeout: Self.offlineReadTimeout)
        return try decode(WorkoutFeedbackResult.self, from: data)
    }

    public func logCycle(date: String, notes: String? = nil) async throws -> CycleLogEntry {
        var args = ["cycle", "log", date, "--json"]
        if let notes, !notes.isEmpty { args += ["--notes", notes] }
        let data = try await run(args: args, timeout: Self.offlineReadTimeout)
        return try decode(CycleLogEntry.self, from: data)
    }

    // MARK: - Strava, Calibration, Import, Export, Backup

    public func fetchStravaStatus() async throws -> StravaStatusDocument {
        let data = try await run(args: ["strava", "status", "--json"], timeout: Self.offlineReadTimeout)
        return try decode(StravaStatusDocument.self, from: data)
    }

    public func disconnectStrava(noRevoke: Bool = false) async throws -> Data {
        var args = ["strava", "disconnect", "--json"]
        if noRevoke { args.append("--no-revoke") }
        return try await run(args: args, timeout: Self.offlineReadTimeout)
    }

    public func uploadToStrava(workoutId: String? = nil, days: Int = 7, force: Bool = false) async throws -> Data {
        var args = ["strava", "upload", "--days", String(days), "--json"]
        if let workoutId { args += ["--workout-id", workoutId] }
        if force { args.append("--force") }
        return try await run(args: args, timeout: Self.onlineStrapTimeout)
    }

    public func pullStravaLabels(days: Int = 30, dryRun: Bool = false) async throws -> Data {
        var args = ["strava", "pull-labels", "--days", String(days), "--json"]
        if dryRun { args.append("--dry-run") }
        return try await run(args: args, timeout: Self.onlineStrapTimeout)
    }

    public func calibrateRecovery() async throws -> CalibrationDocument {
        let data = try await run(args: ["calibrate", "--json"], timeout: 60)
        return try decode(CalibrationDocument.self, from: data)
    }

    public func importExport(path: String) async throws -> ImportDocument {
        let data = try await run(args: ["import", path, "--json"], timeout: 120)
        return try decode(ImportDocument.self, from: data)
    }

    public func exportData(format: String = "csv", outDir: String, days: Int = 30) async throws -> ExportDocument {
        let data = try await run(args: ["export", "--format", format, "--out", outDir, "--days", String(days), "--json"], timeout: 60)
        return try decode(ExportDocument.self, from: data)
    }

    public func backupDatabase(outDir: String, keep: Int = 7) async throws -> BackupDocument {
        let data = try await run(args: ["backup", "--out", outDir, "--keep", String(keep), "--json"], timeout: 60)
        return try decode(BackupDocument.self, from: data)
    }

    // MARK: - Process runner

    public func runRaw(
        args: [String],
        timeout: TimeInterval = OffbeatCLI.offlineReadTimeout,
        extraEnvironment: [String: String] = [:]
    ) async throws -> Data {
        try await run(args: args, timeout: timeout, extraEnvironment: extraEnvironment)
    }

    private func requireInvocation() throws -> CLIInvocation {
        if let override = executableOverride, !override.isEmpty {
            let expanded = (override as NSString).expandingTildeInPath
            guard FileManager.default.isExecutableFile(atPath: expanded) else {
                throw OffbeatCLIError.overrideNotExecutable(expanded)
            }
            return CLIInvocation(executablePath: expanded)
        }
        guard let invocation = resolveInvocation() else {
            throw OffbeatCLIError.executableNotFound
        }
        return invocation
    }

    private func buildProcess(
        invocation: CLIInvocation,
        args: [String],
        extraEnvironment: [String: String] = [:]
    ) -> Process {
        var fullArgs = invocation.prefixArgs
        if let db = databasePathOverride, !db.isEmpty {
            fullArgs += ["--db", (db as NSString).expandingTildeInPath]
        }
        fullArgs += args

        let process = Process()
        process.executableURL = URL(fileURLWithPath: invocation.executablePath)
        process.arguments = fullArgs
        if let cwd = invocation.workingDirectory {
            process.currentDirectoryURL = URL(fileURLWithPath: cwd)
        }

        // Ensure common macOS tool paths are available even when launched from Finder/Dock.
        var env = ProcessInfo.processInfo.environment
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        let extraPaths = [
            "\(home)/.local/bin",
            "\(home)/.cargo/bin",
            "/opt/homebrew/bin",
            "/usr/local/bin",
            "/usr/bin",
            "/bin",
            "/usr/sbin",
            "/sbin"
        ]
        let currentPath = env["PATH"] ?? ""
        env["PATH"] = (extraPaths + [currentPath]).filter { !$0.isEmpty }.joined(separator: ":")
        for (key, value) in extraEnvironment {
            env[key] = value
        }
        process.environment = env
        return process
    }

    private func run(
        args: [String],
        timeout: TimeInterval,
        extraEnvironment: [String: String] = [:],
        onStderrLine: (@Sendable (String) -> Void)? = nil
    ) async throws -> Data {
        try Task.checkCancellation()
        let invocation = try requireInvocation()

        final class RunState: @unchecked Sendable {
            let lock = NSLock()
            var process: Process?
            var timeoutWork: DispatchWorkItem?
            var timedOut = false
            var cancelled = false
            var resumed = false
            var stdout = Data()
            var stderr = Data()
        }

        let state = RunState()
        let effectiveTimeout = max(0.05, timeout)

        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { continuation in
                let process = buildProcess(invocation: invocation, args: args, extraEnvironment: extraEnvironment)
                let outPipe = Pipe()
                let errPipe = Pipe()
                process.standardOutput = outPipe
                process.standardError = errPipe

                let group = DispatchGroup()
                group.enter()
                process.terminationHandler = { _ in
                    group.leave()
                }

                state.lock.lock()
                if state.cancelled {
                    state.resumed = true
                    state.lock.unlock()
                    process.terminationHandler = nil
                    group.leave()
                    continuation.resume(throwing: OffbeatCLIError.cancelled)
                    return
                }
                state.lock.unlock()

                ActiveProcessRegistry.shared.register(process)

                do {
                    try process.run()
                } catch {
                    ActiveProcessRegistry.shared.unregister(process)
                    process.terminationHandler = nil
                    group.leave()
                    state.lock.lock()
                    let shouldResume = !state.resumed
                    state.resumed = true
                    state.lock.unlock()
                    if shouldResume {
                        continuation.resume(throwing: OffbeatCLIError.launchFailed(error.localizedDescription))
                    }
                    return
                }

                // Publish process only after launch succeeds; if cancelled mid-launch, terminate immediately.
                state.lock.lock()
                state.process = process
                let cancelledDuringLaunch = state.cancelled
                var scheduledTimeout: DispatchWorkItem?
                if !cancelledDuringLaunch {
                    let work = DispatchWorkItem {
                        state.lock.lock()
                        let alreadyDone = state.resumed
                        if !alreadyDone { state.timedOut = true }
                        state.lock.unlock()
                        guard !alreadyDone else { return }
                        ActiveProcessRegistry.shared.terminateGracefully(process, graceSeconds: Self.gracefulTerminateSeconds)
                    }
                    state.timeoutWork = work
                    scheduledTimeout = work
                }
                state.lock.unlock()

                if cancelledDuringLaunch {
                    DispatchQueue.global(qos: .utility).async {
                        ActiveProcessRegistry.shared.terminateGracefully(process, graceSeconds: Self.gracefulTerminateSeconds)
                    }
                } else if let work = scheduledTimeout {
                    DispatchQueue.global(qos: .utility).asyncAfter(deadline: .now() + effectiveTimeout, execute: work)
                }

                // Drain stdout and stderr concurrently so >64 KB JSON output can never deadlock the pipe buffer.
                group.enter()
                DispatchQueue.global(qos: .userInitiated).async {
                    let data = outPipe.fileHandleForReading.readDataToEndOfFile()
                    state.lock.lock()
                    state.stdout = data
                    state.lock.unlock()
                    group.leave()
                }

                group.enter()
                DispatchQueue.global(qos: .userInitiated).async {
                    let handle = errPipe.fileHandleForReading
                    var data = Data()
                    var pending = Data()
                    while true {
                        let chunk = handle.availableData
                        if chunk.isEmpty { break }
                        data.append(chunk)
                        guard let onStderrLine else { continue }
                        pending.append(chunk)
                        while let newline = pending.firstIndex(of: 0x0A) {
                            let line = pending[..<newline]
                            pending.removeSubrange(...newline)
                            if let text = String(data: line, encoding: .utf8) {
                                onStderrLine(text)
                            }
                        }
                    }
                    if let onStderrLine, !pending.isEmpty, let text = String(data: pending, encoding: .utf8) {
                        onStderrLine(text)
                    }
                    state.lock.lock()
                    state.stderr = data
                    state.lock.unlock()
                    group.leave()
                }

                group.notify(queue: DispatchQueue.global(qos: .userInitiated)) {
                    ActiveProcessRegistry.shared.unregister(process)

                    state.lock.lock()
                    state.timeoutWork?.cancel()
                    state.timeoutWork = nil
                    guard !state.resumed else {
                        state.lock.unlock()
                        return
                    }
                    state.resumed = true
                    let wasCancelled = state.cancelled
                    let wasTimedOut = state.timedOut
                    let stdout = state.stdout
                    let stderr = state.stderr
                    state.lock.unlock()

                    if wasCancelled {
                        continuation.resume(throwing: OffbeatCLIError.cancelled)
                        return
                    }
                    if wasTimedOut {
                        continuation.resume(throwing: OffbeatCLIError.timedOut(seconds: max(1, Int(effectiveTimeout.rounded()))))
                        return
                    }

                    // Check SIGABRT (macOS Bluetooth TCC abort) before parsing stdout.
                    if Self.isBluetoothAbort(process: process) {
                        continuation.resume(throwing: Self.bluetoothAbortError())
                        return
                    }

                    // Offbeat emits structured JSON even on exit code 2; probe `{ok: false, error: {...}}` on non-zero exit.
                    let trimmedOut = String(data: stdout, encoding: .utf8)?
                        .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
                    if !trimmedOut.isEmpty, trimmedOut.first == "{" || trimmedOut.first == "[" {
                        let jsonData = Data(trimmedOut.utf8)
                        if process.terminationStatus != 0,
                           trimmedOut.first == "{",
                           let probe = try? JSONDecoder().decode(ErrorEnvelopeProbe.self, from: jsonData),
                           probe.ok == false,
                           let err = probe.error {
                            continuation.resume(throwing: OffbeatCLIError.commandFailed(code: err.code, message: err.message))
                            return
                        }
                        continuation.resume(returning: jsonData)
                        return
                    }

                    if let failure = Self.classifyFailure(process: process, stderr: stderr) {
                        continuation.resume(throwing: failure)
                        return
                    }
                    continuation.resume(returning: stdout)
                }
            }
        } onCancel: {
            state.lock.lock()
            state.cancelled = true
            let proc = state.process
            state.timeoutWork?.cancel()
            state.timeoutWork = nil
            state.lock.unlock()

            if let proc {
                DispatchQueue.global(qos: .utility).async {
                    ActiveProcessRegistry.shared.terminateGracefully(proc, graceSeconds: Self.gracefulTerminateSeconds)
                }
            }
        }
    }

    private struct ErrorEnvelopeProbe: Decodable {
        let ok: Bool?
        let error: CLIErrorPayload?
    }

    internal static func isBluetoothAbort(process: Process) -> Bool {
        (process.terminationReason == .uncaughtSignal && process.terminationStatus == 6)
            || process.terminationStatus == 134
    }

    internal static func bluetoothAbortError() -> OffbeatCLIError {
        .commandFailed(
            code: "sigabrt",
            message: "macOS denied Bluetooth permission (Abort trap: 6). Allow Offbeat in System Settings → Privacy & Security → Bluetooth, then quit and reopen Offbeat."
        )
    }

    internal static func classifyFailure(
        terminationReason: Process.TerminationReason,
        terminationStatus: Int32,
        stderr: Data
    ) -> OffbeatCLIError? {
        if (terminationReason == .uncaughtSignal && terminationStatus == 6) || terminationStatus == 134 {
            return bluetoothAbortError()
        }
        guard terminationReason != .exit || terminationStatus != 0 else { return nil }
        let errText = String(data: stderr, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        if errText.isEmpty {
            return .commandFailed(
                code: "exit_\(terminationStatus)",
                message: "Offbeat exited unexpectedly (status \(terminationStatus)) with no output. If this happened during Bluetooth access, allow Offbeat in System Settings → Privacy & Security → Bluetooth and restart Offbeat."
            )
        }
        return .commandFailed(code: nil, message: errText)
    }

    private static func classifyFailure(process: Process, stderr: Data) -> OffbeatCLIError? {
        classifyFailure(terminationReason: process.terminationReason, terminationStatus: process.terminationStatus, stderr: stderr)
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
