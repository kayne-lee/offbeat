import Foundation

// MARK: - Envelope & Errors (matches src/offbeat/jsonout.py)

public struct CLIErrorPayload: Codable, Equatable, Sendable {
    public let code: String
    public let message: String

    public init(code: String, message: String) {
        self.code = code
        self.message = message
    }
}

// MARK: - Status (`offbeat status --json`)

public struct StatusDocument: Codable, Equatable, Sendable {
    public let schemaVersion: Int
    public let command: String
    public let ok: Bool
    public let error: CLIErrorPayload?
    public let strap: StrapStatus?
    public let database: DatabaseStatus?

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case command, ok, error, strap, database
    }
}

public struct StrapStatus: Codable, Equatable, Sendable {
    public let name: String?
    public let batteryPct: Double?
    public let firmware: String?
    public let unsyncedHours: Double?
    public let memoryDays: Int?

    enum CodingKeys: String, CodingKey {
        case name
        case batteryPct = "battery_pct"
        case firmware
        case unsyncedHours = "unsynced_hours"
        case memoryDays = "memory_days"
    }

    public init(name: String?, batteryPct: Double?, firmware: String?, unsyncedHours: Double?, memoryDays: Int?) {
        self.name = name
        self.batteryPct = batteryPct
        self.firmware = firmware
        self.unsyncedHours = unsyncedHours
        self.memoryDays = memoryDays
    }
}

public struct DatabaseStatus: Codable, Equatable, Sendable {
    public let path: String
    public let exists: Bool
    public let lastSync: String?
    public let dataStart: String?
    public let dataEnd: String?
    public let counts: DatabaseCounts?

    enum CodingKeys: String, CodingKey {
        case path, exists, counts
        case lastSync = "last_sync"
        case dataStart = "data_start"
        case dataEnd = "data_end"
    }

    public init(path: String, exists: Bool, lastSync: String?, dataStart: String?, dataEnd: String?, counts: DatabaseCounts?) {
        self.path = path
        self.exists = exists
        self.lastSync = lastSync
        self.dataStart = dataStart
        self.dataEnd = dataEnd
        self.counts = counts
    }
}

public struct DatabaseCounts: Codable, Equatable, Sendable {
    public let biometricRecords: Int
    public let rawFrames: Int
    public let syncs: Int
    public let whoopCycles: Int
    public let whoopSleeps: Int
    public let whoopWorkouts: Int
    public let whoopJournal: Int

    enum CodingKeys: String, CodingKey {
        case biometricRecords = "biometric_records"
        case rawFrames = "raw_frames"
        case syncs
        case whoopCycles = "whoop_cycles"
        case whoopSleeps = "whoop_sleeps"
        case whoopWorkouts = "whoop_workouts"
        case whoopJournal = "whoop_journal"
    }

    public init(
        biometricRecords: Int = 0,
        rawFrames: Int = 0,
        syncs: Int = 0,
        whoopCycles: Int = 0,
        whoopSleeps: Int = 0,
        whoopWorkouts: Int = 0,
        whoopJournal: Int = 0
    ) {
        self.biometricRecords = biometricRecords
        self.rawFrames = rawFrames
        self.syncs = syncs
        self.whoopCycles = whoopCycles
        self.whoopSleeps = whoopSleeps
        self.whoopWorkouts = whoopWorkouts
        self.whoopJournal = whoopJournal
    }
}

// MARK: - Sync (`offbeat sync --json`)

public struct SyncDocument: Codable, Equatable, Sendable {
    public let schemaVersion: Int
    public let command: String
    public let ok: Bool
    public let error: CLIErrorPayload?
    public let strapName: String?
    public let complete: Bool
    public let chunks: Int
    public let newRecords: Int
    public let seconds: Double?
    public let newestRecord: String?
    public let skipped: String?

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case command, ok, error, complete, chunks, seconds, skipped
        case strapName = "strap_name"
        case newRecords = "new_records"
        case newestRecord = "newest_record"
    }
}

// MARK: - Report (`offbeat report --json`)

public struct ReportDocument: Codable, Equatable, Sendable {
    public let schemaVersion: Int
    public let command: String
    public let ok: Bool
    public let error: CLIErrorPayload?
    public let daysRequested: Int?
    public let days: [DayMetric]

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case command, ok, error, days
        case daysRequested = "days_requested"
    }
}

public enum RecoveryBand: String, CaseIterable, Identifiable, Sendable {
    case recovered = "Recovered"
    case steady = "Steady"
    case runDown = "Run down"

