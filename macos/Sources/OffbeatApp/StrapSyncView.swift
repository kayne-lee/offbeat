import AppKit
import SwiftUI
import OffbeatCore

struct StrapSyncView: View {
    @Bindable var store: AppStore
    @Environment(\.colorScheme) private var colorScheme
    @State private var showSetupGuide = false

    var body: some View {
        OffbeatPageContainer {
            // Section header + Guided Setup CTA
            HStack(alignment: .bottom, spacing: 20) {
                VStack(alignment: .leading, spacing: 8) {
                    Text("Strap & Data")
                        .font(.system(size: 36, weight: .regular))
                        .tracking(-1.2)
                        .foregroundStyle(OffbeatTheme.fg)
                    Text("Bluetooth strap status, live heart rate, local SQLite storage, and data tools.")
                        .font(.system(size: 16))
                        .foregroundStyle(OffbeatTheme.body)
                }

                Spacer(minLength: 16)

                Button {
                    showSetupGuide = true
                } label: {
                    HStack(spacing: 6) {
                        Image(systemName: "checklist")
                            .font(.system(size: 12.5, weight: .medium))
                        Text("Open setup guide")
                    }
                }
                .buttonStyle(OffbeatPillButtonStyle(variant: .ghost, compact: true))
            }

            // Row 1: Strap connection + Live heart rate (mutually exclusive via activeStrapOp)
            let cols = [GridItem(.flexible(), spacing: 20), GridItem(.flexible(), spacing: 20)]
            LazyVGrid(columns: cols, alignment: .leading, spacing: 20) {
                strapPanel
                LiveHeartRatePanel(store: store)
            }

            // Row 2: Local Database, Sync Schedule & CLI Invocation (full width for long paths)
            databasePanel

            // Row 3: Data Tools (2x2 balanced grid)
            LazyVGrid(columns: cols, alignment: .leading, spacing: 20) {
                WhoopImportPanel(store: store)
                ExportBackupPanel(store: store)
                RecoveryModelPanel(store: store)
                StravaPanel(store: store)
            }
        }
        .sheet(isPresented: $showSetupGuide) {
            SetupGuideView(store: store)
        }
    }

    // MARK: - WHOOP Strap Panel

