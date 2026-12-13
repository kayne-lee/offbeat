import Foundation

/// Deterministic synthetic 90-day dataset for Demo Mode (no real health data).
public enum DemoData {
    public static let sportCatalog: [String] = [
        "Running",
        "Walking",
        "Cycling",
        "Strength Training",
        "HIIT",
        "Yoga",
        "Swimming",
        "Rowing",
        "Hiking",
        "Table Tennis",
        "Cardio Workout"
    ]

    public struct Bundle: Sendable {
        public let status: StatusDocument
        public let days: [DayMetric]
        public let normals: [DayNormal]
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

        let normals: [DayNormal] = days.map { day in
            var m: [String: NormalMetricEntry] = [:]
            if let hrv = day.hrvMs {
                let z = round1((hrv - 69.0) / 8.0)
                m["hrv_ms"] = NormalMetricEntry(
                    value: .number(hrv), n: 28, baseline: .number(69.0),
                    delta: round1(hrv - 69.0), z: z,
                    direction: z > 0 ? "above" : (z < 0 ? "below" : "same"),
                    unusual: abs(z) >= 2.0,
                    note: abs(z) >= 2.0 ? (z > 0 ? "higher than your normal" : "lower than your normal") : nil
                )
            }
            if let rhr = day.restingHr {
                let z = round1((rhr - 53.0) / 2.0)
                m["resting_hr"] = NormalMetricEntry(
                    value: .number(rhr), n: 28, baseline: .number(53.0),
                    delta: round1(rhr - 53.0), z: z,
                    direction: z > 0 ? "above" : (z < 0 ? "below" : "same"),
                    unusual: abs(z) >= 2.0,
                    note: abs(z) >= 2.0 ? (z > 0 ? "higher than your normal" : "lower than your normal") : nil
                )
            }
            if let start = day.sleepStart {
                m["sleep_start"] = NormalMetricEntry(
                    value: .string(start), n: 28, baseline: .string("22:45"),
                    delta: 0, z: 0, direction: "same", unusual: false, note: nil
                )
            }
            return DayNormal(date: day.date, source: day.source, metrics: m, flags: [])
        }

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
        let profile = UserProfile(
            birthYear: 1994,
            age: nil,
            sex: "male",
            heightCm: 178.0,
            weightKg: 74.0,
            maxHr: nil,
            sleepBaselineH: 7.8,
            wakeTime: "07:00",
            cycleTracking: false,
            effectiveAge: 32,
            bmi: 23.4,
            bmrKcal: 1732.0,
            empty: false
        )

        let healthMonitor = HealthMonitor(
            available: true,
            date: todayStr,
            source: "strap",
            inRangeCount: 5,
            outOfRangeCount: 0,
            statusSummary: "All 5 tracked vitals within your normal range.",
            vitals: [
                HealthVital(key: "resting_hr", label: "Resting HR", unit: "bpm", value: latest?.restingHr ?? 52, baseline: 53.0, delta: -1.0, z: -0.5, n: 28, status: "in_range", note: "Within your normal", source: "strap"),
                HealthVital(key: "hrv_ms", label: "HRV", unit: "ms", value: latest?.hrvMs ?? 74, baseline: 69.0, delta: 5.0, z: 0.7, n: 28, status: "in_range", note: "Within your normal", source: "strap"),
                HealthVital(key: "skin_temp_c", label: "Skin Temp", unit: "°C", value: latest?.skinTempC ?? 33.6, baseline: 33.6, delta: 0.0, z: 0.0, n: 28, status: "in_range", note: "Within your normal", source: "strap"),
                HealthVital(key: "spo2_pct", label: "Blood Oxygen", unit: "%", value: latest?.spo2Pct ?? 97.8, baseline: 97.6, delta: 0.2, z: 0.2, n: 28, status: "in_range", note: "Within your normal", source: "strap"),
                HealthVital(key: "respiratory_rate", label: "Respiratory Rate", unit: "rpm", value: 14.2, baseline: 14.4, delta: -0.2, z: -0.3, n: 28, status: "in_range", note: "Within your normal", source: "strap_rsa")
            ],
            flags: [],
            method: "Compares latest vitals against your 28-day rolling median/MAD baseline.",
            disclaimer: "Observations about your own data against your personal normal, not a medical diagnosis."
        )

