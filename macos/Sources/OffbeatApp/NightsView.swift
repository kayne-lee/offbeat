import SwiftUI
import OffbeatCore

struct NightsView: View {
    @Bindable var store: AppStore

    var body: some View {
        VStack(spacing: 0) {
            // Filter bar
            HStack {
                Picker("Filter", selection: $store.nightFilter) {
                    ForEach(NightFilter.allCases) { filter in
                        Text(filter.rawValue).tag(filter)
                    }
                }
                .pickerStyle(.segmented)
                .frame(maxWidth: 360)

                Spacer()

                Text("\(store.filteredNights.count) nights")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .monospacedDigit()
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 12)

            Divider()

            let nights = store.filteredNights
            if nights.isEmpty {
                ContentUnavailableView(
                    "No Matching Nights",
                    systemImage: "moon.stars",
                    description: Text("Try a different filter or sync more nights from your strap.")
                )
            } else {
                HSplitView {
                    List(nights, selection: $store.selectedNightDate) { day in
                        NightRow(day: day)
                            .tag(day.date)
                    }
                    .listStyle(.inset)
                    .frame(minWidth: 320, idealWidth: 380)

                    if let selected = selectedDay(from: nights) {
                        NightDetailPane(day: selected)
                            .frame(minWidth: 320, maxWidth: .infinity, maxHeight: .infinity)
                    } else {
                        ContentUnavailableView("Select a Night", systemImage: "moon")
                            .frame(maxWidth: .infinity, maxHeight: .infinity)
                    }
                }
            }
        }
        .onAppear {
            if store.selectedNightDate == nil {
                store.selectedNightDate = store.filteredNights.first?.date
            }
        }
    }

    private func selectedDay(from nights: [DayMetric]) -> DayMetric? {
        if let date = store.selectedNightDate, let match = nights.first(where: { $0.date == date }) {
            return match
        }
        return nights.first
    }
}

private struct NightRow: View {
    let day: DayMetric

    var body: some View {
        HStack(spacing: 12) {
            Circle()
                .fill(OffbeatTheme.recoveryColor(day.recovery))
                .frame(width: 10, height: 10)

            VStack(alignment: .leading, spacing: 2) {
                Text(Formatters.shortDate(day.date))
                    .font(.subheadline.weight(.medium))
                Text(day.sleepStart != nil && day.sleepEnd != nil ? "\(day.sleepStart!) – \(day.sleepEnd!)" : (day.source ?? "No sleep window"))
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }

            Spacer()

            HStack(spacing: 14) {
                VStack(alignment: .trailing, spacing: 1) {
                    Text(Formatters.number(day.recovery, suffix: "%"))
                        .font(.subheadline.weight(.semibold).monospacedDigit())
                        .foregroundStyle(OffbeatTheme.recoveryColor(day.recovery))
                    Text("Rec")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                }
                .frame(width: 44, alignment: .trailing)

                VStack(alignment: .trailing, spacing: 1) {
                    Text(Formatters.hoursMinutes(day.asleepH))
                        .font(.subheadline.monospacedDigit())
                    Text("Sleep")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                }
                .frame(width: 58, alignment: .trailing)

                VStack(alignment: .trailing, spacing: 1) {
                    Text(Formatters.number(day.hrvMs))
                        .font(.subheadline.monospacedDigit())
                    Text("HRV")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                }
                .frame(width: 36, alignment: .trailing)
            }
        }
        .padding(.vertical, 4)
    }
}

private struct NightDetailPane: View {
    let day: DayMetric

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                HStack(spacing: 18) {
                    RecoveryRing(score: day.recovery, size: 88, lineWidth: 9)
                    VStack(alignment: .leading, spacing: 4) {
                        Text(Formatters.shortDate(day.date))
                            .font(.title3.weight(.semibold))
                        Text(day.recoveryBand?.rawValue ?? "Unscored")
                            .font(.subheadline.weight(.medium))
                            .foregroundStyle(OffbeatTheme.recoveryColor(day.recoveryBand))
                        if let start = day.sleepStart, let end = day.sleepEnd {
                            Text("Sleep \(start) – \(end)")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }
                    Spacer()
                }

                Divider()

                let cols = [GridItem(.flexible(), spacing: 10), GridItem(.flexible(), spacing: 10)]
                LazyVGrid(columns: cols, spacing: 10) {
                    detailStat("Asleep", Formatters.hoursMinutes(day.asleepH))
                    detailStat("Sleep Need", Formatters.hoursMinutes(day.sleepNeedH))
                    detailStat("HRV", Formatters.number(day.hrvMs, suffix: " ms"))
                    detailStat("Resting HR", Formatters.number(day.restingHr, suffix: " bpm"))
                    detailStat("Strain", Formatters.number(day.strain, decimals: 1))
                    detailStat("Steps", Formatters.integer(day.steps))
                    detailStat("Skin Temp", Formatters.number(day.skinTempC, decimals: 1, suffix: "°C"))
                    detailStat("SpO2", Formatters.number(day.spo2Pct, decimals: 1, suffix: "%"))
                }

                if day.hasSleepStages {
                    Divider()
                    VStack(alignment: .leading, spacing: 8) {
                        Text("Sleep Stages")
                            .font(.headline)
                        HStack(spacing: 14) {
                            detailStat("Deep", Formatters.minutes(day.deepMin))
                            detailStat("REM", Formatters.minutes(day.remMin))
                            detailStat("Light", Formatters.minutes(day.lightMin))
                            detailStat("Awake", Formatters.minutes(day.wakeMin))
                        }
                    }
                }
            }
            .padding(20)
        }
    }

    private func detailStat(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(label)
                .font(.caption)
                .foregroundStyle(.secondary)
            Text(value)
                .font(.subheadline.weight(.semibold).monospacedDigit())
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(10)
        .background(Color.primary.opacity(0.04), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
    }
}
