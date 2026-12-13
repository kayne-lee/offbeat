import XCTest
@testable import OffbeatCore

final class OffbeatCoreTests: XCTestCase {
    func testDecodeStatusDocument() throws {
        let json = """
        {
          "schema_version": 1,
          "command": "status",
          "ok": true,
          "error": null,
          "strap": {
            "name": "WHOOP 5.0",
            "battery_pct": 78.0,
            "firmware": "50.35.2.0",
            "unsynced_hours": 1.5,
            "memory_days": 14
          },
          "database": {
            "path": "/Users/test/Library/Application Support/offbeat/offbeat.db",
            "exists": true,
            "last_sync": "2026-04-01T08:15:00-07:00",
            "data_start": "2026-01-01T00:00:00-08:00",
            "data_end": "2026-04-01T08:14:59-07:00",
            "counts": {
              "biometric_records": 123456,
              "raw_frames": 4500,
              "syncs": 12,
              "whoop_cycles": 30,
              "whoop_sleeps": 30,
              "whoop_workouts": 14,
              "whoop_journal": 60
            }
          }
        }
        """

        let doc = try JSONDecoder().decode(StatusDocument.self, from: Data(json.utf8))
        XCTAssertEqual(doc.schemaVersion, 1)
        XCTAssertTrue(doc.ok)
        XCTAssertNil(doc.error)
        XCTAssertEqual(doc.strap?.name, "WHOOP 5.0")
        XCTAssertEqual(doc.strap?.batteryPct, 78.0)
        XCTAssertEqual(doc.strap?.unsyncedHours, 1.5)
        XCTAssertEqual(doc.database?.exists, true)
        XCTAssertEqual(doc.database?.counts?.biometricRecords, 123456)
        XCTAssertEqual(doc.database?.counts?.whoopJournal, 60)
    }

    func testDecodeReportDocumentAndRecoveryBands() throws {
        let json = """
        {
          "schema_version": 1,
          "command": "report",
          "ok": true,
          "error": null,
          "days_requested": 3,
          "days": [
            {
              "date": "2026-03-30",
              "sleep_start": "23:10",
              "sleep_end": "06:50",
              "asleep_h": 7.3,
              "sleep_need_h": 7.8,
              "hrv_ms": 74.2,
              "resting_hr": 51.0,
              "max_hr": 172,
              "skin_temp_c": 33.7,
              "spo2_pct": 98.1,
              "sleep_perf": 94.0,
              "recovery": 82.0,
              "strain": 13.4,
              "steps": 10240,
              "coverage_h": 23.8,
              "source": "strap",
              "recovery_model": "personal",
              "wake_min": 22.0,
              "light_min": 240.0,
              "deep_min": 96.0,
              "rem_min": 102.0,
              "stages_model": "personalized"
            },
            {
              "date": "2026-03-31",
              "recovery": 50.0,
              "source": "whoop"
            },
            {
              "date": "2026-04-01",
              "recovery": 24.0,
              "source": "strap"
            }
          ]
        }
        """

        let doc = try JSONDecoder().decode(ReportDocument.self, from: Data(json.utf8))
        XCTAssertEqual(doc.daysRequested, 3)
        XCTAssertEqual(doc.days.count, 3)
        XCTAssertEqual(doc.days[0].recoveryBand, .recovered)
        XCTAssertEqual(doc.days[1].recoveryBand, .steady)
        XCTAssertEqual(doc.days[2].recoveryBand, .runDown)
        XCTAssertTrue(doc.days[0].hasSleepStages)
        XCTAssertFalse(doc.days[1].hasSleepStages)
        XCTAssertEqual(doc.days[0].deepMin, 96.0)
    }

    func testDecodeSyncDocumentWithError() throws {
        let json = """
        {
          "schema_version": 1,
          "command": "sync",
          "ok": false,
          "error": {"code": "strap_not_found", "message": "No WHOOP strap nearby."},
          "strap_name": null,
          "complete": false,
          "chunks": 0,
          "new_records": 0,
          "seconds": null,
          "newest_record": null
        }
        """

        let doc = try JSONDecoder().decode(SyncDocument.self, from: Data(json.utf8))
        XCTAssertFalse(doc.ok)
        XCTAssertEqual(doc.error?.code, "strap_not_found")
        XCTAssertFalse(doc.complete)
        XCTAssertEqual(doc.newRecords, 0)
    }