        let vo2Series: [VO2SeriesPoint] = days.suffix(30).enumerated().map { idx, d in
            let v = round1(48.1 + Double(idx) * 0.045 + sin(Double(idx) * 0.4) * 0.25)
            return VO2SeriesPoint(date: d.date, vo2Max: v, uth2004: round1(v + 1.1), nes2011: round1(v - 0.8), rhrNorm: d.restingHr)
        }

        let healthspanFactors: [HealthspanFactor] = [
            HealthspanFactor(key: "vo2_max", label: "Cardiorespiratory fitness (VO2 max)", value: 49.4, unit: "mL/kg/min", target: "≥45", logHr: -0.18, yearsImpact: -1.65, citation: "Mandsager et al. 2018"),
            HealthspanFactor(key: "resting_hr", label: "Resting heart rate", value: 52.0, unit: "bpm", target: "≤58", logHr: -0.09, yearsImpact: -0.82, citation: "Zhang et al. 2016"),
            HealthspanFactor(key: "steps", label: "Daily steps", value: 9420, unit: "steps/d", target: "≥8,000", logHr: -0.08, yearsImpact: -0.71, citation: "Paluch et al. 2022"),
            HealthspanFactor(key: "sleep_duration", label: "Sleep duration", value: 7.6, unit: "h/night", target: "7–8.5 h", logHr: -0.04, yearsImpact: -0.34, citation: "Cappuccio et al. 2010"),
            HealthspanFactor(key: "z4_5_min", label: "Vigorous cardio (Z4–Z5)", value: 52.0, unit: "min/wk", target: "≥45 min", logHr: -0.03, yearsImpact: -0.26, citation: "WHO 2020"),
            HealthspanFactor(key: "strength", label: "Strength training", value: 65.0, unit: "min/wk", target: "≥60 min", logHr: -0.02, yearsImpact: -0.18, citation: "Momma et al. 2022"),
            HealthspanFactor(key: "sleep_consistency", label: "Sleep consistency", value: 87.0, unit: "%", target: "≥80%", logHr: 0.06, yearsImpact: 0.56, citation: "Windred et al. 2024")
        ]

        let stressPoints = generateStressPoints(for: today)
        let respSeries = days.suffix(30).enumerated().map { idx, d in
            RespiratoryRatePoint(date: d.date, rpm: round1(14.3 + sin(Double(idx) * 0.35) * 0.4), source: "strap_rsa")
        }

        let sleepSeries = days.suffix(14).map { d in
            SleepCoachDayPoint(date: d.date, needH: d.sleepNeedH ?? 7.8, asleepH: d.asleepH ?? 7.5, debtH: round1(max(0, (d.sleepNeedH ?? 7.8) - (d.asleepH ?? 7.5))))
        }

        let hrBoundaries = HRZoneBoundaries(
            method: "karvonen",
            methodNote: "Heart rate reserve (Karvonen) using observed max HR 188 bpm and 14-day RHR 53 bpm.",
            hrMax: 188,
            rhr: 53.0,
            zones: [
                HRZoneBand(zone: 1, name: "Restorative", pctMin: 50, pctMax: 60, bpmMin: 121, bpmMax: 134),
                HRZoneBand(zone: 2, name: "Aerobic Base", pctMin: 60, pctMax: 70, bpmMin: 134, bpmMax: 148),
                HRZoneBand(zone: 3, name: "Tempo", pctMin: 70, pctMax: 80, bpmMin: 148, bpmMax: 161),
                HRZoneBand(zone: 4, name: "Threshold", pctMin: 80, pctMax: 90, bpmMin: 161, bpmMax: 175),
                HRZoneBand(zone: 5, name: "Peak", pctMin: 90, pctMax: 100, bpmMin: 175, bpmMax: 188)
            ]
        )

