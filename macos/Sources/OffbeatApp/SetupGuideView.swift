import SwiftUI
import OffbeatCore

struct SetupGuideView: View {
    @Bindable var store: AppStore
    @Environment(\.dismiss) private var dismiss
    @Environment(\.colorScheme) private var colorScheme

    @AppStorage("offbeat.setup.phone") private var phoneDone = false
    @AppStorage("offbeat.setup.blue") private var blueDone = false
    @AppStorage("offbeat.setup.skipImport") private var skipImport = false
    @State private var importExpanded = false
    @State private var bluePulse = false

    private var hasSynced: Bool {
        !store.demoMode && store.status?.database?.lastSync != nil
    }

    private var isPaired: Bool {
        (!store.demoMode && store.status?.strap != nil) || hasSynced
    }

    private var importedCycles: Int {
        store.demoMode ? 0 : (store.status?.database?.counts?.whoopCycles ?? 0)
    }

    private var importDone: Bool {
        importedCycles > 0 || skipImport
    }

    private var stepDoneStates: [Bool] {
        [phoneDone, blueDone, isPaired, hasSynced, importDone]
    }

    private var currentStep: Int? {
        stepDoneStates.firstIndex(of: false)
    }

    private var allDone: Bool {
        currentStep == nil
    }

    var body: some View {
        VStack(spacing: 0) {
            // Sheet header bar
            HStack(spacing: 12) {
                OffbeatMark(size: 20)
                Text("Set up your strap")
                    .font(.system(size: 15, weight: .medium))
                    .foregroundStyle(OffbeatTheme.fg)
                Spacer()
                Button(allDone ? "Finish" : "Close") {
                    dismiss()
                }
                .buttonStyle(OffbeatPillButtonStyle(variant: .ghost, compact: true))
                .keyboardShortcut(.cancelAction)
            }
            .padding(.horizontal, 24)
            .frame(height: 54)
            .background(OffbeatTheme.surface)

            Rectangle().fill(OffbeatTheme.border).frame(height: 1)

            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(allDone ? "You're set up." : "Five steps, about five minutes.")
                            .font(.system(size: 28, weight: .regular))
                            .tracking(-0.9)
                            .foregroundStyle(OffbeatTheme.fg)
                        Text(
                            allDone
                                ? "Sync once a day or let hourly background sync keep your nights up to date. The strap holds about three weeks of history."
                                : "Steps this Mac can see (pairing, syncing, importing) update automatically; tick off the physical steps as you go."
                        )
                        .font(.system(size: 14.5))
                        .foregroundStyle(OffbeatTheme.body)
                    }

                    if store.demoMode {
                        HStack(spacing: 12) {
                            Text("Demo Mode is currently on. Turn it off to pair, sync, and import into your real database.")
                                .font(.system(size: 13))
                                .foregroundStyle(OffbeatTheme.body)
                            Spacer(minLength: 8)
                            Button("Turn off Demo Mode") {
                                store.demoMode = false
                            }
                            .buttonStyle(OffbeatPillButtonStyle(variant: .dark, compact: true))
                        }
                        .padding(14)
                        .background(
                            RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                                .fill(OffbeatTheme.accentSoft)
                        )
                    }

                    VStack(spacing: 12) {
                        stepRow(
                            index: 0,
                            title: "Free the strap from your phone",
                            done: phoneDone,
                            doneText: "Phone disconnected or WHOOP app quit.",
                            onUndo: { phoneDone = false }
                        ) {
                            Text("The strap talks to one device at a time. Turn off Bluetooth on your phone, or quit the WHOOP app (and NOOP). Deleting the app isn't enough — the strap still remembers the phone.")
                                .font(.system(size: 13.5))
                                .foregroundStyle(OffbeatTheme.body)

                            if currentStep == 0 {
                                Button("Done") { phoneDone = true }
                                    .buttonStyle(OffbeatPillButtonStyle(variant: .ghost, compact: true))
                            }
                        }

                        stepRow(
                            index: 1,
                            title: "Put it on the charger until it flashes blue",
                            done: blueDone,
                            doneText: "Strap is in blue-flash pairing mode.",
                            onUndo: { blueDone = false }
                        ) {
                            HStack(alignment: .top, spacing: 8) {
                                Circle()
                                    .fill(OffbeatTheme.accent)
                                    .frame(width: 8, height: 8)
                                    .opacity(bluePulse ? 1.0 : 0.25)
                                    .padding(.top, 5)
                                    .animation(.easeInOut(duration: 0.7).repeatForever(autoreverses: true), value: bluePulse)
                                    .accessibilityHidden(true)
                                Text("Take the strap off, wait for the green lights underneath to go out, and slide on its charger. It's ready when the LED flashes blue — tap the top a few times if it doesn't.")
                                    .font(.system(size: 13.5))
                                    .foregroundStyle(OffbeatTheme.body)
                            }

                            if currentStep == 1 {
                                Button("It's flashing blue") { blueDone = true }
                                    .buttonStyle(OffbeatPillButtonStyle(variant: .ghost, compact: true))
                            }
                        }

                        stepRow(
                            index: 2,
                            title: "Pair & check connection with this Mac",
                            done: isPaired,
                            doneText: pairedDoneText,
                            onUndo: nil
                        ) {
                            Text("While it flashes blue, check the connection. macOS pairs in the background without a prompt; Offbeat retries for 45 seconds.")
                                .font(.system(size: 13.5))
                                .foregroundStyle(OffbeatTheme.body)

                            if currentStep == 2 {
                                Button {
                                    if store.livePhase == "failed" { store.livePhase = nil }
                                    Task { await store.checkStrapOnline() }
                                } label: {
                                    HStack(spacing: 6) {
                                        if store.activeStrapOp == .status {
                                            ProgressView()
                                                .controlSize(.small)
                                                .colorScheme(colorScheme == .dark ? .light : .dark)
                                        }
                                        Text(store.activeStrapOp == .status ? "Connecting…" : "Check connection")
                                    }
                                }
                                .buttonStyle(OffbeatPillButtonStyle(variant: .dark, compact: true))
                                .disabled(store.demoMode || store.isStrapBusy)

                                if store.demoMode {
                                    Text("Turn off Demo Mode above to pair and check your strap.")
                                        .font(.system(size: 12.5))
                                        .foregroundStyle(OffbeatTheme.muted)
                                }

                                if let err = store.lastError, store.livePhase != "failed", store.activeStrapOp == nil {
                                    PairingHelpView(code: store.lastErrorCode, message: err, retryLabel: "Check connection")
                                }
                            }
                        }

                        stepRow(
                            index: 3,
                            title: "First sync",
                            done: hasSynced,
                            doneText: "Last synced \(Formatters.relativeISO(store.status?.database?.lastSync)).",
                            onUndo: nil
                        ) {
                            Text("Downloads what the strap has stored, up to about three weeks. The first sync can take a few minutes; keep the strap close to your Mac.")
                                .font(.system(size: 13.5))
                                .foregroundStyle(OffbeatTheme.body)

                            if currentStep == 3 {
                                Button {
                                    if store.livePhase == "failed" { store.livePhase = nil }
                                    Task { await store.syncNow() }
                                } label: {
                                    HStack(spacing: 6) {
                                        if store.isSyncing {
                                            ProgressView()
                                                .controlSize(.small)
                                                .colorScheme(colorScheme == .dark ? .light : .dark)
                                        }
                                        Text(store.isSyncing ? "Syncing…" : "Sync now")
                                    }
                                }
                                .buttonStyle(OffbeatPillButtonStyle(variant: .dark, compact: true))
                                .disabled(store.demoMode || store.isStrapBusy)

                                if store.demoMode {
                                    Text("Turn off Demo Mode above to run your first real sync.")
                                        .font(.system(size: 12.5))
                                        .foregroundStyle(OffbeatTheme.muted)
                                } else if let msg = (store.isSyncing ? store.syncProgressMessage : store.lastSyncMessage), store.lastError == nil {
                                    Text(msg)
                                        .font(.system(size: 12.5))
                                        .foregroundStyle(OffbeatTheme.muted)
                                }

                                if let err = store.lastError, store.livePhase != "failed", !store.isSyncing {
                                    PairingHelpView(code: store.lastErrorCode, message: err, retryLabel: "Sync now")
                                }
                            }
                        }

                        // Step 5: Always expandable even while Steps 1-4 are incomplete
                        stepRow(
                            index: 4,
                            title: "Import your WHOOP history (optional)",
                            done: importDone,
                            doneText: importedCycles > 0
                                ? "\(Formatters.integer(importedCycles)) days imported."
                                : "Skipped. You can import anytime under Strap & Data.",
                            onUndo: importedCycles == 0 && skipImport ? { skipImport = false } : nil
                        ) {
                            Text("If you asked WHOOP for a data export before your membership ended, drop my_whoop_data_….zip here. Those nights immediately seed your recovery baseline.")
                                .font(.system(size: 13.5))
                                .foregroundStyle(OffbeatTheme.body)

                            let isCurrent = currentStep == 4
                            if !isCurrent && !importDone {
                                Button(importExpanded ? "Hide import" : "Import WHOOP export now") {
                                    withAnimation(.easeOut(duration: 0.16)) {
                                        importExpanded.toggle()
                                    }
                                }
                                .buttonStyle(OffbeatPillButtonStyle(variant: .ghost, compact: true))
                            }

                            if isCurrent || (!importDone && importExpanded) {
                                WhoopImportDropzone(store: store, compact: true)
                                HStack(spacing: 10) {
                                    Button("Skip for now") {
                                        skipImport = true
                                    }
                                    .buttonStyle(OffbeatPillButtonStyle(variant: .ghost, compact: true))
                                }
                            }
                        }
                    }
                }
                .padding(24)
            }
            .background(OffbeatTheme.bg)
        }
        .frame(width: 680, height: 680)
        .onAppear { bluePulse = true }
    }

    private var pairedDoneText: String {
        if let strap = store.status?.strap {
            let name = strap.name ?? "WHOOP strap"
            let bat = strap.batteryPct.map { ", battery \(Int($0.rounded()))%" } ?? ""
            return "Reached \(name)\(bat)."
        }
        return "Paired: this Mac has synced with the strap."
    }

    private func stepRow<Content: View>(
        index: Int,
        title: String,
        done: Bool,
        doneText: String,
        onUndo: (() -> Void)?,
        @ViewBuilder content: () -> Content
    ) -> some View {
        let isCurrent = currentStep == index
        return HStack(alignment: .top, spacing: 14) {
            ZStack {
                Circle()
                    .fill(done ? OffbeatTheme.green : (isCurrent ? OffbeatTheme.fg : OffbeatTheme.surface2))
                    .frame(width: 26, height: 26)
                if done {
                    Image(systemName: "checkmark")
                        .font(.system(size: 11.5, weight: .bold))
                        .foregroundStyle(Color.white)
                } else {
                    Text("\(index + 1)")
                        .font(.system(size: 12.5, weight: .medium, design: .monospaced))
                        .foregroundStyle(isCurrent ? OffbeatTheme.bg : OffbeatTheme.muted)
                }
            }
            .padding(.top, 2)

            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 8) {
                    Text(title)
                        .font(.system(size: 15, weight: .medium))
                        .foregroundStyle(OffbeatTheme.fg)
                    if isCurrent {
                        OffbeatMonoBadge(text: "current", accented: true)
                    }
                    Spacer(minLength: 0)
                    if done, let onUndo {
                        Button("Undo", action: onUndo)
                            .buttonStyle(.plain)
                            .font(.system(size: 12.5))
                            .foregroundStyle(OffbeatTheme.muted)
                    }
                }

                if done {
                    Text(doneText)
                        .font(.system(size: 13))
                        .foregroundStyle(OffbeatTheme.green)
                } else {
                    content()
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(16)
        .background(
            RoundedRectangle(cornerRadius: OffbeatTheme.panelRadius, style: .continuous)
                .fill(OffbeatTheme.surface)
        )
        .overlay(
            RoundedRectangle(cornerRadius: OffbeatTheme.panelRadius, style: .continuous)
                .strokeBorder(isCurrent ? OffbeatTheme.accent.opacity(0.45) : OffbeatTheme.border, lineWidth: 1)
        )
    }
}