    public var id: String { rawValue }
}

public struct DayMetric: Codable, Identifiable, Equatable, Sendable {
    public var id: String { date }

    public let date: String
    public let sleepStart: String?
    public let sleepEnd: String?
    public let asleepH: Double?
    public let sleepNeedH: Double?
    public let hrvMs: Double?
    public let restingHr: Double?
    public let maxHr: Int?
    public let skinTempC: Double?
    public let spo2Pct: Double?
    public let sleepPerf: Double?
    public let recovery: Double?
    public let strain: Double?
    public let steps: Int?
    public let coverageH: Double?
    public let source: String?
    public let recoveryModel: String?
    public let wakeMin: Double?
    public let lightMin: Double?
    public let deepMin: Double?
    public let remMin: Double?
    public let stagesModel: String?

    enum CodingKeys: String, CodingKey {
        case date, recovery, strain, steps, source
        case sleepStart = "sleep_start"
        case sleepEnd = "sleep_end"
        case asleepH = "asleep_h"
        case sleepNeedH = "sleep_need_h"
        case hrvMs = "hrv_ms"
        case restingHr = "resting_hr"
        case maxHr = "max_hr"
        case skinTempC = "skin_temp_c"
        case spo2Pct = "spo2_pct"
        case sleepPerf = "sleep_perf"
        case coverageH = "coverage_h"
        case recoveryModel = "recovery_model"
        case wakeMin = "wake_min"
        case lightMin = "light_min"
        case deepMin = "deep_min"
        case remMin = "rem_min"
        case stagesModel = "stages_model"
    }

    public init(
        date: String,
        sleepStart: String? = nil,
        sleepEnd: String? = nil,
        asleepH: Double? = nil,
        sleepNeedH: Double? = nil,
        hrvMs: Double? = nil,
        restingHr: Double? = nil,
        maxHr: Int? = nil,
        skinTempC: Double? = nil,
        spo2Pct: Double? = nil,
        sleepPerf: Double? = nil,
        recovery: Double? = nil,
        strain: Double? = nil,
        steps: Int? = nil,
        coverageH: Double? = nil,
        source: String? = nil,
        recoveryModel: String? = nil,
        wakeMin: Double? = nil,
        lightMin: Double? = nil,
        deepMin: Double? = nil,
        remMin: Double? = nil,
        stagesModel: String? = nil
    ) {
        self.date = date
        self.sleepStart = sleepStart
        self.sleepEnd = sleepEnd
        self.asleepH = asleepH
        self.sleepNeedH = sleepNeedH
        self.hrvMs = hrvMs
        self.restingHr = restingHr
        self.maxHr = maxHr
        self.skinTempC = skinTempC
        self.spo2Pct = spo2Pct
        self.sleepPerf = sleepPerf
        self.recovery = recovery
        self.strain = strain
        self.steps = steps
        self.coverageH = coverageH
        self.source = source
        self.recoveryModel = recoveryModel
        self.wakeMin = wakeMin
        self.lightMin = lightMin
        self.deepMin = deepMin
        self.remMin = remMin
        self.stagesModel = stagesModel
    }

    public var recoveryBand: RecoveryBand? {
        guard let recovery else { return nil }
        if recovery >= 67 { return .recovered }
        if recovery >= 34 { return .steady }
        return .runDown
    }

    public var hasData: Bool {
        source != nil || recovery != nil || asleepH != nil || hrvMs != nil || restingHr != nil || strain != nil
    }

    public var hasSleepStages: Bool {
        (deepMin ?? 0) + (remMin ?? 0) + (lightMin ?? 0) + (wakeMin ?? 0) > 0
    }

    public var parsedDate: Date? {
        Self.isoDayFormatter.date(from: date)
    }

    private static let isoDayFormatter: DateFormatter = {
        let f = DateFormatter()
        f.calendar = Calendar(identifier: .gregorian)
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        return f
    }()
}

// MARK: - Life (`offbeat life --json`)

public struct LifeOverview: Codable, Equatable, Sendable {
    public let demo: Bool?
    public let date: String?
    public let healthMonitor: HealthMonitor?
    public let vo2Max: VO2MaxSummary?
    public let healthspan: HealthspanSummary?
    public let sleepCoach: SleepCoachSummary?
    public let workouts: [WorkoutSummary]?
    public let journal: JournalSection?