        let workouts: [WorkoutSummary] = [
            WorkoutSummary(
                id: "demo:1", date: todayStr, start: "07:25", end: "08:12",
                startTs: Int(today.addingTimeInterval(7 * 3600 + 25 * 60).timeIntervalSince1970),
                endTs: Int(today.addingTimeInterval(8 * 3600 + 12 * 60).timeIntervalSince1970),
                durationMin: 47, avgHr: 149, maxHr: 174, strain: 12.6, caloriesKcal: 512,
                label: "Running", autoLabel: "Running", customLabel: false,
                feedbackStatus: "unconfirmed", confidence: "high", confidenceScore: 0.91,
                candidates: [
                    SportCandidate(sport: "Running", confidence: 0.91, source: "model"),
                    SportCandidate(sport: "Cycling", confidence: 0.06, source: "model"),
                    SportCandidate(sport: "HIIT", confidence: 0.03, source: "model")
                ],
                reason: "cadence 168 spm · avg 149 bpm",
                zones: ["z1": 4, "z2": 12, "z3": 18, "z4": 10, "z5": 3],
                z13Min: 34, z45Min: 13, source: "strap", stravaUploaded: false, stravaActivityId: nil
            ),
            WorkoutSummary(
                id: "demo:2", date: yesterdayStr, start: "17:40", end: "18:35",
                durationMin: 55, avgHr: 126, maxHr: 158, strain: 9.8, caloriesKcal: 390,
                label: "Strength Training", autoLabel: "Strength Training", customLabel: false,
                feedbackStatus: "confirmed", confidence: "high", confidenceScore: 0.87,
                candidates: [
                    SportCandidate(sport: "Strength Training", confidence: 0.87, source: "personal"),
                    SportCandidate(sport: "HIIT", confidence: 0.10, source: "model")
                ],
                reason: "intermittent HR intervals · low step cadence",
                zones: ["z1": 16, "z2": 22, "z3": 12, "z4": 5, "z5": 0],
                z13Min: 50, z45Min: 5, source: "strap", stravaUploaded: true, stravaActivityId: 12345678
            ),
            WorkoutSummary(
                id: "demo:3", date: twoDaysAgoStr, start: "07:10", end: "07:55",
                durationMin: 45, avgHr: 142, maxHr: 169, strain: 11.4, caloriesKcal: 465,
                label: "Cycling", autoLabel: "Cycling", customLabel: false,
                feedbackStatus: "confirmed", confidence: "medium", confidenceScore: 0.78,
                candidates: [
                    SportCandidate(sport: "Cycling", confidence: 0.78, source: "model"),
                    SportCandidate(sport: "Running", confidence: 0.14, source: "model")
                ],
                reason: "steady elevated HR · low wrist cadence",
                zones: ["z1": 6, "z2": 16, "z3": 15, "z4": 7, "z5": 1],
                z13Min: 37, z45Min: 8, source: "strap", stravaUploaded: false, stravaActivityId: nil
            )
        ]

