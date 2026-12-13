import Foundation

/// Deterministic synthetic 90-day dataset for Demo Mode (no real health data).
public enum DemoData {
    public struct Bundle: Sendable {
        public let status: StatusDocument
        public let days: [DayMetric]
        public let life: LifeOverview
    }

    public static func generate(referenceDate: Date = Date(), daysCount: Int = 90) -> Bundle {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = .current
        let today = cal.startOfDay(for: referenceDate)

        let isoDay = DateFormatter()
        isoDay.calendar = cal
        isoDay.locale = Locale(identifier: "en_US_POSIX")
        isoDay.dateFormat = "yyyy-MM-dd"

        let isoTs = ISO8601DateFormatter()
        isoTs.formatOptions = [.withInternetDateTime]

        var days: [DayMetric] = []
        days.reserveCapacity(daysCount)

        for offset in stride(from: -(daysCount - 1), through: 0, by: 1) {
            let d = cal.date(byAdding: .day, value: offset, to: today) ?? today
            let dateStr = isoDay.string(from: d)
            let idx = offset + (daysCount - 1)

            // Smooth deterministic wave + realistic weekly rhythm
            let wave = sin(Double(idx) * 0.45) * 14.0 + cos(Double(idx) * 0.19) * 8.0
            let dip = (idx % 17 == 5) ? -28.0 : ((idx % 11 == 3) ? -12.0 : 0.0)
            let recovery = max(18, min(98, (71.0 + wave + dip).rounded()))

            let hrv = max(34, min(115, (68.0 + (recovery - 65.0) * 0.48 + sin(Double(idx) * 0.7) * 4.5).rounded()))
            let rhr = max(44, min(68, (53.0 - (recovery - 65.0) * 0.14 + cos(Double(idx) * 0.5) * 1.4).rounded()))
            let asleepH = round1(max(5.1, min(9.1, 7.5 + (recovery - 68.0) * 0.025 + sin(Double(idx) * 0.8) * 0.35)))
            let sleepNeedH = round1(7.8 + (idx % 3 == 0 ? 0.4 : 0.1))
            let sleepPerf = max(58, min(100, ((asleepH / sleepNeedH) * 96.0).rounded()))
            let strain = round1(max(4.8, min(18.6, 11.4 + sin(Double(idx) * 0.9) * 3.8 + (idx % 4 == 0 ? 2.4 : 0.0))))
            let steps = Int(max(3400, min(16800, 8600 + sin(Double(idx) * 0.85) * 2900 + Double((idx % 5) * 650))))
            let skinTemp = round1(33.6 + sin(Double(idx) * 0.3) * 0.25 + (dip < -20 ? 0.5 : 0.0))
            let spo2 = round1(max(95.2, min(99.4, 97.6 + cos(Double(idx) * 0.4) * 0.6)))

            let totalSleepMin = asleepH * 60.0
            let deepMin = (totalSleepMin * 0.21).rounded()
            let remMin = (totalSleepMin * 0.24).rounded()
            let lightMin = (totalSleepMin * 0.55).rounded()
            let wakeMin = Double(18 + (idx % 4) * 6)

            let bedMinute = 22 * 60 + 45 + ((idx % 5) * 10 - 15)
            let wakeMinute = (bedMinute + Int(totalSleepMin + wakeMin)) % (24 * 60)

            days.append(DayMetric(
                date: dateStr,
                sleepStart: formatHHMM(bedMinute),
                sleepEnd: formatHHMM(wakeMinute),
                asleepH: asleepH,
                sleepNeedH: sleepNeedH,
                hrvMs: hrv,
                restingHr: rhr,
                maxHr: Int(158 + (idx % 6) * 5),
                skinTempC: skinTemp,
                spo2Pct: spo2,
                sleepPerf: sleepPerf,
                recovery: recovery,
                strain: strain,
                steps: steps,
                coverageH: 23.6,
                source: "strap",
                recoveryModel: "personal",
                wakeMin: wakeMin,
                lightMin: lightMin,
                deepMin: deepMin,
                remMin: remMin,
                stagesModel: "personalized"
            ))
        }

        let todayStr = isoDay.string(from: today)
        let yesterdayStr = isoDay.string(from: cal.date(byAdding: .day, value: -1, to: today) ?? today)
        let twoDaysAgoStr = isoDay.string(from: cal.date(byAdding: .day, value: -2, to: today) ?? today)
        let startStr = days.first?.date ?? todayStr

        let status = StatusDocument(
            schemaVersion: 1,
            command: "status",
            ok: true,
            error: nil,
            strap: StrapStatus(
                name: "WHOOP 5.0 (Demo)",
                batteryPct: 84,
                firmware: "50.35.2.0",
                unsyncedHours: 0.4,
                memoryDays: 14
            ),
            database: DatabaseStatus(
                path: "~/Library/Application Support/offbeat/demo.db",
                exists: true,
                lastSync: isoTs.string(from: referenceDate.addingTimeInterval(-1400)),
                dataStart: startStr,
                dataEnd: todayStr,
                counts: DatabaseCounts(
                    biometricRecords: 7_776_000,
                    rawFrames: 194_400,
                    syncs: 128,
                    whoopCycles: 90,
                    whoopSleeps: 90,
                    whoopWorkouts: 42,
                    whoopJournal: 180
                )
            )
        )

        let latest = days.last
        let healthMonitor = HealthMonitor(
            available: true,
            date: todayStr,
            inRangeCount: 5,
            outOfRangeCount: 0,
            statusSummary: "All 5 tracked vitals within your normal range.",
            vitals: [
                HealthVital(key: "resting_hr", label: "Resting HR", unit: "bpm", value: latest?.restingHr ?? 52, baseline: 53.0, delta: -1.0, status: "in_range", note: "Within your normal"),
                HealthVital(key: "hrv_ms", label: "HRV", unit: "ms", value: latest?.hrvMs ?? 74, baseline: 69.0, delta: 5.0, status: "in_range", note: "Within your normal"),
                HealthVital(key: "skin_temp_c", label: "Skin Temp", unit: "°C", value: latest?.skinTempC ?? 33.6, baseline: 33.6, delta: 0.0, status: "in_range", note: "Within your normal"),
                HealthVital(key: "spo2_pct", label: "Blood Oxygen", unit: "%", value: latest?.spo2Pct ?? 97.8, baseline: 97.6, delta: 0.2, status: "in_range", note: "Within your normal"),
                HealthVital(key: "respiratory_rate", label: "Respiratory Rate", unit: "rpm", value: 14.2, baseline: 14.4, delta: -0.2, status: "in_range", note: "Within your normal")
            ],
            flags: []
        )

        let life = LifeOverview(
            demo: true,
            date: todayStr,
            healthMonitor: healthMonitor,
            vo2Max: VO2MaxSummary(
                available: true,
                value: 49.4,
                unit: "mL/kg/min",
                category: VO2Category(label: "Excellent", referenceGood: 43.0),
                delta30d: 1.2,
                methodNote: "HUNT non-exercise model (Nes et al. 2011) with Uth et al. (2004) reference."
            ),
            healthspan: HealthspanSummary(
                available: true,
                offbeatAge: 28.6,
                chronologicalAge: 32,
                ageOffsetYears: -3.4,
                paceOfAging: 0.86,
                paceNote: "Comparing the last 30 days against the preceding 30 days across 7 shared factors."
            ),
            sleepCoach: SleepCoachSummary(
                available: true,
                baselineH: 7.8,
                debtH: 0.4,
                tonightNeedH: 8.1,
                wakeTime: "07:00",
                plans: [
                    SleepPlan(goal: "peak", label: "Peak (100%)", sleepH: 8.1, inBedH: 8.8, bedtime: "22:12"),
                    SleepPlan(goal: "perform", label: "Perform (85%)", sleepH: 6.9, inBedH: 7.5, bedtime: "23:30"),
                    SleepPlan(goal: "get_by", label: "Get by (70%)", sleepH: 5.7, inBedH: 6.2, bedtime: "00:48")
                ],
                consistency: SleepConsistency(available: true, score: 87)
            ),
            workouts: [
                WorkoutSummary(id: "demo:1", date: todayStr, start: "07:25", end: "08:12", durationMin: 47, avgHr: 149, maxHr: 174, strain: 12.6, caloriesKcal: 512, label: "Running", source: "strap"),
                WorkoutSummary(id: "demo:2", date: yesterdayStr, start: "17:40", end: "18:35", durationMin: 55, avgHr: 126, maxHr: 158, strain: 9.8, caloriesKcal: 390, label: "Strength Training", source: "strap"),
                WorkoutSummary(id: "demo:3", date: twoDaysAgoStr, start: "07:10", end: "07:55", durationMin: 45, avgHr: 142, maxHr: 169, strain: 11.4, caloriesKcal: 465, label: "Cycling", source: "strap")
            ],
            journal: JournalSection(entries: [
                JournalEntry(date: todayStr, behavior: "caffeine", label: "Caffeine before noon", value: true, notes: "Double espresso", source: "local"),
                JournalEntry(date: todayStr, behavior: "magnesium", label: "Magnesium", value: true, notes: nil, source: "local"),
                JournalEntry(date: todayStr, behavior: "alcohol", label: "Alcohol", value: false, notes: nil, source: "local"),
                JournalEntry(date: yesterdayStr, behavior: "late_meal", label: "Late meal", value: false, notes: nil, source: "local"),
                JournalEntry(date: yesterdayStr, behavior: "sauna", label: "Sauna", value: true, notes: "20 min", source: "local"),
                JournalEntry(date: twoDaysAgoStr, behavior: "creatine", label: "Creatine", value: true, notes: nil, source: "local")
            ])
        )

        return Bundle(status: status, days: days, life: life)
    }

    private static func round1(_ x: Double) -> Double {
        (x * 10.0).rounded() / 10.0
    }

    private static func formatHHMM(_ minutes: Int) -> String {
        let m = ((minutes % 1440) + 1440) % 1440
        return String(format: "%02d:%02d", m / 60, m % 60)
    }
}
