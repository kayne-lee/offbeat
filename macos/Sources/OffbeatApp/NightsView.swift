import SwiftUI
import OffbeatCore

struct NightsView: View {
    @Bindable var store: AppStore
    @State private var hoveredDate: String?

    var body: some View {
        OffbeatPageContainer {
            // Editorial heading (matches Nights.tsx)
            VStack(alignment: .leading, spacing: 8) {
                Text("Every night")
                    .font(.system(size: 36, weight: .regular))
                    .tracking(-1.2)
                    .foregroundStyle(OffbeatTheme.fg)
                Text("Pick a night to open it in Today. Filter by recovery zone.")
                    .font(.system(size: 16))
                    .foregroundStyle(OffbeatTheme.body)
            }

            let allWithData = store.days.filter { $0.hasData }
            let shown = store.filteredNights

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
            }
            Spacer()
        }
        .padding(.horizontal, 22)
        .padding(.vertical, 12)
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
        HStack(spacing: 12) {
            colHeader("Date", width: 130, align: .leading)
            colHeader("Bed", width: 56, align: .leading)
            colHeader("Wake", width: 56, align: .leading)
            colHeader("Recovery", width: 88, align: .trailing)
            colHeader("Sleep", width: 76, align: .trailing)
            colHeader("HRV", width: 64, align: .trailing)
            colHeader("RHR", width: 60, align: .trailing)
            colHeader("Strain", width: 60, align: .trailing)
            Spacer(minLength: 8)
            colHeader("Source", width: 96, align: .trailing)
        }
        .padding(.horizontal, 22)
        .padding(.vertical, 10)
        .background(OffbeatTheme.surface)
    }

    private func colHeader(_ text: String, width: CGFloat, align: Alignment) -> some View {
        Text(text)
            .font(.system(size: 12))
            .foregroundStyle(OffbeatTheme.muted)
            .frame(width: width, alignment: align)
    }

    private func nightRow(_ day: DayMetric, striped: Bool) -> some View {
        let isSelected = store.activeDay?.date == day.date
        let isHovered = hoveredDate == day.date
        let rowBg: Color = {
            if isHovered { return OffbeatTheme.accentSoft }
            if isSelected { return OffbeatTheme.accentSoft.opacity(0.65) }
            return striped ? OffbeatTheme.surface2.opacity(0.6) : OffbeatTheme.surface
        }()

        return Button {
            store.openDay(day.date)
        } label: {
            HStack(spacing: 12) {
                Text(Formatters.shortDate(day.date))
                    .font(.system(size: 13.5, weight: isSelected ? .medium : .regular))
                    .foregroundStyle(OffbeatTheme.fg)
                    .frame(width: 130, alignment: .leading)

                Text(day.sleepStart ?? "-")
                    .font(.system(size: 12.5, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.body)
                    .frame(width: 56, alignment: .leading)

                Text(day.sleepEnd ?? "-")
                    .font(.system(size: 12.5, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.body)
                    .frame(width: 56, alignment: .leading)

                HStack(spacing: 7) {
                    if day.recovery != nil {
                        Circle()
                            .fill(OffbeatTheme.recoveryColor(day.recovery))
                            .frame(width: 7, height: 7)
                    }
                    Text(Formatters.number(day.recovery, suffix: "%"))
                        .font(.system(size: 13, design: .monospaced))
                        .foregroundStyle(OffbeatTheme.fg)
                }
                .frame(width: 88, alignment: .trailing)

                Text(Formatters.hoursMinutes(day.asleepH))
                    .font(.system(size: 13, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.fg)
                    .frame(width: 76, alignment: .trailing)

                Text(Formatters.number(day.hrvMs))
                    .font(.system(size: 13, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.fg)
                    .frame(width: 64, alignment: .trailing)

                Text(Formatters.number(day.restingHr))
                    .font(.system(size: 13, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.fg)
                    .frame(width: 60, alignment: .trailing)

                Text(Formatters.number(day.strain, decimals: 1))
                    .font(.system(size: 13, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.fg)
                    .frame(width: 60, alignment: .trailing)

                Spacer(minLength: 8)

                Group {
                    if let src = day.source {
                        OffbeatMonoBadge(text: src == "whoop" ? "WHOOP" : "Strap")
                    } else {
                        Text("-")
                            .font(.system(size: 12, design: .monospaced))
                            .foregroundStyle(OffbeatTheme.muted)
                    }
                }
                .frame(width: 96, alignment: .trailing)
            }
            .padding(.horizontal, 22)
            .padding(.vertical, 10)
            .background(rowBg)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovering in
            hoveredDate = hovering ? day.date : (hoveredDate == day.date ? nil : hoveredDate)
        }
    }
}
