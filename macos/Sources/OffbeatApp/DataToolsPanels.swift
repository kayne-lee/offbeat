import AppKit
import SwiftUI
import UniformTypeIdentifiers
import OffbeatCore

// MARK: - WHOOP Export Dropzone (reused by WhoopImportPanel & SetupGuideView)

struct WhoopImportDropzone: View {
    @Bindable var store: AppStore
    var compact: Bool = false
    var onImported: ((ImportDocument) -> Void)?

    @State private var isDropTargeted = false
    @State private var isImporting = false
    @State private var importResult: ImportDocument?
    @State private var importError: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Button {
                chooseZipFile()
            } label: {
                VStack(spacing: compact ? 6 : 8) {
                    if isImporting {
                        ProgressView()
                            .controlSize(.small)
                    } else {
                        Image(systemName: "arrow.down.doc")
                            .font(.system(size: compact ? 18 : 22, weight: .regular))
                            .foregroundStyle(isDropTargeted ? OffbeatTheme.accent : OffbeatTheme.body)
                    }

                    Text(isImporting ? "Importing WHOOP export…" : "Drop my_whoop_data_….zip here")
                        .font(.system(size: compact ? 13.5 : 14.5, weight: .medium))
                        .foregroundStyle(OffbeatTheme.fg)

                    Text(isImporting ? "This takes a few seconds." : "or click to choose the .zip file. Everything stays on this Mac.")
                        .font(.system(size: 12.5))
                        .foregroundStyle(OffbeatTheme.muted)
                        .multilineTextAlignment(.center)
                }
                .frame(maxWidth: .infinity)
                .padding(.vertical, compact ? 16 : 24)
                .padding(.horizontal, 16)
                .background(
                    RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                        .fill(isDropTargeted ? OffbeatTheme.accentSoft : OffbeatTheme.surface2)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                        .strokeBorder(
                            isDropTargeted ? OffbeatTheme.accent : OffbeatTheme.border,
                            style: StrokeStyle(lineWidth: isDropTargeted ? 1.5 : 1, dash: [5, 4])
                        )
                )
            }
            .buttonStyle(.plain)
            .disabled(isImporting || store.demoMode)
            .opacity(store.demoMode ? 0.65 : 1.0)
            .onDrop(of: [.fileURL], isTargeted: $isDropTargeted) { providers in
                handleDrop(providers)
            }

            if store.demoMode {
                Text("Demo Mode is active — turn off Demo Mode to import a WHOOP export into your local database.")
                    .font(.system(size: 12.5))
                    .foregroundStyle(OffbeatTheme.muted)
            }

            if let err = importError {
                inlineBanner(err, tint: OffbeatTheme.red)
            }

            if let result = importResult {
                let c = result.counts
                let span: String = {
                    if let first = result.firstDate, let last = result.lastDate {
                        return " (\(first) – \(last))"
                    }
                    return ""
                }()
                let summary = "\(Formatters.integer(c?.cycles ?? 0)) days\(span), \(Formatters.integer(c?.sleeps ?? 0)) sleeps, \(Formatters.integer(c?.workouts ?? 0)) workouts, \(Formatters.integer(c?.journal ?? 0)) journal answers."
                inlineBanner("Imported. \(summary)", tint: OffbeatTheme.green)
            }
        }
    }

    private func chooseZipFile() {
        guard !store.demoMode else { return }
        let panel = NSOpenPanel()
        panel.title = "Choose WHOOP Data Export"
        panel.prompt = "Import"
        panel.canChooseFiles = true
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = false
        panel.allowedContentTypes = [.zip, .folder]
        if panel.runModal() == .OK, let url = panel.url {
            runImport(url: url)
        }
    }

    private func handleDrop(_ providers: [NSItemProvider]) -> Bool {
        guard !isImporting else { return false }
        guard let provider = providers.first(where: { $0.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) }) else {
            return false
        }
        provider.loadItem(forTypeIdentifier: UTType.fileURL.identifier, options: nil) { item, _ in
            let resolvedURL: URL? = {
                if let url = item as? URL { return url }
                if let data = item as? Data { return URL(dataRepresentation: data, relativeTo: nil) }
                if let str = item as? String { return URL(string: str) }
                return nil
            }()
            guard let resolvedURL else { return }
            let fileURL = (resolvedURL as NSURL).filePathURL ?? resolvedURL.standardizedFileURL
            guard fileURL.isFileURL else { return }
            Task { @MainActor in
                runImport(url: fileURL)
            }
        }
        return true
    }

    private func runImport(url: URL) {
        guard !isImporting else { return }
        importError = nil
        importResult = nil
        if store.demoMode {
            importError = "Turn off Demo Mode before importing a WHOOP export."
            return
        }
        let accessed = url.startAccessingSecurityScopedResource()
        var isDir: ObjCBool = false
        let exists = FileManager.default.fileExists(atPath: url.path, isDirectory: &isDir)
        guard exists, isDir.boolValue || url.pathExtension.lowercased() == "zip" else {
            if accessed { url.stopAccessingSecurityScopedResource() }
            importError = "\(url.lastPathComponent) isn't a .zip export. Choose the my_whoop_data_….zip file WHOOP emailed you."
            return
        }
        isImporting = true
        Task {
            defer {
                if accessed { url.stopAccessingSecurityScopedResource() }
                isImporting = false
            }
            do {
                let doc = try await store.cli.importExport(path: url.path)
                await store.refresh()
                importResult = doc
                onImported?(doc)
            } catch {
                importError = error.localizedDescription
            }
        }
    }
}

