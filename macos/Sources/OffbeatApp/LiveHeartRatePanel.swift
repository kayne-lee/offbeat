import Charts
import SwiftUI
import OffbeatCore

struct LiveHeartRatePanel: View {
    @Bindable var store: AppStore
    @State private var pulseExpanded = false

    private struct LivePoint: Identifiable {
        let id: Int
        let date: Date
        let bpm: Int
    }

    private var isLiveActive: Bool { store.activeStrapOp == .live }
    private var busyByOther: Bool { store.activeStrapOp != nil && store.activeStrapOp != .live }
    private var isStreaming: Bool { isLiveActive && store.livePhase == "streaming" }
    private var isBeating: Bool { isStreaming && store.liveBPM != nil }

    private var rollingPoints: [LivePoint] {
        guard isLiveActive else { return [] }
        let valid = store.liveEvents.compactMap { ev -> (Double, Int)? in
            guard let t = ev.t, let bpm = ev.bpm else { return nil }
            return (t, bpm)
        }
        guard let latestT = valid.last?.0 else { return [] }
        let cutoff = latestT - 120.0
        return valid
            .filter { $0.0 >= cutoff }
            .enumerated()
            .map { idx, item in
                LivePoint(id: idx, date: Date(timeIntervalSince1970: item.0), bpm: item.1)
            }
    }

    private var latestRR: [Int] {
        guard isLiveActive else { return [] }
        return store.liveEvents.last?.rrMs ?? []
    }

    private var phaseLabel: String {
        switch store.livePhase {
        case "connecting": return "Connecting to strap…"
        case "streaming": return store.demoMode ? "Streaming simulated signal" : "Streaming from strap"
        case "failed": return "Couldn't start"
        case "stopped": return "Stopped"
        default: return "Off"
        }
    }

    var body: some View {
        OffbeatPanel(
            title: "Live Heart Rate",
            right: {
                if store.demoMode {
                    OffbeatMonoBadge(text: "simulated", accented: true)
                } else {
                    HStack(spacing: 6) {
                        Circle()
                            .fill(isStreaming ? OffbeatTheme.green : (isLiveActive ? OffbeatTheme.accent : OffbeatTheme.muted))
                            .frame(width: 7, height: 7)
                        Text(isStreaming ? "live" : (isLiveActive ? "connecting" : "idle"))
                            .font(.system(size: 12, design: .monospaced))
                            .foregroundStyle(OffbeatTheme.body)
                    }
                }
            }
        ) {
            VStack(alignment: .leading, spacing: 16) {
                headerReadout
                rollingChart
                controlsRow
            }
            .padding(22)
        }
        .onAppear {
            if isBeating { pulseExpanded = true }
        }
        .onChange(of: isBeating) { _, beating in
            pulseExpanded = beating
        }
        .onChange(of: store.demoMode) { _, _ in
            if store.activeStrapOp == .live {
                store.stopLiveHR()
            }
        }
        .onDisappear {
            if store.activeStrapOp == .live {
                store.stopLiveHR()
            }
        }
    }