    private var strapPanel: some View {
        let strap = store.status?.strap

        return OffbeatPanel(
            title: "WHOOP Strap",
            right: {
                HStack(spacing: 7) {
                    Circle()
                        .fill(connectionDotColor)
                        .frame(width: 7, height: 7)
                    Text(connectionText)
                        .font(.system(size: 12, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.body)
                }
            }
        ) {
            VStack(alignment: .leading, spacing: 16) {
                // 2x2 hairline KV grid
                VStack(spacing: 0) {
                    HStack(spacing: 0) {
                        kvCell("Device", strap?.name ?? (store.demoMode ? "WHOOP 5.0 (Demo)" : "Not checked"))
                        Rectangle().fill(OffbeatTheme.border).frame(width: 1)
                        kvCell("Battery", strap?.batteryPct.map { "\(Int($0.rounded()))%" } ?? "-", leadingPad: true)
                    }
                    Rectangle().fill(OffbeatTheme.border).frame(height: 1)
                    HStack(spacing: 0) {
                        kvCell("Firmware", strap?.firmware ?? "-")
                        Rectangle().fill(OffbeatTheme.border).frame(width: 1)
                        kvCell(
                            "Unsynced",
                            strap?.unsyncedHours.map { String(format: "%.1f h", $0) } ?? "-",
                            sub: strap?.memoryDays.map { "holds ~\($0)d" },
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

                // Single-owner strap busy indicator
                if let op = store.activeStrapOp {
                    HStack(spacing: 8) {
                        ProgressView().controlSize(.small)
                        Text("Strap busy: \(op.displayLabel)\(op == .live ? " — stop live heart rate to sync or check." : "…")")
                            .font(.system(size: 12.5))
                            .foregroundStyle(OffbeatTheme.accent)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 12)
                    .padding(.vertical, 8)
                    .background(
                        RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                            .fill(OffbeatTheme.accentSoft)
                    )
                }

                // Error-code-specific pairing help or sync status notice (deduplicate Live HR failures)
                if let err = store.lastError, store.livePhase != "failed" {
                    PairingHelpView(code: store.lastErrorCode, message: err, retryLabel: "Sync now")
                } else if let msg = (store.isSyncing ? store.syncProgressMessage : store.lastSyncMessage) {
                    noticeBox(msg, tint: OffbeatTheme.muted)
                }

                // Primary strap actions + Run Doctor
                HStack(spacing: 8) {
                    Button {
                        if store.livePhase == "failed" { store.livePhase = nil }
                        Task { await store.syncNow() }
                    } label: {
                        HStack(spacing: 7) {
                            if store.isSyncing {
                                ProgressView()
                                    .controlSize(.small)
                                    .colorScheme(colorScheme == .dark ? .light : .dark)
                            }
                            Text(store.isSyncing ? "Syncing…" : "Sync now")
                        }
                    }
                    .buttonStyle(OffbeatPillButtonStyle(variant: .dark, compact: true))
                    .disabled(store.isStrapBusy)

                    Button {
                        if store.livePhase == "failed" { store.livePhase = nil }
                        Task { await store.checkStrapOnline() }
                    } label: {
                        HStack(spacing: 6) {
                            if store.activeStrapOp == .status {
                                ProgressView().controlSize(.small)
                            }
                            Text(store.activeStrapOp == .status ? "Checking…" : "Check strap")
                        }
                    }
                    .buttonStyle(OffbeatPillButtonStyle(variant: .ghost, compact: true))
                    .disabled(store.isLoading || store.isStrapBusy)

                    Button {
                        if store.livePhase == "failed" { store.livePhase = nil }
                        Task { await store.runDoctor(noBluetooth: false) }
                    } label: {
                        HStack(spacing: 6) {
                            if store.activeStrapOp == .doctor {
                                ProgressView().controlSize(.small)
                            }
                            Text(store.activeStrapOp == .doctor ? "Running…" : "Run Doctor")
                        }
                    }
                    .buttonStyle(OffbeatPillButtonStyle(variant: .ghost, compact: true))
                    .disabled(store.demoMode || store.isStrapBusy)
                    .help(store.demoMode ? "Turn off Demo Mode to run local diagnostics" : "Check Python CLI, database, and Bluetooth readiness")
                }

                if let report = store.doctorReport {
                    doctorResultsView(report)
                }
            }
            .padding(22)
        }
    }

    private func doctorResultsView(_ report: DoctorDocument) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("Doctor checks")
                    .font(.system(size: 12.5, weight: .medium))
                    .foregroundStyle(OffbeatTheme.fg)
                OffbeatMonoBadge(text: report.ok ? "ready" : "issues found", accented: report.ok)
                Spacer()
                Button("Clear") {
                    store.doctorReport = nil
                }
                .buttonStyle(.plain)
                .font(.system(size: 12))
                .foregroundStyle(OffbeatTheme.muted)
            }

            VStack(alignment: .leading, spacing: 6) {
                ForEach(report.checks) { check in
                    HStack(alignment: .top, spacing: 8) {
                        Circle()
                            .fill(doctorStatusColor(check.status))
                            .frame(width: 7, height: 7)
                            .padding(.top, 5)
                        VStack(alignment: .leading, spacing: 2) {
                            HStack(spacing: 6) {
                                Text(check.id)
                                    .font(.system(size: 11.5, weight: .medium, design: .monospaced))
                                    .foregroundStyle(OffbeatTheme.fg)
                                Text(check.message)
                                    .font(.system(size: 12.5))
                                    .foregroundStyle(OffbeatTheme.body)
                            }
                            if let fix = check.fix, !fix.isEmpty {
                                Text("Fix: \(fix)")
                                    .font(.system(size: 12))
                                    .foregroundStyle(OffbeatTheme.muted)
                            }
                        }
                    }
                }
            }
        }
        .padding(12)
        .background(
            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                .fill(OffbeatTheme.surface2)
        )
        .overlay(
            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                .strokeBorder(OffbeatTheme.hairline, lineWidth: 1)
        )
    }

    private func doctorStatusColor(_ status: String) -> Color {
        switch status.lowercased() {
        case "ok", "pass": return OffbeatTheme.green
        case "warn", "warning": return OffbeatTheme.yellow
        case "fail", "error": return OffbeatTheme.red
        default: return OffbeatTheme.muted
        }
    }

    // MARK: - Local Database, Schedule & Demo Mode Panel

    private var databasePanel: some View {
        let db = store.status?.database

        return OffbeatPanel(
            title: "Local Database & Sync Schedule",
            right: {
                OffbeatMonoBadge(text: store.demoMode ? "demo" : "sqlite")
            }
        ) {
            VStack(alignment: .leading, spacing: 0) {
                TimelineView(.periodic(from: .now, by: 30)) { context in
                    VStack(spacing: 0) {
                        kvRow("Last sync", Formatters.relativeISO(db?.lastSync, now: context.date), mono: true, tooltip: db?.lastSync)
                        kvRow("Next sync", formattedNextSync(now: context.date), mono: true)
                    }
                }
                kvRow("Path", db?.path ?? OffbeatCLI.defaultDatabasePath(), mono: true, selectable: true)
                kvRow("CLI", store.resolvedInvocation, mono: true, selectable: true)

                if let counts = db?.counts {
                    kvRow(
                        "Records",
                        "\(Formatters.integer(counts.biometricRecords)) biometrics · \(Formatters.integer(counts.syncs)) syncs · \(Formatters.integer(counts.whoopCycles)) imported days",
                        mono: true
                    )
                }

                // Auto-sync interval + Demo Mode controls
                HStack(spacing: 24) {
                    HStack(spacing: 12) {
                        VStack(alignment: .leading, spacing: 3) {
                            Text("Background Auto-Sync")
                                .font(.system(size: 14, weight: .medium))
                                .foregroundStyle(OffbeatTheme.fg)
                            Text("Syncs automatically while Offbeat is open.")
                                .font(.system(size: 12.5))
                                .foregroundStyle(OffbeatTheme.muted)
                        }
                        Spacer(minLength: 8)
                        Picker("Auto-sync", selection: $store.autoSyncInterval) {
                            ForEach(AutoSyncInterval.allCases) { interval in
                                Text(interval.label).tag(interval)
                            }
                        }
                        .labelsHidden()
                        .frame(width: 140)
                    }
                    .frame(maxWidth: .infinity)

                    Rectangle()
                        .fill(OffbeatTheme.border)
                        .frame(width: 1, height: 36)

                    HStack(spacing: 12) {
                        VStack(alignment: .leading, spacing: 3) {
                            Text("Demo Mode")
                                .font(.system(size: 14, weight: .medium))
                                .foregroundStyle(OffbeatTheme.fg)
                            Text("Explore synthetic 90-day data without a strap.")
                                .font(.system(size: 12.5))
                                .foregroundStyle(OffbeatTheme.muted)
                        }
                        Spacer(minLength: 8)
                        Toggle("Demo Mode", isOn: $store.demoMode)
                            .labelsHidden()
                            .toggleStyle(.switch)
                    }
                    .frame(maxWidth: .infinity)
                }
                .padding(.top, 16)
            }
            .padding(22)
        }
    }

    // MARK: - Helpers

    private func formattedNextSync(now: Date) -> String {
        if store.demoMode { return "Paused (Demo Mode)" }
        if store.isSyncing { return "Syncing…" }
        if store.autoSyncInterval == .off { return "Off" }
        guard let next = store.nextSyncAt else { return "Scheduled (\(store.autoSyncInterval.label))" }
        if next <= now { return "Due now" }
        let iso = ISO8601DateFormatter().string(from: next)
        let rel = Formatters.relativeISO(iso, now: now)
        let clock = next.formatted(date: .omitted, time: .shortened)
        return "\(rel) (\(clock))"
    }

    private var connectionDotColor: Color {
        if store.isStrapBusy { return OffbeatTheme.accent }
        if store.lastError != nil { return OffbeatTheme.red }
        if store.status?.strap != nil { return OffbeatTheme.green }
        return OffbeatTheme.muted
    }

    private var connectionText: String {
        if let op = store.activeStrapOp { return op.rawValue }
        if store.lastError != nil { return "error" }
        if store.demoMode { return "simulated" }
        if store.status?.strap != nil { return "ready" }
        return "idle"
    }

    private func kvCell(_ label: String, _ value: String, sub: String? = nil, leadingPad: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label)
                .font(.system(size: 12.5))
                .foregroundStyle(OffbeatTheme.muted)
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(value)
                    .font(.system(size: 18, weight: .regular))
                    .monospacedDigit()
                    .foregroundStyle(OffbeatTheme.fg)
                    .lineLimit(1)
                if let sub {
                    Text(sub)
                        .font(.system(size: 11.5, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.muted)
                        .lineLimit(1)
                }
            }
        }
        .padding(.vertical, 12)
        .padding(.leading, leadingPad ? 16 : 0)
        .padding(.trailing, 12)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func kvRow(
        _ label: String,
        _ value: String,
        mono: Bool = false,
        tooltip: String? = nil,
        selectable: Bool = false
    ) -> some View {
        VStack(spacing: 0) {
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                Text(label)
                    .font(.system(size: 13))
                    .foregroundStyle(OffbeatTheme.muted)
                    .frame(width: 84, alignment: .leading)
                Group {
                    if selectable {
                        Text(value).textSelection(.enabled)
                    } else {
                        Text(value)
                    }
                }
                .font(mono ? .system(size: 12.5, design: .monospaced) : .system(size: 13.5))
                .foregroundStyle(OffbeatTheme.fg)
                .lineLimit(1)
                .truncationMode(.middle)
                .help(tooltip ?? value)
                Spacer(minLength: 0)
            }
            .padding(.vertical, 10)

            Rectangle()
                .fill(OffbeatTheme.border)
                .frame(height: 1)
        }
    }

    private func noticeBox(_ text: String, tint: Color) -> some View {
        Text(text)
            .font(.system(size: 13))
            .foregroundStyle(tint == OffbeatTheme.red ? OffbeatTheme.red : OffbeatTheme.body)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 13)
            .padding(.vertical, 10)
            .background(
                RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                    .fill(tint == OffbeatTheme.red ? OffbeatTheme.red.opacity(0.08) : OffbeatTheme.surface2)
            )
            .overlay(
                RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                    .strokeBorder(tint == OffbeatTheme.red ? OffbeatTheme.red.opacity(0.28) : OffbeatTheme.hairline, lineWidth: 1)
            )
    }
}