// MARK: - 1. WHOOP Export Import Panel

struct WhoopImportPanel: View {
    @Bindable var store: AppStore

    var body: some View {
        OffbeatPanel(
            title: "Import WHOOP Export",
            right: {
                if let cycles = store.status?.database?.counts?.whoopCycles, cycles > 0 {
                    OffbeatMonoBadge(text: "\(Formatters.integer(cycles)) days")
                }
            }
        ) {
            VStack(alignment: .leading, spacing: 14) {
                Text("Bring in the .zip WHOOP emailed you: daily recovery, HRV, sleep, strain, workouts, and journal answers. Re-importing replaces rows cleanly.")
                    .font(.system(size: 13.5))
                    .foregroundStyle(OffbeatTheme.body)

                WhoopImportDropzone(store: store)
            }
            .padding(22)
        }
    }
}

// MARK: - 2. Exports & Backup Panel

struct ExportBackupPanel: View {
    @Bindable var store: AppStore
    @Environment(\.colorScheme) private var colorScheme

    private enum ExportWindow: Int, CaseIterable, Identifiable {
        case week = 7
        case month = 30
        case quarter = 90
        case year = 365

        var id: Int { rawValue }
        var label: String { rawValue == 365 ? "1y" : "\(rawValue)d" }
    }

    @State private var window: ExportWindow = .month
    @State private var activeExportFormat: String?
    @State private var exportNote: String?
    @State private var exportURL: URL?
    @State private var isBackingUp = false
    @State private var backupNote: String?
    @State private var backupURL: URL?
    @State private var toolError: String?

    var body: some View {
        OffbeatPanel(
            title: "Exports & Backup",
            right: {
                OffbeatSegmentedBar(options: ExportWindow.allCases, selection: $window) { $0.label }
            }
        ) {
            VStack(alignment: .leading, spacing: 16) {
                VStack(alignment: .leading, spacing: 10) {
                    Text("Export local records to any folder on your Mac for spreadsheets, Strava/Garmin/Intervals.icu, or Apple Health pipelines.")
                        .font(.system(size: 13.5))
                        .foregroundStyle(OffbeatTheme.body)

                    HStack(spacing: 8) {
                        exportButton(title: "CSV", format: "csv", variant: .dark)
                        exportButton(title: "TCX workouts", format: "tcx", variant: .ghost)
                        exportButton(title: "Apple Health JSON", format: "apple-health-json", variant: .ghost)
                    }

                    if let note = exportNote {
                        resultRow(note: note, url: exportURL)
                    }
                }

                Rectangle().fill(OffbeatTheme.border).frame(height: 1)

                VStack(alignment: .leading, spacing: 10) {
                    HStack(alignment: .center, spacing: 12) {
                        VStack(alignment: .leading, spacing: 3) {
                            Text("SQLite Backup")
                                .font(.system(size: 14, weight: .medium))
                                .foregroundStyle(OffbeatTheme.fg)
                            Text("Online snapshot with integrity verification (rotates last 7 snapshots).")
                                .font(.system(size: 12.5))
                                .foregroundStyle(OffbeatTheme.muted)
                        }
                        Spacer(minLength: 8)
                        Button {
                            chooseFolderAndBackup()
                        } label: {
                            HStack(spacing: 6) {
                                if isBackingUp {
                                    ProgressView().controlSize(.small)
                                }
                                Text(isBackingUp ? "Backing up…" : "Backup SQLite…")
                            }
                        }
                        .buttonStyle(OffbeatPillButtonStyle(variant: .ghost, compact: true))
                        .disabled(store.demoMode || isBackingUp)
                    }

                    if let note = backupNote {
                        resultRow(note: note, url: backupURL)
                    }
                }

                if store.demoMode {
                    Text("Demo Mode is active — turn off Demo Mode to export or back up your real SQLite database.")
                        .font(.system(size: 12.5))
                        .foregroundStyle(OffbeatTheme.muted)
                }

                if let err = toolError {
                    inlineBanner(err, tint: OffbeatTheme.red)
                }
            }
            .padding(22)
        }
    }