        let journalImpact = JournalImpactSummary(
            behaviors: [
                JournalBehaviorImpact(
                    behavior: "alcohol", label: "Alcohol", nYes: 14, nNo: 42, status: "ok",
                    outcomes: [
                        "recovery": JournalOutcomeImpact(label: "Recovery", unit: "%", status: "ok", nYes: 14, nNo: 42, adjustedForStrain: true, effect: -16.4, se: 4.2, ciLow: -24.6, ciHigh: -8.2, significant: true),
                        "hrv_ms": JournalOutcomeImpact(label: "HRV", unit: "ms", status: "ok", nYes: 14, nNo: 42, adjustedForStrain: true, effect: -9.8, se: 2.3, ciLow: -14.3, ciHigh: -5.3, significant: true),
                        "asleep_h": JournalOutcomeImpact(label: "Sleep", unit: "h", status: "ok", nYes: 14, nNo: 42, adjustedForStrain: true, effect: -0.45, se: 0.18, ciLow: -0.80, ciHigh: -0.10, significant: true)
                    ]
                ),
                JournalBehaviorImpact(
                    behavior: "magnesium", label: "Magnesium", nYes: 34, nNo: 22, status: "ok",
                    outcomes: [
                        "recovery": JournalOutcomeImpact(label: "Recovery", unit: "%", status: "ok", nYes: 34, nNo: 22, adjustedForStrain: true, effect: 6.8, se: 3.1, ciLow: 0.7, ciHigh: 12.9, significant: true),
                        "hrv_ms": JournalOutcomeImpact(label: "HRV", unit: "ms", status: "ok", nYes: 34, nNo: 22, adjustedForStrain: true, effect: 4.2, se: 1.9, ciLow: 0.5, ciHigh: 7.9, significant: true),
                        "asleep_h": JournalOutcomeImpact(label: "Sleep", unit: "h", status: "ok", nYes: 34, nNo: 22, adjustedForStrain: true, effect: 0.28, se: 0.15, ciLow: -0.01, ciHigh: 0.57, significant: false)
                    ]
                )
            ],
            catalog: [
                JournalBehaviorDef(key: "alcohol", label: "Alcohol"),
                JournalBehaviorDef(key: "late_caffeine", label: "Caffeine after 2 PM"),
                JournalBehaviorDef(key: "late_meal", label: "Late meal (<2 h before bed)"),
                JournalBehaviorDef(key: "magnesium", label: "Magnesium"),
                JournalBehaviorDef(key: "meditation", label: "Meditation / breathwork"),
                JournalBehaviorDef(key: "sauna", label: "Sauna"),
                JournalBehaviorDef(key: "hydration", label: "Well hydrated")
            ],
            minGroupN: 5,
            minTotalN: 14,
            method: "OLS regression of next-day outcomes on logged behavior controlling for prior-day strain.",
            disclaimer: "Observational correlation on your own entries, not medical advice."
        )

        let weeklyReport = PeriodReport(
            period: "weekly", spanDays: 7,
            startDate: days.suffix(7).first?.date, endDate: todayStr,
            previousStart: days.dropLast(7).suffix(7).first?.date, previousEnd: days.dropLast(7).last?.date,
            daysWithData: 7,
            recoveryZones: RecoveryZoneCounts(green: 5, yellow: 2, red: 0),
            metrics: [
                "recovery": PeriodMetricDelta(current: 76.4, previous: 69.2, delta: 7.2, pctChange: 10.4),
                "hrv_ms": PeriodMetricDelta(current: 72.8, previous: 67.5, delta: 5.3, pctChange: 7.9),
                "resting_hr": PeriodMetricDelta(current: 51.9, previous: 53.1, delta: -1.2, pctChange: -2.3),
                "asleep_h": PeriodMetricDelta(current: 7.64, previous: 7.31, delta: 0.33, pctChange: 4.5),
                "strain": PeriodMetricDelta(current: 12.1, previous: 11.4, delta: 0.7, pctChange: 6.1),
                "steps": PeriodMetricDelta(current: 9480, previous: 8620, delta: 860, pctChange: 10.0)
            ]
        )