// MARK: - StrapOperation Human Label

extension StrapOperation {
    var displayLabel: String {
        switch self {
        case .sync: return "a sync"
        case .status: return "a strap check"
        case .live: return "live heart rate"
        case .alarm: return "the haptic alarm"
        case .doctor: return "diagnostics"
        }
    }
}

// MARK: - Actionable Pairing Help (shared by StrapSyncView, LiveHeartRatePanel, SetupGuideView)

struct PairingHelpView: View {
    let code: String?
    let message: String
    var retryLabel: String = "Sync now"

    @State private var showDetails = false

    private struct Guidance {
        let title: String
        let steps: [String]
        let footnote: String?
        let settingsURL: String?
    }

    private var guidance: Guidance? {
        switch code {
        case "strap_not_paired":
            return Guidance(
                title: "This Mac isn't paired with the strap yet.",
                steps: [
                    "Free it from your phone: turn off Bluetooth on your phone, or quit the WHOOP app (and NOOP).",
                    "Put it in pairing mode: take the strap off, wait for the green lights underneath to go out, and place it on its charger until it flashes blue (tap the top a few times if it doesn't).",
                    "While it flashes blue, click \(retryLabel). macOS pairs in the background without a prompt; Offbeat retries for 45 seconds."
                ],
                footnote: "Never flashes blue? Unpair in the WHOOP app (Device Settings → Advanced). Listed in System Settings → Bluetooth? Choose Forget This Device and repeat step 2.",
                settingsURL: nil
            )
        case "strap_not_found":
            return Guidance(
                title: "Couldn't find the strap nearby.",
                steps: [
                    "The strap talks to one device at a time: turn off Bluetooth on your phone, or quit the WHOOP app and NOOP.",
                    "Keep the strap close to this Mac, on your wrist or on its charger.",
                    "Click \(retryLabel) again."
                ],
                footnote: nil,
                settingsURL: nil
            )
        case "bluetooth_off":
            return Guidance(
                title: "Bluetooth is turned off.",
                steps: [
                    "Turn Bluetooth on in Control Center or System Settings → Bluetooth.",
                    "Click \(retryLabel) again."
                ],
                footnote: nil,
                settingsURL: "x-apple.systempreferences:com.apple.BluetoothSettings"
            )
        case "bluetooth_denied":
            return Guidance(
                title: "Offbeat isn't allowed to use Bluetooth.",
                steps: [
                    "Open System Settings → Privacy & Security → Bluetooth and enable Offbeat (or the terminal running the CLI).",
                    "Quit and reopen Offbeat, then click \(retryLabel)."
                ],
                footnote: nil,
                settingsURL: "x-apple.systempreferences:com.apple.preference.security?Privacy_Bluetooth"
            )
        case "sigabrt":
            return Guidance(
                title: "macOS blocked Bluetooth permission (Abort trap: 6).",
                steps: [
                    "Allow Offbeat under System Settings → Privacy & Security → Bluetooth.",
                    "If running from a dev build or CLI, run `offbeat status` once from Terminal.app so macOS can show the Bluetooth prompt.",
                    "Quit and reopen Offbeat, then click \(retryLabel)."
                ],
                footnote: nil,
                settingsURL: "x-apple.systempreferences:com.apple.preference.security?Privacy_Bluetooth"
            )
        default:
            return nil
        }
    }