    private func exportButton(title: String, format: String, variant: OffbeatPillButtonStyle.Variant) -> some View {
        let running = activeExportFormat == format
        return Button {
            chooseFolderAndExport(format: format)
        } label: {
            HStack(spacing: 6) {
                if running {
                    ProgressView()
                        .controlSize(.small)
                        .colorScheme(variant == .dark ? (colorScheme == .dark ? .light : .dark) : colorScheme)
                }
                Text(running ? "Exporting…" : title)
            }
        }
        .buttonStyle(OffbeatPillButtonStyle(variant: variant, compact: true))
        .disabled(store.demoMode || activeExportFormat != nil)
    }

    private func resultRow(note: String, url: URL?) -> some View {
        HStack(spacing: 10) {
            Text(note)
                .font(.system(size: 12.5))
                .foregroundStyle(OffbeatTheme.green)
                .frame(maxWidth: .infinity, alignment: .leading)
            if let url {
                Button("Reveal") {
                    NSWorkspace.shared.activateFileViewerSelecting([url])
                }
                .buttonStyle(OffbeatPillButtonStyle(variant: .ghost, compact: true))
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(
            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                .fill(OffbeatTheme.green.opacity(0.08))
        )
        .overlay(
            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                .strokeBorder(OffbeatTheme.green.opacity(0.25), lineWidth: 1)
        )
    }

    private func pickDirectory(title: String, prompt: String) -> URL? {
        let panel = NSOpenPanel()
        panel.title = title
        panel.prompt = prompt
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        panel.allowsMultipleSelection = false
        return panel.runModal() == .OK ? panel.url : nil
    }

    private func chooseFolderAndExport(format: String) {
        guard !store.demoMode else { return }
        guard let dir = pickDirectory(title: "Choose Export Folder", prompt: "Export Here") else { return }
        toolError = nil
        exportNote = nil
        exportURL = nil
        activeExportFormat = format
        let days = window.rawValue
        Task {
            defer { activeExportFormat = nil }
            do {
                let doc = try await store.cli.exportData(format: format, outDir: dir.path, days: days)
                let count = doc.files?.count ?? doc.count ?? 0
                let firstPath = doc.files?.first.map { URL(fileURLWithPath: $0) } ?? dir
                exportURL = firstPath
                exportNote = "Exported \(format) (\(count) file\(count == 1 ? "" : "s")) to \(dir.lastPathComponent)."
            } catch {
                toolError = error.localizedDescription
            }
        }
    }

    private func chooseFolderAndBackup() {
        guard !store.demoMode else { return }
        guard let dir = pickDirectory(title: "Choose Backup Folder", prompt: "Backup Here") else { return }
        toolError = nil
        backupNote = nil
        backupURL = nil
        isBackingUp = true
        Task {
            defer { isBackingUp = false }
            do {
                let doc = try await store.cli.backupDatabase(outDir: dir.path, keep: 7)
                let target = doc.path.map { URL(fileURLWithPath: $0) } ?? dir
                let sizeStr = doc.sizeBytes.map { ByteCountFormatter.string(fromByteCount: Int64($0), countStyle: .file) } ?? ""
                let keptStr = doc.kept.map { "\($0) kept" } ?? ""
                let details = [sizeStr, keptStr].filter { !$0.isEmpty }.joined(separator: " · ")
                backupURL = target
                backupNote = "Backup saved: \(target.lastPathComponent)\(details.isEmpty ? "" : " (\(details))")."
            } catch {
                toolError = error.localizedDescription
            }
        }
    }
}

// MARK: - 3. Recovery Model & Calibrate Panel

struct RecoveryModelPanel: View {
    @Bindable var store: AppStore
    @Environment(\.colorScheme) private var colorScheme
    @State private var isCalibrating = false
    @State private var calibrationError: String?

    private var isPersonal: Bool {
        if let cal = store.calibration { return cal.active }
        return store.latestDay?.recoveryModel == "personal"
    }

    var body: some View {
        OffbeatPanel(
            title: "Recovery Model",
            right: {
                HStack(spacing: 6) {
                    Circle()
                        .fill(isPersonal ? OffbeatTheme.green : OffbeatTheme.muted)
                        .frame(width: 7, height: 7)
                    Text(isPersonal ? "personal" : "default")
                        .font(.system(size: 12, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.body)
                }
            }
        ) {
            VStack(alignment: .leading, spacing: 16) {
                Text("Fit a personal recovery model against your imported WHOOP export history and validate held-out error against the default formula.")
                    .font(.system(size: 13.5))
                    .foregroundStyle(OffbeatTheme.body)

                if let cal = store.calibration {
                    VStack(spacing: 0) {
                        HStack(spacing: 0) {
                            maeCell(
                                label: "Personal MAE",
                                value: cal.personalMae.map { String(format: "%.1f pts", $0) } ?? "-",
                                highlight: cal.active
                            )
                            Rectangle().fill(OffbeatTheme.border).frame(width: 1)
                            maeCell(
                                label: "Default MAE",
                                value: cal.defaultMae.map { String(format: "%.1f pts", $0) } ?? "-",
                                highlight: false,
                                leadingPad: true
                            )
                        }
                    }
                    .overlay(
                        VStack {
                            Rectangle().fill(OffbeatTheme.border).frame(height: 1)
                            Spacer()
                            Rectangle().fill(OffbeatTheme.border).frame(height: 1)
                        }
                    )

                    if let daysUsed = cal.daysUsed {
                        let split = [
                            cal.trainDays.map { "\($0) train" },
                            cal.testDays.map { "\($0) test" }
                        ].compactMap { $0 }.joined(separator: " / ")
                        Text("\(daysUsed) nights evaluated\(split.isEmpty ? "" : " (\(split))").")
                            .font(.system(size: 12.5, design: .monospaced))
                            .foregroundStyle(OffbeatTheme.muted)
                    }

                    if !cal.active, let reason = cal.reason {
                        inlineBanner("Using default formula: \(reason)", tint: OffbeatTheme.yellow)
                    }
                } else {
                    Text(isPersonal
                         ? "Personal model is active on recent nights. Run calibration to refresh held-out MAE metrics."
                         : "Import a WHOOP .zip export, then calibrate to measure Personal vs Default MAE.")
                        .font(.system(size: 12.5))
                        .foregroundStyle(OffbeatTheme.muted)
                }

                HStack(spacing: 10) {
                    Button {
                        runCalibrate()
                    } label: {
                        HStack(spacing: 7) {
                            if isCalibrating {
                                ProgressView()
                                    .controlSize(.small)
                                    .colorScheme(colorScheme == .dark ? .light : .dark)
                            }
                            Text(isCalibrating ? "Calibrating…" : "Calibrate now")
                        }
                    }
                    .buttonStyle(OffbeatPillButtonStyle(variant: .dark))
                    .disabled(store.demoMode || isCalibrating)
                }

                if store.demoMode {
                    Text("Demo Mode is active — turn off Demo Mode to calibrate against your imported history.")
                        .font(.system(size: 12.5))
                        .foregroundStyle(OffbeatTheme.muted)
                }

                if let err = calibrationError {
                    inlineBanner(err, tint: OffbeatTheme.red)
                }
            }
            .padding(22)
        }
    }

    private func maeCell(label: String, value: String, highlight: Bool, leadingPad: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label)
                .font(.system(size: 12.5))
                .foregroundStyle(OffbeatTheme.muted)
            Text(value)
                .font(.system(size: 20, weight: .regular))
                .monospacedDigit()
                .foregroundStyle(highlight ? OffbeatTheme.green : OffbeatTheme.fg)
        }
        .padding(.vertical, 12)
        .padding(.leading, leadingPad ? 16 : 0)
        .padding(.trailing, 12)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func runCalibrate() {
        guard !store.demoMode else { return }
        calibrationError = nil
        isCalibrating = true
        Task {
            defer { isCalibrating = false }
            do {
                let doc = try await store.cli.calibrateRecovery()
                store.calibration = doc
                await store.refresh()
            } catch {
                calibrationError = error.localizedDescription
            }
        }
    }
}

// MARK: - 4. Opt-in Strava Panel

struct StravaPanel: View {
    @Bindable var store: AppStore
    @Environment(\.colorScheme) private var colorScheme

    @State private var clientId = ""
    @State private var clientSecret = ""
    @State private var busyAction: String?
    @State private var statusNote: String?
    @State private var errorMessage: String?
    @State private var authTask: Task<Void, Never>?

    private struct PullLabelsResult: Decodable {
        let matched: Int?
        let offbeatWorkouts: Int?
        let stravaActivities: Int?

        enum CodingKeys: String, CodingKey {
            case matched
            case offbeatWorkouts = "offbeat_workouts"
            case stravaActivities = "strava_activities"
        }
    }

    var body: some View {
        let connected = store.stravaStatus?.connected == true

        OffbeatPanel(
            title: "Strava (opt-in)",
            right: {
                if store.demoMode {
                    OffbeatMonoBadge(text: "demo")
                } else {
                    HStack(spacing: 6) {
                        Circle()
                            .fill(connected ? OffbeatTheme.green : OffbeatTheme.muted)
                            .frame(width: 7, height: 7)
                        Text(connected ? "connected" : "off")
                            .font(.system(size: 12, design: .monospaced))
                            .foregroundStyle(OffbeatTheme.body)
                    }
                }
            }
        ) {
            VStack(alignment: .leading, spacing: 14) {
                Text("Pull activity labels or manually upload strap workouts using your own Strava API app. Tokens stay in local SQLite; nothing uploads automatically.")
                    .font(.system(size: 13.5))
                    .foregroundStyle(OffbeatTheme.body)

                if store.demoMode {
                    Text("Strava OAuth is disabled in Demo Mode.")
                        .font(.system(size: 12.5))
                        .foregroundStyle(OffbeatTheme.muted)
                } else if connected, let st = store.stravaStatus {
                    VStack(spacing: 0) {
                        stravaKV("Account", st.athleteName ?? "Athlete #\(st.athleteId.map(String.init) ?? "-")", mono: false)
                        stravaKV("Client ID", st.clientId ?? "-", mono: true)
                        let uploaded = st.uploadedCount ?? 0
                        stravaKV("Uploaded", "\(uploaded) workout\(uploaded == 1 ? "" : "s")", mono: true)
                    }

                    HStack(spacing: 10) {
                        Button {
                            pullLabels()
                        } label: {
                            HStack(spacing: 6) {
                                if busyAction == "pull" {
                                    ProgressView()
                                        .controlSize(.small)
                                        .colorScheme(colorScheme == .dark ? .light : .dark)
                                }
                                Text(busyAction == "pull" ? "Syncing labels…" : "Pull labels (30d)")
                            }
                        }
                        .buttonStyle(OffbeatPillButtonStyle(variant: .dark, compact: true))
                        .disabled(busyAction != nil)

                        Button {
                            disconnectStrava()
                        } label: {
                            Text(busyAction == "disconnect" ? "Disconnecting…" : "Disconnect")
                        }
                        .buttonStyle(OffbeatPillButtonStyle(variant: .ghost, compact: true))
                        .disabled(busyAction != nil)
                    }
                } else {
                    HStack(spacing: 12) {
                        VStack(alignment: .leading, spacing: 5) {
                            Text("Client ID")
                                .font(.system(size: 12))
                                .foregroundStyle(OffbeatTheme.muted)
                            TextField("From strava.com/settings/api", text: $clientId)
                                .textFieldStyle(.roundedBorder)
                                .disabled(busyAction != nil)
                        }
                        VStack(alignment: .leading, spacing: 5) {
                            Text("Client Secret")
                                .font(.system(size: 12))
                                .foregroundStyle(OffbeatTheme.muted)
                            SecureField("Stored locally only", text: $clientSecret)
                                .textFieldStyle(.roundedBorder)
                                .disabled(busyAction != nil)
                        }
                    }

                    HStack(spacing: 10) {
                        Button {
                            connectStrava()
                        } label: {
                            HStack(spacing: 6) {
                                if busyAction == "connect" {
                                    ProgressView()
                                        .controlSize(.small)
                                        .colorScheme(colorScheme == .dark ? .light : .dark)
                                }
                                Text(busyAction == "connect" ? "Waiting for browser OAuth…" : "Connect Strava")
                            }
                        }
                        .buttonStyle(OffbeatPillButtonStyle(variant: .dark, compact: true))
                        .disabled(
                            busyAction != nil
                                || clientId.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                                || clientSecret.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                        )

                        if busyAction == "connect" {
                            Button("Cancel") {
                                authTask?.cancel()
                            }
                            .buttonStyle(OffbeatPillButtonStyle(variant: .ghost, compact: true))
                        }
                    }

                    Text("Set Authorization Callback Domain to 127.0.0.1 in your Strava API app. Connecting opens your browser to authorize locally.")
                        .font(.system(size: 12))
                        .foregroundStyle(OffbeatTheme.muted)
                }

                if let note = statusNote {
                    inlineBanner(note, tint: OffbeatTheme.green)
                }
                if let err = errorMessage {
                    inlineBanner(err, tint: OffbeatTheme.red)
                }
            }
            .padding(22)
        }
        .task(id: store.demoMode) {
            guard !store.demoMode else { return }
            await refreshStravaStatus()
            if let existing = store.stravaStatus?.clientId, clientId.isEmpty {
                clientId = existing
            }
        }
        .onDisappear {
            authTask?.cancel()
            authTask = nil
            clientSecret = ""
        }
    }

    private func stravaKV(_ label: String, _ value: String, mono: Bool) -> some View {
        VStack(spacing: 0) {
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                Text(label)
                    .font(.system(size: 13))
                    .foregroundStyle(OffbeatTheme.muted)
                    .frame(width: 78, alignment: .leading)
                Text(value)
                    .font(mono ? .system(size: 12.5, design: .monospaced) : .system(size: 13.5))
                    .foregroundStyle(OffbeatTheme.fg)
                    .lineLimit(1)
                Spacer(minLength: 0)
            }
            .padding(.vertical, 8)
            Rectangle().fill(OffbeatTheme.border).frame(height: 1)
        }
    }

    private func refreshStravaStatus() async {
        do {
            store.stravaStatus = try await store.cli.fetchStravaStatus()
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    private func connectStrava() {
        let cid = clientId.trimmingCharacters(in: .whitespacesAndNewlines)
        let csec = clientSecret.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !store.demoMode, !cid.isEmpty, !csec.isEmpty else { return }
        busyAction = "connect"
        errorMessage = nil
        statusNote = nil
        authTask?.cancel()
        authTask = Task {
            defer {
                busyAction = nil
                authTask = nil
            }
            do {
                _ = try await store.cli.runRaw(
                    args: ["strava", "auth", "--json"],
                    timeout: 190,
                    extraEnvironment: [
                        "STRAVA_CLIENT_ID": cid,
                        "STRAVA_CLIENT_SECRET": csec
                    ]
                )
                clientSecret = ""
                await refreshStravaStatus()
                let who = store.stravaStatus?.athleteName ?? "Strava"
                statusNote = "Connected as \(who)."
            } catch is CancellationError {
                statusNote = "Strava authorization cancelled."
            } catch OffbeatCLIError.cancelled {
                statusNote = "Strava authorization cancelled."
            } catch {
                errorMessage = error.localizedDescription
            }
        }
    }

    private func pullLabels() {
        guard !store.demoMode else { return }
        busyAction = "pull"
        errorMessage = nil
        statusNote = nil
        Task {
            defer { busyAction = nil }
            do {
                let data = try await store.cli.pullStravaLabels(days: 30)
                if let res = try? JSONDecoder().decode(PullLabelsResult.self, from: data) {
                    let matched = res.matched ?? 0
                    let activities = res.stravaActivities ?? 0
                    statusNote = "Matched \(matched) workout\(matched == 1 ? "" : "s") from \(activities) Strava activit\(activities == 1 ? "y" : "ies")."
                } else {
                    statusNote = "Pulled Strava activity labels for the last 30 days."
                }
                await store.refresh()
            } catch {
                errorMessage = error.localizedDescription
            }
        }
    }

    private func disconnectStrava() {
        guard !store.demoMode else { return }
        busyAction = "disconnect"
        errorMessage = nil
        statusNote = nil
        Task {
            defer { busyAction = nil }
            do {
                _ = try await store.cli.disconnectStrava()
                clientSecret = ""
                await refreshStravaStatus()
                statusNote = "Disconnected and removed local tokens."
            } catch {
                errorMessage = error.localizedDescription
            }
        }
    }
}

// MARK: - Shared Inline Banner

private func inlineBanner(_ text: String, tint: Color) -> some View {
    Text(text)
        .font(.system(size: 12.5))
        .foregroundStyle(tint == OffbeatTheme.yellow ? OffbeatTheme.fg : tint)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 12)
        .padding(.vertical, 9)
        .background(
            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                .fill(tint.opacity(0.08))
        )
        .overlay(
            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                .strokeBorder(tint.opacity(0.28), lineWidth: 1)
        )
}