    enum CodingKeys: String, CodingKey {
        case demo, date, healthspan, workouts, journal
        case healthMonitor = "health_monitor"
        case vo2Max = "vo2_max"
        case sleepCoach = "sleep_coach"
    }

    public init(
        demo: Bool? = nil,
        date: String? = nil,
        healthMonitor: HealthMonitor? = nil,
        vo2Max: VO2MaxSummary? = nil,
        healthspan: HealthspanSummary? = nil,
        sleepCoach: SleepCoachSummary? = nil,
        workouts: [WorkoutSummary]? = nil,
        journal: JournalSection? = nil
    ) {
        self.demo = demo
        self.date = date
        self.healthMonitor = healthMonitor
        self.vo2Max = vo2Max
        self.healthspan = healthspan
        self.sleepCoach = sleepCoach
        self.workouts = workouts
        self.journal = journal
    }
}

public struct HealthMonitorFlag: Codable, Identifiable, Equatable, Sendable {
    public let id: String
    public let signals: [String]?
    public let text: String

    public init(id: String, signals: [String]? = nil, text: String) {
        self.id = id
        self.signals = signals
        self.text = text
    }
}

public struct HealthMonitor: Codable, Equatable, Sendable {
    public let available: Bool
    public let date: String?
    public let inRangeCount: Int?
    public let outOfRangeCount: Int?
    public let statusSummary: String
    public let vitals: [HealthVital]
    public let flags: [HealthMonitorFlag]?

    enum CodingKeys: String, CodingKey {
        case available, date, vitals, flags
        case inRangeCount = "in_range_count"
        case outOfRangeCount = "out_of_range_count"
        case statusSummary = "status_summary"
    }

    public init(
        available: Bool,
        date: String? = nil,
        inRangeCount: Int? = nil,
        outOfRangeCount: Int? = nil,
        statusSummary: String,
        vitals: [HealthVital],
        flags: [HealthMonitorFlag]? = nil
    ) {
        self.available = available
        self.date = date
        self.inRangeCount = inRangeCount
        self.outOfRangeCount = outOfRangeCount
        self.statusSummary = statusSummary
        self.vitals = vitals
        self.flags = flags
    }
}

public struct HealthVital: Codable, Identifiable, Equatable, Sendable {
    public var id: String { key }
    public let key: String
    public let label: String
    public let unit: String?
    public let value: Double?
    public let baseline: Double?
    public let delta: Double?
    public let status: String
    public let note: String?

    public init(
        key: String,
        label: String,
        unit: String? = nil,
        value: Double? = nil,
        baseline: Double? = nil,
        delta: Double? = nil,
        status: String,
        note: String? = nil
    ) {
        self.key = key
        self.label = label
        self.unit = unit
        self.value = value
        self.baseline = baseline
        self.delta = delta
        self.status = status
        self.note = note
    }
}

public struct VO2MaxSummary: Codable, Equatable, Sendable {
    public let available: Bool
    public let value: Double?
    public let unit: String?
    public let category: VO2Category?
    public let delta30d: Double?
    public let methodNote: String?

    enum CodingKeys: String, CodingKey {
        case available, value, unit, category
        case delta30d = "delta_30d"
        case methodNote = "method_note"
    }

    public init(
        available: Bool,
        value: Double? = nil,
        unit: String? = "mL/kg/min",
        category: VO2Category? = nil,
        delta30d: Double? = nil,
        methodNote: String? = nil
    ) {
        self.available = available
        self.value = value
        self.unit = unit
        self.category = category
        self.delta30d = delta30d
        self.methodNote = methodNote
    }
}

public struct VO2Category: Codable, Equatable, Sendable {
    public let label: String
    public let referenceGood: Double?

    enum CodingKeys: String, CodingKey {
        case label
        case referenceGood = "reference_good"
    }

    public init(label: String, referenceGood: Double? = nil) {
        self.label = label
        self.referenceGood = referenceGood
    }
}

public struct HealthspanSummary: Codable, Equatable, Sendable {
    public let available: Bool
    public let offbeatAge: Double?
    public let chronologicalAge: Int?
    public let ageOffsetYears: Double?
    public let paceOfAging: Double?
    public let paceNote: String?
    public let profileHint: String?
    public let reason: String?

    enum CodingKeys: String, CodingKey {
        case available, reason
        case offbeatAge = "offbeat_age"
        case chronologicalAge = "chronological_age"
        case ageOffsetYears = "age_offset_years"
        case paceOfAging = "pace_of_aging"
        case paceNote = "pace_note"
        case profileHint = "profile_hint"
    }