        let monthlyReport = PeriodReport(
            period: "monthly", spanDays: 30,
            startDate: days.suffix(30).first?.date, endDate: todayStr,
            previousStart: days.dropLast(30).suffix(30).first?.date, previousEnd: days.dropLast(30).last?.date,
            daysWithData: 30,
            recoveryZones: RecoveryZoneCounts(green: 19, yellow: 9, red: 2),
            metrics: [
                "recovery": PeriodMetricDelta(current: 73.1, previous: 70.4, delta: 2.7, pctChange: 3.8),
                "hrv_ms": PeriodMetricDelta(current: 70.6, previous: 68.1, delta: 2.5, pctChange: 3.7),
                "resting_hr": PeriodMetricDelta(current: 52.4, previous: 53.0, delta: -0.6, pctChange: -1.1),
                "asleep_h": PeriodMetricDelta(current: 7.52, previous: 7.40, delta: 0.12, pctChange: 1.6),
                "strain": PeriodMetricDelta(current: 11.8, previous: 11.2, delta: 0.6, pctChange: 5.4),
                "steps": PeriodMetricDelta(current: 9120, previous: 8740, delta: 380, pctChange: 4.3)
            ]
        )

        let life = LifeOverview(
            demo: true,
            date: todayStr,
            profile: profile,
            healthMonitor: healthMonitor,
            vo2Max: VO2MaxSummary(
                available: true,
                value: 49.4,
                unit: "mL/kg/min",
                method: "hunt_nes_2011",
                category: VO2Category(label: "Excellent", referenceGood: 43.0),
                delta30d: 1.2,
                methodNote: "HUNT non-exercise model (Nes et al. 2011) with Uth et al. (2004) reference.",
                uth2004: 50.5,
                nes2011: 48.6,
                rhrNorm: latest?.restingHr ?? 52.0,
                series: vo2Series,
                disclaimer: "Non-exercise estimate from wearable heart rate and profile data, not a clinical test."
            ),
            healthspan: HealthspanSummary(
                available: true,
                offbeatAge: 28.6,
                chronologicalAge: 32,
                ageOffsetYears: -3.4,
                paceOfAging: 0.86,
                paceNote: "Comparing the last 30 days against the preceding 30 days across 7 shared factors.",
                factorsUsed: 7,
                factorsPossible: 7,
                factors: healthspanFactors,
                disclaimer: "Research-formula estimate, not medical advice."
            ),
            hrZones: HRZonesSection(
                boundaries: hrBoundaries,
                day: HRZonesDay(available: true, zones: ["z1": 18, "z2": 24, "z3": 18, "z4": 10, "z5": 3, "below_z1": 640], z13Min: 60, z45Min: 13, totalActiveMin: 73),
                weeklyZ13Min: 215.0,
                weeklyZ45Min: 52.0,
                disclaimer: "Estimate from wearable heart rate and max/resting HR, not medical advice."
            ),
            calories: CaloriesSummary(
                available: true,
                totalKcal: 2540,
                bmrKcal: 1732,
                activeKcal: 808,
                partial: false,
                source: "strap",
                method: "BMR via Mifflin-St Jeor (1990) + active HR minutes via Keytel et al. (2005)."
            ),
            stress: StressSummary(
                available: true,
                date: todayStr,
                avgScore: 1.18,
                peakScore: 2.35,
                lowMin: 420,
                mediumMin: 285,
                highMin: 45,
                activityMin: 47,
                baselineSource: "personal_baseline",
                rhrAnchorBpm: 53.0,
                hrvAnchorMs: 69.0,
                points: stressPoints,
                method: "5-minute waking HR and RMSSD HRV compared against your personal baseline.",
                disclaimer: "Autonomic arousal estimate, not a clinical stress diagnosis."
            ),
            sleepCoach: SleepCoachSummary(
                available: true,
                baselineH: 7.8,
                strainAddH: 0.2,
                debtH: 0.4,
                debtAddH: 0.1,
                tonightNeedH: 8.1,
                wakeTime: "07:00",
                plans: [
                    SleepPlan(goal: "peak", label: "Peak (100%)", sleepH: 8.1, inBedH: 8.8, bedtime: "22:12"),
                    SleepPlan(goal: "perform", label: "Perform (85%)", sleepH: 6.9, inBedH: 7.5, bedtime: "23:30"),
                    SleepPlan(goal: "get_by", label: "Get by (70%)", sleepH: 5.7, inBedH: 6.2, bedtime: "00:48")
                ],
                consistency: SleepConsistency(available: true, score: 87, bedtimeSdMin: 18.0, wakeSdMin: 14.0),
                series: sleepSeries
            ),
            strainTarget: StrainTargetSummary(
                available: true,
                recovery: latest?.recovery ?? 78,
                zone: (latest?.recovery ?? 78) >= 67 ? "green" : "yellow",
                label: "Ready to push",
                targetMin: 13.5,
                targetMax: 17.5,
                currentStrain: latest?.strain ?? 12.6,
                status: "below_target",
                guidance: "Strong recovery: you have headroom for higher-intensity aerobic or strength work."
            ),
            workouts: workouts,
            sportCatalog: sportCatalog,
            respiratoryRate: RespiratoryRateSection(
                latest: 14.2,
                unit: "rpm",
                source: "strap_rsa",
                series: respSeries
            ),
            journal: JournalSection(
                entries: [
                    JournalEntry(date: todayStr, behavior: "caffeine", label: "Caffeine before noon", value: true, notes: "Double espresso", source: "local"),
                    JournalEntry(date: todayStr, behavior: "magnesium", label: "Magnesium", value: true, notes: nil, source: "local"),
                    JournalEntry(date: todayStr, behavior: "alcohol", label: "Alcohol", value: false, notes: nil, source: "local"),
                    JournalEntry(date: yesterdayStr, behavior: "late_meal", label: "Late meal", value: false, notes: nil, source: "local"),
                    JournalEntry(date: yesterdayStr, behavior: "sauna", label: "Sauna", value: true, notes: "20 min", source: "local"),
                    JournalEntry(date: twoDaysAgoStr, behavior: "creatine", label: "Creatine", value: true, notes: nil, source: "local")
                ],
                impact: journalImpact
            ),
            reports: PeriodReportsSection(weekly: weeklyReport, monthly: monthlyReport),
            cycle: CycleInsights(
                enabled: false,
                available: false,
                reason: "Cycle insights are opt-in. Enable 'Cycle tracking' in Profile to use this panel."
            )
        )