    func testDecodeLifeOverview() throws {
        let json = """
        {
          "demo": false,
          "date": "2026-04-01",
          "health_monitor": {
            "available": true,
            "date": "2026-04-01",
            "in_range_count": 4,
            "out_of_range_count": 1,
            "status_summary": "1 vital outside your normal range.",
            "vitals": [
              {"key": "resting_hr", "label": "Resting HR", "unit": "bpm", "value": 58.0, "baseline": 52.0, "delta": 6.0, "status": "elevated", "note": "higher than your normal"}
            ],
            "flags": [
              {
                "id": "body_strain",
                "signals": ["skin_temp_c", "resting_hr"],
                "text": "Skin temperature higher and resting heart rate higher than your normal."
              }
            ]
          },
          "vo2_max": {
            "available": true,
            "value": 48.2,
            "unit": "mL/kg/min",
            "category": {"label": "Excellent", "reference_good": 43.0},
            "delta_30d": 0.9,
            "method_note": "HUNT model"
          },
          "healthspan": {
            "available": true,
            "offbeat_age": 29.4,
            "chronological_age": 32,
            "age_offset_years": -2.6,
            "pace_of_aging": 0.91,
            "profile_hint": null
          },
          "sleep_coach": {
            "available": true,
            "baseline_h": 8.0,
            "debt_h": 0.5,
            "tonight_need_h": 8.3,
            "wake_time": "07:00",
            "plans": [
              {"goal": "peak", "label": "Peak (100%)", "sleep_h": 8.3, "in_bed_h": 9.0, "bedtime": "22:00"}
            ],
            "consistency": {"available": true, "score": 84}
          },
          "workouts": [
            {"id": "strap:1", "date": "2026-04-01", "start": "07:30", "end": "08:15", "duration_min": 45.0, "avg_hr": 148.0, "max_hr": 175.0, "strain": 12.1, "calories_kcal": 490.0, "label": "Running", "source": "strap"}
          ],
          "journal": {
            "entries": [
              {"date": "2026-04-01", "behavior": "magnesium", "label": "Magnesium", "value": true, "notes": null, "source": "local"}
            ]
          }
        }
        """

        let life = try JSONDecoder().decode(LifeOverview.self, from: Data(json.utf8))
        XCTAssertEqual(life.healthMonitor?.outOfRangeCount, 1)
        XCTAssertEqual(life.healthMonitor?.flags?.first?.id, "body_strain")
        XCTAssertEqual(life.healthMonitor?.flags?.first?.signals, ["skin_temp_c", "resting_hr"])
        XCTAssertEqual(life.vo2Max?.category?.label, "Excellent")
        XCTAssertEqual(life.healthspan?.offbeatAge, 29.4)
        XCTAssertEqual(life.sleepCoach?.plans?.first?.bedtime, "22:00")
        XCTAssertEqual(life.workouts?.first?.label, "Running")
        XCTAssertEqual(life.journal?.entries.first?.value, true)
    }

    func testDemoDataIntegrity() {
        let bundle = DemoData.generate(daysCount: 90)
        XCTAssertEqual(bundle.days.count, 90)
        XCTAssertTrue(bundle.status.ok)
        XCTAssertNotNil(bundle.status.strap?.batteryPct)

        for day in bundle.days {
            XCTAssertNotNil(day.parsedDate)
            XCTAssertNotNil(day.recovery)
            XCTAssertGreaterThanOrEqual(day.recovery ?? -1, 0)
            XCTAssertLessThanOrEqual(day.recovery ?? 101, 100)
            XCTAssertGreaterThan(day.asleepH ?? 0, 0)
            XCTAssertTrue(day.hasSleepStages)
        }

        XCTAssertEqual(bundle.life.healthMonitor?.vitals.count, 5)
        XCTAssertFalse(bundle.life.workouts?.isEmpty ?? true)
        XCTAssertFalse(bundle.life.journal?.entries.isEmpty ?? true)
    }

    @MainActor
    func testAppStoreFilteringAndSlices() {
        let suiteName = "dev.getoffbeat.tests.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suiteName)!
        defer { defaults.removePersistentDomain(forName: suiteName) }

        let store = AppStore(defaults: defaults)
        store.loadDemoData()

        XCTAssertEqual(store.days.count, 90)
        XCTAssertNotNil(store.latestDay)
        XCTAssertFalse(store.todayWorkouts.isEmpty)
        XCTAssertFalse(store.recentJournalEntries.isEmpty)

        store.trendRange = .week
        XCTAssertEqual(store.trendDays.count, 7)
        store.trendRange = .month
        XCTAssertEqual(store.trendDays.count, 30)
        store.trendRange = .quarter
        XCTAssertEqual(store.trendDays.count, 90)

        store.nightFilter = .all
        let allCount = store.filteredNights.count
        XCTAssertEqual(allCount, 90)

        store.nightFilter = .recovered
        XCTAssertTrue(store.filteredNights.allSatisfy { $0.recoveryBand == .recovered })

        store.nightFilter = .steady
        XCTAssertTrue(store.filteredNights.allSatisfy { $0.recoveryBand == .steady })

        store.nightFilter = .runDown
        XCTAssertTrue(store.filteredNights.allSatisfy { $0.recoveryBand == .runDown })

        // Verify partition sums to total
        let recCount = store.days.filter { $0.recoveryBand == .recovered }.count
        let steadyCount = store.days.filter { $0.recoveryBand == .steady }.count
        let runDownCount = store.days.filter { $0.recoveryBand == .runDown }.count
        XCTAssertEqual(recCount + steadyCount + runDownCount, allCount)
    }

    @MainActor
    func testThemePreferenceAndDayNavigation() {
        let suiteName = "dev.getoffbeat.tests.nav.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suiteName)!
        defer { defaults.removePersistentDomain(forName: suiteName) }

        let store = AppStore(defaults: defaults)
        store.loadDemoData()

        // Theme cycling & persistence
        XCTAssertEqual(store.themePreference, .system)
        store.cycleTheme()
        XCTAssertEqual(store.themePreference, .light)
        store.cycleTheme()
        XCTAssertEqual(store.themePreference, .dark)

        let reloaded = AppStore(defaults: defaults)
        XCTAssertEqual(reloaded.themePreference, .dark)

        // Day stepping & opening from Nights
        XCTAssertTrue(store.canStepBackward)
        XCTAssertFalse(store.canStepForward)
        let latest = store.activeDay?.date
        store.stepDay(-1)
        XCTAssertNotEqual(store.activeDay?.date, latest)
        XCTAssertTrue(store.canStepForward)

        let firstDate = store.days.first!.date
        store.selectedSection = .nights
        store.openDay(firstDate)
        XCTAssertEqual(store.selectedSection, .today)
        XCTAssertEqual(store.activeDay?.date, firstDate)
        XCTAssertFalse(store.canStepBackward)
    }
}