    public init(
        available: Bool,
        offbeatAge: Double? = nil,
        chronologicalAge: Int? = nil,
        ageOffsetYears: Double? = nil,
        paceOfAging: Double? = nil,
        paceNote: String? = nil,
        profileHint: String? = nil,
        reason: String? = nil
    ) {
        self.available = available
        self.offbeatAge = offbeatAge
        self.chronologicalAge = chronologicalAge
        self.ageOffsetYears = ageOffsetYears
        self.paceOfAging = paceOfAging
        self.paceNote = paceNote
        self.profileHint = profileHint
        self.reason = reason
    }
}

public struct SleepCoachSummary: Codable, Equatable, Sendable {
    public let available: Bool
    public let baselineH: Double?
    public let debtH: Double?
    public let tonightNeedH: Double?
    public let wakeTime: String?
    public let plans: [SleepPlan]?
    public let consistency: SleepConsistency?

    enum CodingKeys: String, CodingKey {
        case available, plans, consistency
        case baselineH = "baseline_h"
        case debtH = "debt_h"
        case tonightNeedH = "tonight_need_h"
        case wakeTime = "wake_time"
    }

    public init(
        available: Bool,
        baselineH: Double? = nil,
        debtH: Double? = nil,
        tonightNeedH: Double? = nil,
        wakeTime: String? = nil,
        plans: [SleepPlan]? = nil,
        consistency: SleepConsistency? = nil
    ) {
        self.available = available
        self.baselineH = baselineH
        self.debtH = debtH
        self.tonightNeedH = tonightNeedH
        self.wakeTime = wakeTime
        self.plans = plans
        self.consistency = consistency
    }
}

public struct SleepPlan: Codable, Identifiable, Equatable, Sendable {
    public var id: String { goal }
    public let goal: String
    public let label: String
    public let sleepH: Double
    public let inBedH: Double
    public let bedtime: String

    enum CodingKeys: String, CodingKey {
        case goal, label, bedtime
        case sleepH = "sleep_h"
        case inBedH = "in_bed_h"
    }

    public init(goal: String, label: String, sleepH: Double, inBedH: Double, bedtime: String) {
        self.goal = goal
        self.label = label
        self.sleepH = sleepH
        self.inBedH = inBedH
        self.bedtime = bedtime
    }
}

public struct SleepConsistency: Codable, Equatable, Sendable {
    public let available: Bool
    public let score: Int?

    public init(available: Bool, score: Int?) {
        self.available = available
        self.score = score
    }
}

public struct WorkoutSummary: Codable, Identifiable, Equatable, Sendable {
    public let id: String
    public let date: String
    public let start: String?
    public let end: String?
    public let durationMin: Double?
    public let avgHr: Double?
    public let maxHr: Double?
    public let strain: Double?
    public let caloriesKcal: Double?
    public let label: String
    public let source: String?

    enum CodingKeys: String, CodingKey {
        case id, date, start, end, strain, label, source
        case durationMin = "duration_min"
        case avgHr = "avg_hr"
        case maxHr = "max_hr"
        case caloriesKcal = "calories_kcal"
    }

    public init(
        id: String,
        date: String,
        start: String? = nil,
        end: String? = nil,
        durationMin: Double? = nil,
        avgHr: Double? = nil,
        maxHr: Double? = nil,
        strain: Double? = nil,
        caloriesKcal: Double? = nil,
        label: String,
        source: String? = nil
    ) {
        self.id = id
        self.date = date
        self.start = start
        self.end = end
        self.durationMin = durationMin
        self.avgHr = avgHr
        self.maxHr = maxHr
        self.strain = strain
        self.caloriesKcal = caloriesKcal
        self.label = label
        self.source = source
    }
}

public struct JournalSection: Codable, Equatable, Sendable {
    public let entries: [JournalEntry]

    public init(entries: [JournalEntry]) {
        self.entries = entries
    }
}

public struct JournalEntry: Codable, Identifiable, Equatable, Sendable {
    public var id: String { "\(date):\(behavior)" }
    public let date: String
    public let behavior: String
    public let label: String
    public let value: Bool
    public let notes: String?
    public let source: String?

    public init(date: String, behavior: String, label: String, value: Bool, notes: String? = nil, source: String? = nil) {
        self.date = date
        self.behavior = behavior
        self.label = label
        self.value = value
        self.notes = notes
        self.source = source
    }
}