    private var headerReadout: some View {
        HStack(alignment: .center, spacing: 14) {
            ZStack {
                Circle()
                    .fill(OffbeatTheme.red.opacity(isBeating ? 0.22 : 0))
                    .frame(width: 24, height: 24)
                    .scaleEffect(isBeating && pulseExpanded ? 1.35 : 0.75)
                    .opacity(isBeating ? (pulseExpanded ? 0.15 : 0.75) : 0)
                    .animation(
                        isBeating
                            ? .easeInOut(duration: pulseDuration).repeatForever(autoreverses: true)
                            : .default,
                        value: pulseExpanded
                    )
                Circle()
                    .fill(isBeating ? OffbeatTheme.red : OffbeatTheme.muted.opacity(0.45))
                    .frame(width: 10, height: 10)
            }
            .frame(width: 26, height: 26)
            .accessibilityHidden(true)

            HStack(alignment: .firstTextBaseline, spacing: 4) {
                Text(isLiveActive ? (store.liveBPM.map(String.init) ?? "-") : "-")
                    .font(.system(size: 36, weight: .regular))
                    .tracking(-1.2)
                    .monospacedDigit()
                    .foregroundStyle(OffbeatTheme.fg)
                Text("bpm")
                    .font(.system(size: 14))
                    .foregroundStyle(OffbeatTheme.muted)
            }

            Spacer(minLength: 8)

            VStack(alignment: .trailing, spacing: 3) {
                Text(phaseLabel)
                    .font(.system(size: 12.5))
                    .foregroundStyle(OffbeatTheme.body)
                if !latestRR.isEmpty {
                    Text("R-R \(latestRR.map(String.init).joined(separator: " ")) ms")
                        .font(.system(size: 11.5, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.muted)
                }
            }
        }
    }

    @ViewBuilder
    private var rollingChart: some View {
        let points = rollingPoints
        if points.count < 2 {
            ZStack {
                RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                    .fill(OffbeatTheme.surface2)
                    .overlay(
                        RoundedRectangle(cornerRadius: OffbeatTheme.innerCardRadius, style: .continuous)
                            .strokeBorder(OffbeatTheme.hairline, lineWidth: 1)
                    )
                Text(isLiveActive ? "Waiting for heart rate samples…" : "The last two minutes appear here.")
                    .font(.system(size: 13))
                    .foregroundStyle(OffbeatTheme.muted)
            }
            .frame(height: 150)
        } else {
            let latestDate = points.last!.date
            let startDate = latestDate.addingTimeInterval(-120)
            let bpms = points.map(\.bpm)
            let lo = max(30, ((bpms.min() ?? 50) - 5) / 5 * 5)
            let hi = (((bpms.max() ?? 100) + 9) / 5) * 5

            Chart {
                ForEach(points) { pt in
                    AreaMark(
                        x: .value("Time", pt.date),
                        yStart: .value("Baseline", lo),
                        yEnd: .value("BPM", pt.bpm)
                    )
                    .foregroundStyle(
                        LinearGradient(
                            colors: [OffbeatTheme.accent.opacity(0.16), OffbeatTheme.accent.opacity(0.0)],
                            startPoint: .top,
                            endPoint: .bottom
                        )
                    )
                    .interpolationMethod(.catmullRom)

                    LineMark(
                        x: .value("Time", pt.date),
                        y: .value("BPM", pt.bpm)
                    )
                    .foregroundStyle(OffbeatTheme.accent)
                    .lineStyle(StrokeStyle(lineWidth: 1.8, lineCap: .round, lineJoin: .round))
                    .interpolationMethod(.catmullRom)
                }

                if let last = points.last {
                    PointMark(
                        x: .value("Time", last.date),
                        y: .value("BPM", last.bpm)
                    )
                    .foregroundStyle(OffbeatTheme.accent)
                    .symbolSize(34)
                }
            }
            .chartXScale(domain: startDate...latestDate)
            .chartYScale(domain: lo...max(lo + 10, hi))
            .chartXAxis {
                AxisMarks(values: [startDate, latestDate]) { value in
                    AxisValueLabel {
                        if let date = value.as(Date.self) {
                            Text(date == latestDate ? "now" : date.formatted(date: .omitted, time: .shortened))
                                .font(.system(size: 10.5, design: .monospaced))
                                .foregroundStyle(OffbeatTheme.muted)
                        }
                    }
                }
            }
            .chartYAxis {
                AxisMarks(position: .leading, values: .automatic(desiredCount: 3)) {
                    AxisGridLine(stroke: StrokeStyle(lineWidth: 0.75, dash: [2, 3]))
                        .foregroundStyle(OffbeatTheme.border)
                    AxisValueLabel()
                        .font(.system(size: 10.5, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.muted)
                }
            }
            .frame(height: 150)
            .accessibilityLabel("Live heart rate over the last two minutes, \(bpms.min() ?? 0) to \(bpms.max() ?? 0) bpm")
        }
    }

    private var controlsRow: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 10) {
                if isLiveActive {
                    Button("Stop") {
                        store.stopLiveHR()
                    }
                    .buttonStyle(OffbeatPillButtonStyle(variant: .dark))
                } else {
                    Button("Start live heart rate") {
                        store.startLiveHR(seconds: 900)
                    }
                    .buttonStyle(OffbeatPillButtonStyle(variant: .dark))
                    .disabled(store.isStrapBusy)
                }
            }

            if busyByOther, let op = store.activeStrapOp {
                Text("Strap is busy with \(op.displayLabel). Live heart rate can start when it finishes.")
                    .font(.system(size: 12.5))
                    .foregroundStyle(OffbeatTheme.muted)
            } else if store.demoMode {
                Text("Demo mode: simulated readings; no strap is contacted.")
                    .font(.system(size: 12.5))
                    .foregroundStyle(OffbeatTheme.muted)
            } else if !isLiveActive {
                Text("Stops automatically after 15 minutes or when you leave Strap & Data.")
                    .font(.system(size: 12.5))
                    .foregroundStyle(OffbeatTheme.muted)
            }

            if store.livePhase == "failed", let err = store.lastError {
                PairingHelpView(code: store.lastErrorCode, message: err, retryLabel: "Start live heart rate")
            }
        }
    }

    private var pulseDuration: Double {
        let bpm = Double(max(35, min(200, store.liveBPM ?? 65)))
        return 60.0 / bpm / 2.0
    }
}