        return Bundle(status: status, days: days, normals: normals, life: life)
    }

    /// Deterministic intraday HR + 30-second sleep stages for any demo date.
    public static func dayDetail(for date: String, metric: DayMetric? = nil, workouts: [WorkoutSummary] = []) -> DayDetailDocument {
        let dayDate = Formatters.parseISODate(date) ?? Date()
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = .current
        let midnight = cal.startOfDay(for: dayDate)
        let windowStart = midnight.addingTimeInterval(-4 * 3600) // 20:00 prior evening
        let rhr = metric?.restingHr ?? 53.0

        // 28 hours of minute points (sampled every 2 min for compact responsiveness or every 1 min)
        var minutes: [MinutePoint] = []
        minutes.reserveCapacity(28 * 60)
        let sleepStartMin = 2 * 60 + 45 // 22:45
        let sleepEndMin = 10 * 60 + 45  // 06:45
        let workoutStartMin = 11 * 60 + 25 // 07:25
        let workoutEndMin = 12 * 60 + 12   // 08:12

        for m in 0..<(28 * 60) {
            let ts = Int(windowStart.addingTimeInterval(Double(m * 60)).timeIntervalSince1970)
            let asleep = m >= sleepStartMin && m < sleepEndMin
            let hr: Double
            if asleep {
                let frac = Double(m - sleepStartMin) / Double(sleepEndMin - sleepStartMin)
                hr = rhr + 4.0 - 4.0 * sin(Double.pi * frac) + 2.5 * sin(Double(m) / 22.0)
            } else if m >= workoutStartMin && m < workoutEndMin {
                let frac = Double(m - workoutStartMin) / Double(workoutEndMin - workoutStartMin)
                hr = 128.0 + 36.0 * sin(Double.pi * frac)
            } else {
                hr = 68.0 + 10.0 * sin(Double(m) / 35.0)
            }
            minutes.append(MinutePoint(t: ts, hr: Int(hr.rounded()), state: asleep ? "SLEEP" : "WAKE"))
        }

        let t0 = Int(windowStart.addingTimeInterval(Double(sleepStartMin * 60)).timeIntervalSince1970)
        let t1 = Int(windowStart.addingTimeInterval(Double(sleepEndMin * 60)).timeIntervalSince1970)
        let nEpochs = max(1, (t1 - t0) / 30)
        var epochs: [SleepStageEpoch] = []
        epochs.reserveCapacity(nEpochs)
        var wakeCount = 0, lightCount = 0, deepCount = 0, remCount = 0
        for i in 0..<nEpochs {
            let frac = Double(i) / Double(max(1, nEpochs - 1))
            let cycle = Double((i * 30) % 5400) / 5400.0
            let stage: String
            if i < 6 || i >= nEpochs - 4 {
                stage = "wake"; wakeCount += 1
            } else if frac < 0.42 && cycle >= 0.18 && cycle <= 0.52 {
                stage = "deep"; deepCount += 1
            } else if frac > 0.22 && cycle >= 0.72 {
                stage = "rem"; remCount += 1
            } else {
                stage = "light"; lightCount += 1
            }
            epochs.append(SleepStageEpoch(t: t0 + i * 30, stage: stage))
        }

        let stages = SleepStagesDetail(
            date: date,
            available: true,
            personalized: true,
            model: "personalized",
            epochSeconds: 30,
            sleepStart: t0,
            sleepEnd: t1,
            totalsMin: SleepStageTotals(
                wake: round1(Double(wakeCount) * 0.5),
                light: round1(Double(lightCount) * 0.5),
                deep: round1(Double(deepCount) * 0.5),
                rem: round1(Double(remCount) * 0.5)
            ),
            personalNights: 45,
            epochs: epochs
        )

        return DayDetailDocument(
            date: date,
            minutes: minutes,
            activities: workouts.filter { $0.date == date },
            sportCatalog: sportCatalog,
            stages: stages
        )
    }

