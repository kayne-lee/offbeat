import SwiftUI
import OffbeatCore

struct NightsView: View {
    @Bindable var store: AppStore
    @State private var hoveredDate: String?

    private enum Col {
        static let spacing: CGFloat = 8
        static let dateMin: CGFloat = 122
        static let bedMin: CGFloat = 44
        static let wakeMin: CGFloat = 44
        static let sleepMin: CGFloat = 58
        static let sleepPctMin: CGFloat = 50
        static let hrvMin: CGFloat = 42
        static let rhrMin: CGFloat = 40
        static let recoveryMin: CGFloat = 64
        static let strainMin: CGFloat = 46
        static let stepsMin: CGFloat = 58
        static let sourceMin: CGFloat = 64
    }

    var body: some View {
        let allWithData = Array(store.days.filter(\.hasData).suffix(365))
        let shown = filtered(allWithData)

        OffbeatPageContainer {
            VStack(alignment: .leading, spacing: 8) {
                Text("Every night")
                    .font(.system(size: 36, weight: .regular))
                    .tracking(-1.2)
                    .foregroundStyle(OffbeatTheme.fg)
                Text("Pick a night to open it in Today. Filter by recovery zone.")
                    .font(.system(size: 16))
                    .foregroundStyle(OffbeatTheme.body)
            }

            OffbeatPanel(
                title: "Nights",
                right: {
                    Text("\(shown.count) of \(allWithData.count)")
                        .font(.system(size: 12, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.muted)
                }
            ) {
                VStack(spacing: 0) {
                    filterBar(allWithData)

                    Rectangle()
                        .fill(OffbeatTheme.border)
                        .frame(height: 1)

                    tableHeader

                    Rectangle()
                        .fill(OffbeatTheme.border)
                        .frame(height: 1)

                    if shown.isEmpty {
                        Text(allWithData.isEmpty ? "Nothing synced yet." : "No nights with that filter.")
                            .font(.system(size: 14.5))
                            .foregroundStyle(OffbeatTheme.muted)
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 44)
                    } else {
                        LazyVStack(spacing: 0) {
                            ForEach(Array(shown.enumerated()), id: \.element.id) { index, day in
                                nightRow(day, striped: index % 2 == 1)
                                if index < shown.count - 1 {
                                    Rectangle()
                                        .fill(OffbeatTheme.hairline)
                                        .frame(height: 1)
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // MARK: - Filter Pill Bar

    private func filterBar(_ all: [DayMetric]) -> some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(NightFilter.allCases) { filter in
                    let active = store.nightFilter == filter
                    let count = countFor(filter, in: all)
                    Button {
                        store.nightFilter = filter
                    } label: {
                        HStack(spacing: 7) {
                            filterDot(for: filter)
                            Text(filterLabel(filter))
                                .font(.system(size: 13, weight: active ? .medium : .regular))
                                .foregroundStyle(active ? OffbeatTheme.fg : OffbeatTheme.body)
                            Text("\(count)")
                                .font(.system(size: 11.5, design: .monospaced))
                                .foregroundStyle(OffbeatTheme.muted)
                        }
                        .padding(.horizontal, 12)
                        .padding(.vertical, 6)
                        .background(
                            Capsule()
                                .fill(active ? OffbeatTheme.accentSoft : OffbeatTheme.surface)
                        )
                        .overlay(
                            Capsule()
                                .strokeBorder(active ? OffbeatTheme.accent : OffbeatTheme.border, lineWidth: 1)
                        )
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("\(filterLabel(filter)), \(count) \(count == 1 ? "night" : "nights")")
                    .accessibilityAddTraits(active ? .isSelected : [])
                }
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 12)
        }
        .background(OffbeatTheme.surface2)
    }

    @ViewBuilder
    private func filterDot(for filter: NightFilter) -> some View {
        switch filter {
        case .all:
            Circle()
                .strokeBorder(OffbeatTheme.muted, lineWidth: 1.5)
                .frame(width: 8, height: 8)
        case .recovered:
            Circle().fill(OffbeatTheme.green).frame(width: 8, height: 8)
        case .steady:
            Circle().fill(OffbeatTheme.yellow).frame(width: 8, height: 8)
        case .runDown:
            Circle().fill(OffbeatTheme.red).frame(width: 8, height: 8)
        }
    }

    private func filterLabel(_ filter: NightFilter) -> String {
        filter == .all ? "All nights" : filter.rawValue
    }

    private func filtered(_ all: [DayMetric]) -> [DayMetric] {
        let newestFirst = all.reversed()
        switch store.nightFilter {
        case .all: return Array(newestFirst)
        case .recovered: return newestFirst.filter { $0.recoveryBand == .recovered }
        case .steady: return newestFirst.filter { $0.recoveryBand == .steady }
        case .runDown: return newestFirst.filter { $0.recoveryBand == .runDown }
        }
    }

    private func countFor(_ filter: NightFilter, in all: [DayMetric]) -> Int {
        switch filter {
        case .all: return all.count
        case .recovered: return all.filter { $0.recoveryBand == .recovered }.count
        case .steady: return all.filter { $0.recoveryBand == .steady }.count
        case .runDown: return all.filter { $0.recoveryBand == .runDown }.count
        }
    }

    // MARK: - Table Header & Rows

    private var tableHeader: some View {
        HStack(spacing: Col.spacing) {
            colHeader("Date", minWidth: Col.dateMin, align: .leading)
            colHeader("Bed", minWidth: Col.bedMin, align: .leading)
            colHeader("Wake", minWidth: Col.wakeMin, align: .leading)
            colHeader("Sleep", minWidth: Col.sleepMin, align: .trailing)
            colHeader("Sleep %", minWidth: Col.sleepPctMin, align: .trailing)
            colHeader("HRV", minWidth: Col.hrvMin, align: .trailing)
            colHeader("RHR", minWidth: Col.rhrMin, align: .trailing)
            colHeader("Recovery", minWidth: Col.recoveryMin, align: .trailing)
            colHeader("Strain", minWidth: Col.strainMin, align: .trailing)
            colHeader("Steps", minWidth: Col.stepsMin, align: .trailing)
            colHeader("Source", minWidth: Col.sourceMin, align: .trailing)
        }
        .padding(.horizontal, 20)
        .padding(.vertical, 10)
        .background(OffbeatTheme.surface)
        .accessibilityHidden(true)
    }

    private func colHeader(_ text: String, minWidth: CGFloat, align: Alignment) -> some View {
        Text(text)
            .font(.system(size: 11.5))
            .foregroundStyle(OffbeatTheme.muted)
            .lineLimit(1)
            .frame(minWidth: minWidth, maxWidth: .infinity, alignment: align)
    }

    private func nightRow(_ day: DayMetric, striped: Bool) -> some View {
        let isSelected = store.activeDay?.date == day.date
        let isHovered = hoveredDate == day.date
        let flags = store.normalsByDate[day.date]?.flags ?? []
        let flagTooltip = flags.isEmpty ? nil : "Body strain: " + flags.map(\.text).joined(separator: " ")

        let rowBg: Color = {
            if isHovered { return OffbeatTheme.accentSoft }
            if isSelected { return OffbeatTheme.accentSoft.opacity(0.65) }
            return striped ? OffbeatTheme.surface2.opacity(0.6) : OffbeatTheme.surface
        }()

        return Button {
            store.openDay(day.date)
        } label: {
            HStack(spacing: Col.spacing) {
                HStack(spacing: 5) {
                    Text(Formatters.shortDate(day.date))
                        .font(.system(size: 13, weight: isSelected ? .medium : .regular))
                        .foregroundStyle(OffbeatTheme.fg)
                        .lineLimit(1)
                    if let flagTooltip {
                        Text("!")
                            .font(.system(size: 10.5, weight: .semibold, design: .monospaced))
                            .foregroundStyle(OffbeatTheme.yellow)
                            .frame(width: 16, height: 16)
                            .background(Circle().fill(OffbeatTheme.yellow.opacity(0.2)))
                            .help(flagTooltip)
                    }
                }
                .frame(minWidth: Col.dateMin, maxWidth: .infinity, alignment: .leading)

                monoCell(day.sleepStart ?? "-", color: OffbeatTheme.body, minWidth: Col.bedMin, align: .leading)
                monoCell(day.sleepEnd ?? "-", color: OffbeatTheme.body, minWidth: Col.wakeMin, align: .leading)
                monoCell(Formatters.hoursMinutes(day.asleepH), minWidth: Col.sleepMin)
                monoCell(Formatters.number(day.sleepPerf, suffix: "%"), minWidth: Col.sleepPctMin)
                monoCell(Formatters.number(day.hrvMs), minWidth: Col.hrvMin)
                monoCell(Formatters.number(day.restingHr), minWidth: Col.rhrMin)

                HStack(spacing: 5) {
                    if day.recovery != nil {
                        Circle()
                            .fill(OffbeatTheme.recoveryColor(day.recovery))
                            .frame(width: 7, height: 7)
                    }
                    Text(Formatters.number(day.recovery, suffix: "%"))
                        .font(.system(size: 12.5, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.fg)
                        .lineLimit(1)
                }
                .frame(minWidth: Col.recoveryMin, maxWidth: .infinity, alignment: .trailing)

                monoCell(Formatters.number(day.strain, decimals: 1), minWidth: Col.strainMin)
                monoCell(Formatters.integer(day.steps), minWidth: Col.stepsMin)

                Group {
                    if let src = day.source {
                        sourceChip(src)
                    } else {
                        Text("-")
                            .font(.system(size: 12, design: .monospaced))
                            .foregroundStyle(OffbeatTheme.muted)
                    }
                }
                .frame(minWidth: Col.sourceMin, maxWidth: .infinity, alignment: .trailing)
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 10)
            .background(rowBg)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovering in
            hoveredDate = hovering ? day.date : (hoveredDate == day.date ? nil : hoveredDate)
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(rowAccessibilityLabel(day, flagSummary: flagTooltip))
        .accessibilityHint("Opens day in Today")
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }

    private func monoCell(
        _ text: String,
        color: Color = OffbeatTheme.fg,
        minWidth: CGFloat,
        align: Alignment = .trailing
    ) -> some View {
        Text(text)
            .font(.system(size: 12.5, design: .monospaced))
            .foregroundStyle(color)
            .lineLimit(1)
            .minimumScaleFactor(0.9)
            .frame(minWidth: minWidth, maxWidth: .infinity, alignment: align)
    }

    private func sourceChip(_ source: String) -> some View {
        let isWhoop = source == "whoop"
        return Text(isWhoop ? "WHOOP" : "Strap")
            .font(.system(size: 10.5, weight: .medium, design: .monospaced))
            .foregroundStyle(OffbeatTheme.body)
            .lineLimit(1)
            .padding(.horizontal, 7)
            .padding(.vertical, 3)
            .background(Capsule().fill(isWhoop ? Color.clear : OffbeatTheme.surface2))
            .overlay(Capsule().strokeBorder(isWhoop ? OffbeatTheme.border : OffbeatTheme.hairline, lineWidth: 1))
    }

    private func rowAccessibilityLabel(_ day: DayMetric, flagSummary: String?) -> String {
        var parts = [Formatters.shortDate(day.date)]
        if let flagSummary {
            parts.append(flagSummary)
        }
        if let rec = day.recovery {
            let band = day.recoveryBand.map { ", \($0.rawValue)" } ?? ""
            parts.append("Recovery \(Int(rec.rounded()))%\(band)")
        }
        if let asleep = day.asleepH {
            let pct = day.sleepPerf.map { ", \(Int($0.rounded()))%" } ?? ""
            parts.append("Sleep \(Formatters.hoursMinutes(asleep))\(pct)")
        }
        if let start = day.sleepStart, let end = day.sleepEnd {
            parts.append("Bed \(start) to \(end)")
        }
        if let hrv = day.hrvMs {
            parts.append("HRV \(Int(hrv.rounded())) ms")
        }
        if let rhr = day.restingHr {
            parts.append("RHR \(Int(rhr.rounded())) bpm")
        }
        if let strain = day.strain {
            parts.append("Strain \(Formatters.number(strain, decimals: 1))")
        }
        if let steps = day.steps {
            parts.append("\(Formatters.integer(steps)) steps")
        }
        if let src = day.source {
            parts.append("Source \(src == "whoop" ? "WHOOP" : "Strap")")
        }
        return parts.joined(separator: ". ")
    }
}