    var body: some View {
        if let g = guidance {
            VStack(alignment: .leading, spacing: 8) {
                Text(g.title)
                    .font(.system(size: 13.5, weight: .semibold))
                    .foregroundStyle(OffbeatTheme.fg)

                VStack(alignment: .leading, spacing: 5) {
                    ForEach(Array(g.steps.enumerated()), id: \.offset) { idx, step in
                        HStack(alignment: .top, spacing: 6) {
                            Text("\(idx + 1).")
                                .font(.system(size: 12.5, weight: .medium, design: .monospaced))
                                .foregroundStyle(OffbeatTheme.muted)
                            Text(step)
                                .font(.system(size: 12.5))
                                .foregroundStyle(OffbeatTheme.body)
                        }
                    }
                }

                if let footnote = g.footnote {
                    Text(footnote)
                        .font(.system(size: 12))
                        .foregroundStyle(OffbeatTheme.muted)
                }

                HStack(spacing: 12) {
                    if let settingsURL = g.settingsURL {
                        Button("Open Bluetooth Settings") {
                            if let url = URL(string: settingsURL) {
                                NSWorkspace.shared.open(url)
                            }
                        }
                        .buttonStyle(OffbeatPillButtonStyle(variant: .ghost, compact: true))
                    }

                    Button(showDetails ? "Hide details" : "Details") {
                        showDetails.toggle()
                    }
                    .buttonStyle(.plain)
                    .font(.system(size: 12, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
                }

                if showDetails {
                    Text(message)
                        .font(.system(size: 11.5, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.body)
                        .textSelection(.enabled)
                        .padding(8)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(RoundedRectangle(cornerRadius: 6).fill(OffbeatTheme.surface))
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(13)
            .background(
                RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                    .fill(OffbeatTheme.yellow.opacity(0.09))
            )
            .overlay(
                RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                    .strokeBorder(OffbeatTheme.yellow.opacity(0.32), lineWidth: 1)
            )
        } else {
            Text(message)
                .font(.system(size: 13))
                .foregroundStyle(OffbeatTheme.red)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 13)
                .padding(.vertical, 10)
                .background(
                    RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                        .fill(OffbeatTheme.red.opacity(0.08))
                )
                .overlay(
                    RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                        .strokeBorder(OffbeatTheme.red.opacity(0.28), lineWidth: 1)
                )
        }
    }
}