    private static func generateStressPoints(for dayStart: Date) -> [StressPoint] {
        var pts: [StressPoint] = []
        pts.reserveCapacity(288)
        for step in 0..<288 {
            let ts = Int(dayStart.addingTimeInterval(Double(step * 300)).timeIntervalSince1970)
            let hour = Double(step * 5) / 60.0
            if hour < 6.75 || hour >= 23.0 {
                pts.append(StressPoint(t: ts, score: nil, zone: "sleep", hr: 52, hrvMs: nil, state: "sleep"))
            } else if hour >= 7.4 && hour < 8.2 {
                pts.append(StressPoint(t: ts, score: nil, zone: "activity", hr: 149, hrvMs: nil, state: "activity"))
            } else {
                let raw = 1.05 + 0.55 * sin((hour - 9.0) * 0.5) + (hour >= 10.5 && hour <= 12.0 ? 0.55 : 0.0)
                let score = round1(max(0.2, min(2.7, raw)))
                let zone = score < 1.0 ? "low" : (score < 2.0 ? "medium" : "high")
                pts.append(StressPoint(t: ts, score: score, zone: zone, hr: Int(62 + score * 14), hrvMs: round1(max(20, 68 - score * 14)), state: "awake"))
            }
        }
        return pts
    }

    private static func round1(_ x: Double) -> Double {
        (x * 10.0).rounded() / 10.0
    }

    private static func formatHHMM(_ minutes: Int) -> String {
        let m = ((minutes % 1440) + 1440) % 1440
        return String(format: "%02d:%02d", m / 60, m % 60)
    }
}
