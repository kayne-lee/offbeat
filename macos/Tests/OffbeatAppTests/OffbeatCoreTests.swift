import XCTest
@testable import OffbeatCore

final class OffbeatCoreTests: XCTestCase {
    // MARK: - Helper for temporary mock CLI scripts

    private func makeMockCLI(script: String) throws -> URL {
        let dir = FileManager.default.temporaryDirectory
            .appendingPathComponent("offbeat-tests-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let file = dir.appendingPathComponent("mock-offbeat")
        try ("#!/bin/sh\n" + script + "\n").write(to: file, atomically: true, encoding: .utf8)
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: file.path)
        addTeardownBlock {
            try? FileManager.default.removeItem(at: dir)
        }
        return file
    }

    // MARK: - Core JSON Decoding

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

    func testDecodeReportDocumentWithNormalsAndRecoveryBands() throws {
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
          ],
          "normals": [
            {
              "date": "2026-03-30",
              "source": "strap",
              "metrics": {
                "hrv_ms": {"value": 74.2, "n": 28, "baseline": 68.0, "delta": 6.2, "z": 1.1, "direction": "above", "unusual": false, "note": null},
                "sleep_start": {"value": "23:10", "n": 28, "baseline": "22:55", "delta": 15.0, "z": 0.5, "direction": "above", "unusual": false, "note": null}
              },
              "flags": []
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
        XCTAssertEqual(doc.normals?.count, 1)
        XCTAssertEqual(doc.normals?.first?.metrics["hrv_ms"]?.value?.doubleValue, 74.2)
        XCTAssertEqual(doc.normals?.first?.metrics["sleep_start"]?.value?.stringValue, "23:10")
        XCTAssertEqual(doc.normals?.first?.metrics["sleep_start"]?.baseline?.stringValue, "22:55")
    }

    func testDecodeDayDetailDocument() throws {
        let json = """
        {
          "schema_version": 1,
          "command": "day",
          "ok": true,
          "error": null,
          "date": "2026-04-01",
          "minutes": [
            {"t": 1775000000, "hr": 52, "state": "SLEEP"},
            {"t": 1775000060, "hr": 148, "state": "WAKE"}
          ],
          "activities": [
            {
              "id": "strap:1775000060",
              "date": "2026-04-01",
              "start": "07:30",
              "end": "08:15",
              "start_ts": 1775000060,
              "end_ts": 1775002760,
              "duration_min": 45,
              "label": "Running",
              "auto_label": "Running",
              "custom_label": false,
              "feedback_status": "unconfirmed",
              "confidence": "high",
              "confidence_score": 0.92,
              "candidates": [{"sport": "Running", "confidence": 0.92, "source": "model"}],
              "reason": "cadence 170 spm",
              "avg_hr": 148,
              "max_hr": 174,
              "strain": 12.1,
              "calories_kcal": 480,
              "source": "strap",
              "strava_uploaded": true,
              "strava_activity_id": 998877
            }
          ],
          "sport_catalog": ["Running", "Cycling", "Strength Training"],
          "stages": {
            "date": "2026-04-01",
            "available": true,
            "personalized": true,
            "model": "personalized",
            "epoch_seconds": 30,
            "sleep_start": 1774990000,
            "sleep_end": 1775018000,
            "totals_min": {"wake": 18.0, "light": 230.0, "deep": 96.0, "rem": 106.0},
            "personal_nights": 21,
            "epochs": [{"t": 1774990000, "stage": "deep", "probs": {"wake": 0.05, "light": 0.15, "deep": 0.75, "rem": 0.05}}]
          }
        }
        """

        let doc = try JSONDecoder().decode(DayDetailDocument.self, from: Data(json.utf8))
        XCTAssertTrue(doc.ok)
        XCTAssertEqual(doc.date, "2026-04-01")
        XCTAssertEqual(doc.minutes.count, 2)
        XCTAssertEqual(doc.activities.first?.candidates?.first?.sport, "Running")
        XCTAssertEqual(doc.activities.first?.stravaUploaded, true)
        XCTAssertEqual(doc.activities.first?.stravaActivityId, 998877)
        XCTAssertEqual(doc.sportCatalog, ["Running", "Cycling", "Strength Training"])
        XCTAssertEqual(doc.stages?.available, true)
        XCTAssertEqual(doc.stages?.totalsMin?.deep, 96.0)
        XCTAssertEqual(doc.stages?.epochs.first?.stage, "deep")
    }

    func testDecodeFull14SectionLifeOverview() throws {
        let json = """
        {
          "demo": false,
          "date": "2026-04-01",
          "profile": {
            "birth_year": 1993, "age": null, "sex": "female", "height_cm": 168.0, "weight_kg": 62.0,
            "max_hr": 188, "sleep_baseline_h": 7.8, "wake_time": "07:00", "cycle_tracking": true,
            "effective_age": 33, "bmi": 22.0, "bmr_kcal": 1390.0, "empty": false
          },
          "health_monitor": {
            "available": true, "date": "2026-04-01", "source": "strap",
            "in_range_count": 4, "out_of_range_count": 1,
            "status_summary": "1 vital outside your normal range.",
            "vitals": [
              {"key": "resting_hr", "label": "Resting HR", "unit": "bpm", "value": 58.0, "baseline": 52.0, "delta": 6.0, "z": 2.4, "n": 28, "status": "elevated", "note": "higher than your normal", "source": "strap"}
            ],
            "flags": [{"id": "body_strain", "signals": ["skin_temp_c", "resting_hr"], "text": "Elevated signals."}]
          },
          "vo2_max": {
            "available": true, "value": 48.2, "unit": "mL/kg/min", "method": "hunt_nes_2011",
            "category": {"label": "Excellent", "reference_good": 43.0},
            "delta_30d": 0.9, "method_note": "HUNT model",
            "series": [{"date": "2026-04-01", "vo2_max": 48.2, "uth_2004": 49.0, "nes_2011": 47.8, "rhr_norm": 52.0}]
          },
          "healthspan": {
            "available": true, "offbeat_age": 29.4, "chronological_age": 33,
            "age_offset_years": -3.6, "pace_of_aging": 0.91, "factors_used": 1, "factors_possible": 7,
            "factors": [{"key": "vo2_max", "label": "VO2 max", "value": 48.2, "unit": "mL/kg/min", "target": "≥43", "log_hr": -0.15, "years_impact": -1.4, "citation": "Mandsager 2018"}]
          },
          "hr_zones": {
            "boundaries": {"method": "karvonen", "hr_max": 188, "rhr": 52.0, "zones": [{"zone": 1, "name": "Restorative", "pct_min": 50, "pct_max": 60, "bpm_min": 120, "bpm_max": 134}]},
            "day": {"available": true, "zones": {"z1": 12.0, "z2": 20.0}, "z1_3_min": 32.0, "z4_5_min": 8.0, "total_active_min": 40.0},
            "weekly_z1_3_min": 180.0, "weekly_z4_5_min": 45.0
          },
          "calories": {"available": true, "total_kcal": 2150, "bmr_kcal": 1390, "active_kcal": 760, "partial": false, "source": "strap"},
          "stress": {
            "available": true, "date": "2026-04-01", "avg_score": 1.15, "peak_score": 2.4,
            "low_min": 400, "medium_min": 210, "high_min": 35, "activity_min": 45,
            "points": [{"t": 1775000000, "score": 0.85, "zone": "low", "hr": 66, "hrv_ms": 58.2, "state": "awake"}]
          },
          "sleep_coach": {
            "available": true, "baseline_h": 7.8, "strain_add_h": 0.3, "debt_h": 0.5, "debt_add_h": 0.2,
            "tonight_need_h": 8.3, "wake_time": "07:00",
            "plans": [{"goal": "peak", "label": "Peak (100%)", "sleep_h": 8.3, "in_bed_h": 9.0, "bedtime": "22:00"}],
            "consistency": {"available": true, "score": 84, "bedtime_sd_min": 16.5, "wake_sd_min": 12.0},
            "series": [{"date": "2026-04-01", "need_h": 8.3, "asleep_h": 7.6, "debt_h": 0.5}]
          },
          "strain_target": {"available": true, "recovery": 82, "zone": "green", "label": "Ready to push", "target_min": 13.5, "target_max": 17.5, "current_strain": 12.1, "status": "below_target"},
          "workouts": [
            {"id": "strap:1", "date": "2026-04-01", "start": "07:30", "end": "08:15", "duration_min": 45.0, "avg_hr": 148.0, "max_hr": 175.0, "strain": 12.1, "calories_kcal": 490.0, "label": "Running", "feedback_status": "confirmed", "candidates": [{"sport": "Running", "confidence": 0.9}], "source": "strap", "strava_uploaded": true, "strava_activity_id": 42}
          ],
          "sport_catalog": ["Running", "Cycling"],
          "respiratory_rate": {"latest": 14.5, "unit": "rpm", "source": "strap_rsa", "series": [{"date": "2026-04-01", "rpm": 14.5, "source": "strap_rsa"}]},
          "journal": {
            "entries": [{"date": "2026-04-01", "behavior": "magnesium", "label": "Magnesium", "value": true, "notes": null, "source": "local"}],
            "impact": {
              "behaviors": [{"behavior": "magnesium", "label": "Magnesium", "n_yes": 20, "n_no": 15, "status": "ok", "outcomes": {"recovery": {"label": "Recovery", "unit": "%", "status": "ok", "effect": 5.4, "ci_low": 1.1, "ci_high": 9.7, "significant": true}}}],
              "catalog": [{"key": "magnesium", "label": "Magnesium"}],
              "min_group_n": 5, "min_total_n": 14
            }
          },
          "reports": {
            "weekly": {"period": "weekly", "span_days": 7, "days_with_data": 7, "recovery_zones": {"green": 5, "yellow": 2, "red": 0}, "metrics": {"recovery": {"current": 78.0, "previous": 71.0, "delta": 7.0, "pct_change": 9.9}}},
            "monthly": {"period": "monthly", "span_days": 30, "days_with_data": 29, "recovery_zones": {"green": 18, "yellow": 9, "red": 2}, "metrics": {"recovery": {"current": 74.0, "previous": 70.0, "delta": 4.0, "pct_change": 5.7}}}
          },
          "cycle": {
            "enabled": true, "available": true, "cycle_day": 18, "avg_cycle_length": 28,
            "last_period_start": "2026-03-15", "predicted_next_period": "2026-04-12",
            "phase": "Luteal", "temp_shift_date": "2026-03-29", "follicular_temp_c": 33.4, "latest_temp_c": 33.7, "temp_delta_c": 0.3,
            "logged_starts": [{"start_date": "2026-03-15", "notes": null}]
          }
        }
        """

        let life = try JSONDecoder().decode(LifeOverview.self, from: Data(json.utf8))
        XCTAssertEqual(life.profile?.effectiveAge, 33)
        XCTAssertEqual(life.healthMonitor?.vitals.first?.z, 2.4)
        XCTAssertEqual(life.vo2Max?.series?.first?.vo2Max, 48.2)
        XCTAssertEqual(life.healthspan?.factors?.first?.yearsImpact, -1.4)
        XCTAssertEqual(life.hrZones?.boundaries?.zones?.first?.bpmMin, 120)
        XCTAssertEqual(life.calories?.totalKcal, 2150)
        XCTAssertEqual(life.stress?.points?.first?.score, 0.85)
        XCTAssertEqual(life.sleepCoach?.strainAddH, 0.3)
        XCTAssertEqual(life.sleepCoach?.debtAddH, 0.2)
        XCTAssertEqual(life.strainTarget?.targetMax, 17.5)
        XCTAssertEqual(life.workouts?.first?.stravaActivityId, 42)
        XCTAssertEqual(life.respiratoryRate?.latest, 14.5)
        XCTAssertEqual(life.journal?.impact?.behaviors.first?.outcomes["recovery"]?.effect, 5.4)
        XCTAssertEqual(life.reports?.weekly?.recoveryZones?.green, 5)
        XCTAssertEqual(life.cycle?.phase, "Luteal")
    }

    func testDecodeAuxiliaryDocuments() throws {
        let alarmJSON = #"{"schema_version":1,"command":"alarm","ok":true,"error":null,"action":"show","strap_name":"WHOOP 5.0","enabled":true,"alarm_unix_s":1775026800,"alarm_time":"07:00","alarm_iso":"2026-04-01T07:00:00-07:00"}"#
        let alarm = try JSONDecoder().decode(AlarmDocument.self, from: Data(alarmJSON.utf8))
        XCTAssertEqual(alarm.enabled, true)
        XCTAssertEqual(alarm.alarmTime, "07:00")

        let doctorJSON = #"{"schema_version":1,"command":"doctor","ok":true,"error":null,"checks":[{"id":"python","status":"ok","message":"Python 3.13","fix":null}]}"#
        let doctor = try JSONDecoder().decode(DoctorDocument.self, from: Data(doctorJSON.utf8))
        XCTAssertEqual(doctor.checks.first?.id, "python")

        let stravaJSON = #"{"schema_version":1,"command":"strava","ok":true,"error":null,"action":"status","connected":true,"configured":true,"athlete_name":"Alex","uploaded_count":5}"#
        let strava = try JSONDecoder().decode(StravaStatusDocument.self, from: Data(stravaJSON.utf8))
        XCTAssertEqual(strava.athleteName, "Alex")
        XCTAssertEqual(strava.uploadedCount, 5)

        let calJSON = #"{"version":1,"active":true,"reason":"calibrated","days_used":45,"personal_mae":4.2,"default_mae":7.1,"rhr_offset":4.5,"hrv_scale":1.02}"#
        let cal = try JSONDecoder().decode(CalibrationDocument.self, from: Data(calJSON.utf8))
        XCTAssertTrue(cal.active)
        XCTAssertEqual(cal.personalMae, 4.2)

        let exportJSON = #"{"schema_version":1,"command":"export","ok":true,"error":null,"format":"csv","files":["/tmp/daily.csv","/tmp/seconds.csv"]}"#
        let exp = try JSONDecoder().decode(ExportDocument.self, from: Data(exportJSON.utf8))
        XCTAssertEqual(exp.files?.count, 2)

        let backupJSON = #"{"schema_version":1,"command":"backup","ok":true,"error":null,"path":"/tmp/b.db","size_bytes":4096,"kept":3,"pruned":[],"integrity_ok":true}"#
        let bak = try JSONDecoder().decode(BackupDocument.self, from: Data(backupJSON.utf8))
        XCTAssertEqual(bak.integrityOk, true)

        let importJSON = #"{"schema_version":1,"command":"import","ok":true,"error":null,"counts":{"cycles":10,"sleeps":10,"workouts":4,"journal":20},"first_date":"2026-01-01","last_date":"2026-01-10"}"#
        let imp = try JSONDecoder().decode(ImportDocument.self, from: Data(importJSON.utf8))
        XCTAssertEqual(imp.counts?.cycles, 10)

        let liveJSON = #"{"type":"hr","t":1775000001.5,"bpm":68,"rr_ms":[880,890]}"#
        let live = try JSONDecoder().decode(LiveEvent.self, from: Data(liveJSON.utf8))
        XCTAssertEqual(live.bpm, 68)
        XCTAssertEqual(live.rrMs, [880, 890])
    }

    // MARK: - Process Reliability (Timeout, Cancellation, SIGABRT, Non-OK Status)

    func testProcessTimeoutKillsSleepingChild() async {
        let cli = OffbeatCLI(executableOverride: "/bin/sleep")
        let start = Date()
        do {
            _ = try await cli.runRaw(args: ["10"], timeout: 0.2)
            XCTFail("Expected timeout error")
        } catch let err as OffbeatCLIError {
            if case .timedOut = err {
                XCTAssertLessThan(Date().timeIntervalSince(start), 3.0)
            } else {
                XCTFail("Expected .timedOut, got \(err)")
            }
        } catch {
            XCTFail("Unexpected error: \(error)")
        }
    }

    func testTaskCancellationTerminatesSleepingChild() async {
        let cli = OffbeatCLI(executableOverride: "/bin/sleep")
        let start = Date()
        let task = Task {
            try await cli.runRaw(args: ["10"], timeout: 10)
        }
        try? await Task.sleep(for: .milliseconds(150))
        task.cancel()
        do {
            _ = try await task.value
            XCTFail("Expected cancellation error")
        } catch let err as OffbeatCLIError {
            XCTAssertEqual(err, .cancelled)
            XCTAssertLessThan(Date().timeIntervalSince(start), 3.0)
        } catch is CancellationError {
            XCTAssertLessThan(Date().timeIntervalSince(start), 3.0)
        } catch {
            XCTFail("Unexpected error: \(error)")
        }
    }

    func testOverrideNotExecutableErrorDistinguishedFromNotFound() async {
        let missing = "/tmp/nonexistent-offbeat-\(UUID().uuidString)"
        let cli = OffbeatCLI(executableOverride: missing)
        XCTAssertEqual(cli.resolvedInvocationDescription, "Override not executable: \(missing)")
        do {
            _ = try await cli.fetchStatus(offline: true)
            XCTFail("Expected overrideNotExecutable")
        } catch let err as OffbeatCLIError {
            XCTAssertEqual(err, .overrideNotExecutable(missing))
            XCTAssertEqual(err.code, "cli_override_invalid")
        } catch {
            XCTFail("Unexpected error: \(error)")
        }
    }

    func testSigabrtAndEmptyStderrErrorMapping() {
        let sigabrt = OffbeatCLI.classifyFailure(terminationReason: .uncaughtSignal, terminationStatus: 6, stderr: Data())
        XCTAssertEqual(sigabrt?.code, "sigabrt")
        XCTAssertTrue(sigabrt?.errorDescription?.contains("System Settings → Privacy & Security → Bluetooth") == true)

        let exit134 = OffbeatCLI.classifyFailure(terminationReason: .exit, terminationStatus: 134, stderr: Data())
        XCTAssertEqual(exit134?.code, "sigabrt")

        let emptyStderr = OffbeatCLI.classifyFailure(terminationReason: .exit, terminationStatus: 2, stderr: Data())
        XCTAssertEqual(emptyStderr?.code, "exit_2")
        XCTAssertTrue(emptyStderr?.errorDescription?.contains("System Settings → Privacy & Security → Bluetooth") == true)
    }

    func testFetchStatusOnlineThrowsWhenNotOkEvenWithDatabase() async throws {
        let mock = try makeMockCLI(script: """
        cat <<'EOF'
        {"schema_version":1,"command":"status","ok":false,"error":{"code":"strap_not_found","message":"No WHOOP strap nearby."},"strap":null,"database":{"path":"/tmp/x.db","exists":true,"last_sync":null,"data_start":null,"data_end":null,"counts":{"biometric_records":10,"raw_frames":1,"syncs":1,"whoop_cycles":0,"whoop_sleeps":0,"whoop_workouts":0,"whoop_journal":0}}}
        EOF
        exit 2
        """)
        let cli = OffbeatCLI(executableOverride: mock.path)
        do {
            _ = try await cli.fetchStatus(offline: false)
            XCTFail("Expected commandFailed even when database != nil")
        } catch let err as OffbeatCLIError {
            XCTAssertEqual(err, .commandFailed(code: "strap_not_found", message: "No WHOOP strap nearby."))
        }
    }

    // MARK: - AppStore Scheduling, Demo Fallback, Empty DB, Skipped Sync, Formatters

    @MainActor
    func testDefaultHourlyAutoSyncAndExplicitOffRespected() {
        let suiteName = "dev.getoffbeat.tests.autosync.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suiteName)!
        defer { defaults.removePersistentDomain(forName: suiteName) }

        let fresh = AppStore(defaults: defaults)
        XCTAssertEqual(fresh.autoSyncInterval, .hour1)
        XCTAssertTrue(fresh.notificationsEnabled)

        fresh.autoSyncInterval = .off
        fresh.notificationsEnabled = false

        let reloaded = AppStore(defaults: defaults)
        XCTAssertEqual(reloaded.autoSyncInterval, .off)
        XCTAssertFalse(reloaded.notificationsEnabled)
    }

    @MainActor
    func testEphemeralDemoFallbackDoesNotPersistDemoMode() async {
        let suiteName = "dev.getoffbeat.tests.ephemeral.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suiteName)!
        defer { defaults.removePersistentDomain(forName: suiteName) }

        let store = AppStore(defaults: defaults)
        store.cliPathOverride = "/tmp/nonexistent-cli-\(UUID().uuidString)"

        await store.refresh(autoFallbackToDemo: true)
        XCTAssertTrue(store.demoMode)
        XCTAssertTrue(store.isEphemeralDemoFallback)
        XCTAssertNil(defaults.object(forKey: "offbeat.demoMode"))

        // Relaunching after CLI is installed loads real mode by default.
        let relaunched = AppStore(defaults: defaults)
        XCTAssertFalse(relaunched.demoMode)
        XCTAssertFalse(relaunched.isEphemeralDemoFallback)
    }

    func testFetchReportFallsBackWhenOlderCLIRejectsWithNormals() async throws {
        let mock = try makeMockCLI(script: """
        for arg in "$@"; do
          if [ "$arg" = "--with-normals" ]; then
            echo "offbeat report: error: unrecognized arguments: --with-normals" >&2
            exit 2
          fi
        done
        echo '{"schema_version":1,"command":"report","ok":true,"error":null,"days":[{"date":"2026-04-01","recovery":80.0,"asleep_h":7.5,"hrv_ms":65.0,"source":"strap"}]}'
        """)
        let cli = OffbeatCLI(executableOverride: mock.path)
        let doc = try await cli.fetchReport(days: 7, withNormals: true)
        XCTAssertEqual(doc.days.count, 1)
        XCTAssertEqual(doc.days.first?.recovery, 80.0)
        XCTAssertNil(doc.normals)
    }

    @MainActor
    func testZeroNightsEmptyDatabaseShowsEmptyState() {
        let suiteName = "dev.getoffbeat.tests.empty.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suiteName)!
        defer { defaults.removePersistentDomain(forName: suiteName) }

        let store = AppStore(defaults: defaults)
        store.days = [
            DayMetric(date: "2026-03-30"),
            DayMetric(date: "2026-03-31"),
            DayMetric(date: "2026-04-01")
        ]
        XCTAssertFalse(store.hasAnyRecordedData)
        XCTAssertNil(store.latestDay)
        XCTAssertNil(store.activeDay)
    }

    @MainActor
    func testBackgroundSyncSkippedAlreadyRunningClearsError() async throws {
        let mock = try makeMockCLI(script: """
        echo '{"schema_version":1,"command":"sync","ok":true,"error":null,"strap_name":null,"complete":false,"chunks":0,"new_records":0,"seconds":null,"newest_record":null,"skipped":"already_running"}'
        """)
        let suiteName = "dev.getoffbeat.tests.skipped.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suiteName)!
        defer { defaults.removePersistentDomain(forName: suiteName) }

        let store = AppStore(defaults: defaults)
        store.cliPathOverride = mock.path
        await store.syncNow(maxMinutes: 5, background: true)
        XCTAssertNil(store.lastError)
        XCTAssertNil(store.lastErrorCode)
        XCTAssertFalse(store.lastSyncMessage?.contains("Stopped early") ?? false)
    }

    @MainActor
    func testSyncNowPopulatesLiveStrapTelemetry() async throws {
        let mock = try makeMockCLI(script: """
        case "$1" in
          sync)
            echo '{"schema_version":1,"command":"sync","ok":true,"error":null,"strap_name":"WHOOP 5B00418585","complete":true,"chunks":1,"new_records":21,"seconds":3.2,"newest_record":"2026-12-13T21:55:00Z","skipped":null}'
            ;;
          status)
            for arg in "$@"; do
              if [ "$arg" = "--offline" ]; then
                echo '{"schema_version":1,"command":"status","ok":true,"error":null,"strap":null,"database":{"path":"/tmp/test.db","exists":true,"size_bytes":4096,"last_sync":"2026-12-13T21:55:00Z"}}'
                exit 0
              fi
            done
            echo '{"schema_version":1,"command":"status","ok":true,"error":null,"strap":{"name":"WHOOP 5B00418585","battery_pct":81,"firmware":"50.44.1.0","unsynced_hours":0.0,"memory_days":22},"database":{"path":"/tmp/test.db","exists":true,"size_bytes":4096,"last_sync":"2026-12-13T21:55:00Z"}}'
            ;;
          report)
            echo '{"schema_version":1,"command":"report","ok":true,"error":null,"days":[{"date":"2026-12-13","recovery":74.0,"asleep_h":7.2,"hrv_ms":64.0,"source":"strap"}]}'
            ;;
          life)
            echo '{}'
            ;;
        esac
        """)
        let suiteName = "dev.getoffbeat.tests.synctelemetry.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suiteName)!
        defer { defaults.removePersistentDomain(forName: suiteName) }

        let store = AppStore(defaults: defaults)
        store.cliPathOverride = mock.path
        await store.syncNow(maxMinutes: 5, background: false)
        XCTAssertEqual(store.status?.strap?.name, "WHOOP 5B00418585")
        XCTAssertEqual(store.status?.strap?.batteryPct, 81)
        XCTAssertEqual(store.status?.strap?.firmware, "50.44.1.0")
        XCTAssertEqual(store.status?.strap?.unsyncedHours, 0.0)
    }

    @MainActor
    func testNotifierSafeNoOpInTestBundle() {
        let notifier = OffbeatNotifier()
        XCTAssertFalse(notifier.isSupportedInProcess)
        notifier.notifyBackgroundFailure(code: "bluetooth_denied", message: "No permission", enabled: true)
        notifier.notifyMorningReadiness(day: DayMetric(date: "2026-04-01", asleepH: 7.5, hrvMs: 72, recovery: 84, source: "strap"), enabled: true)
    }

    func testRelativeISOFormatter() {
        let now = Date(timeIntervalSince1970: 1_775_000_000)
        let iso = ISO8601DateFormatter()
        XCTAssertEqual(Formatters.relativeISO(nil, now: now), "Never")
        XCTAssertEqual(Formatters.relativeISO(iso.string(from: now.addingTimeInterval(-10)), now: now), "Just now")
        XCTAssertEqual(Formatters.relativeISO(iso.string(from: now.addingTimeInterval(-600)), now: now), "10 min ago")
        XCTAssertEqual(Formatters.relativeISO(iso.string(from: now.addingTimeInterval(-7200)), now: now), "2h ago")
        XCTAssertEqual(Formatters.relativeISO(iso.string(from: now.addingTimeInterval(-90_000)), now: now), "Yesterday")
    }

    func testLastSyncStatusLabelShowsSyncingWhileSyncing() {
        let now = Date(timeIntervalSince1970: 1_775_000_000)
        let old = ISO8601DateFormatter().string(from: now.addingTimeInterval(-3600))
        XCTAssertEqual(
            Formatters.lastSyncStatusLabel(isSyncing: false, lastSync: old, now: now),
            "Synced 1h ago"
        )
        XCTAssertEqual(
            Formatters.lastSyncStatusLabel(isSyncing: true, lastSync: old, now: now),
            "Syncing…"
        )
        XCTAssertEqual(
            Formatters.lastSyncStatusLabel(isSyncing: true, lastSync: nil, now: now),
            "Syncing…"
        )
        XCTAssertEqual(
            Formatters.lastSyncStatusLabel(isSyncing: false, lastSync: nil, now: now),
            "Never synced"
        )
    }

    func testDemoDataIntegrity() {
        let bundle = DemoData.generate(daysCount: 90)
        XCTAssertEqual(bundle.days.count, 90)
        XCTAssertEqual(bundle.normals.count, 90)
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

        XCTAssertNotNil(bundle.life.profile)
        XCTAssertEqual(bundle.life.healthMonitor?.vitals.count, 5)
        XCTAssertFalse(bundle.life.vo2Max?.series?.isEmpty ?? true)
        XCTAssertFalse(bundle.life.healthspan?.factors?.isEmpty ?? true)
        XCTAssertNotNil(bundle.life.hrZones?.boundaries)
        XCTAssertNotNil(bundle.life.calories?.totalKcal)
        XCTAssertFalse(bundle.life.stress?.points?.isEmpty ?? true)
        XCTAssertNotNil(bundle.life.strainTarget?.targetMax)
        XCTAssertFalse(bundle.life.workouts?.isEmpty ?? true)
        XCTAssertFalse(bundle.life.journal?.entries.isEmpty ?? true)
        XCTAssertNotNil(bundle.life.journal?.impact)
        XCTAssertNotNil(bundle.life.reports?.weekly)
        XCTAssertNotNil(bundle.life.cycle)

        let detail = DemoData.dayDetail(for: bundle.days.last!.date, metric: bundle.days.last, workouts: bundle.life.workouts ?? [])
        XCTAssertFalse(detail.minutes.isEmpty)
        XCTAssertEqual(detail.stages?.available, true)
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

        XCTAssertEqual(store.themePreference, .system)
        store.cycleTheme()
        XCTAssertEqual(store.themePreference, .light)
        store.cycleTheme()
        XCTAssertEqual(store.themePreference, .dark)

        let reloaded = AppStore(defaults: defaults)
        XCTAssertEqual(reloaded.themePreference, .dark)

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

    // MARK: - Live HR Streaming, Wake Catch-Up, Strap Lock & Envelope Probing

    func testStreamLiveHRNormalAndStructuredErrorDoesNotClobberWithExit2() async throws {
        // 1. Normal stream emits connecting -> streaming -> hr -> stopped without error.
        let okMock = try makeMockCLI(script: """
        echo '{"type":"state","phase":"connecting","running":true}'
        echo '{"type":"state","phase":"streaming","running":true,"strap_name":"WHOOP 5.0"}'
        echo '{"type":"hr","t":1775000001.0,"bpm":72,"rr_ms":[830,840]}'
        echo '{"type":"state","phase":"stopped","running":false}'
        """)
        let okCLI = OffbeatCLI(executableOverride: okMock.path)
        var events: [LiveEvent] = []
        for try await ev in okCLI.streamLiveHR(seconds: 5) {
            events.append(ev)
        }
        XCTAssertEqual(events.count, 4)
        XCTAssertEqual(events[2].bpm, 72)

        // 2. Structured BLE failure exits 2 after emitting event.error — stream must finish cleanly without exit_2 throw.
        let errMock = try makeMockCLI(script: """
        echo '{"type":"state","phase":"connecting","running":true}'
        echo '{"type":"state","phase":"failed","running":false,"error":{"code":"strap_not_found","message":"No WHOOP strap nearby."}}'
        exit 2
        """)
        let errCLI = OffbeatCLI(executableOverride: errMock.path)
        var errEvents: [LiveEvent] = []
        for try await ev in errCLI.streamLiveHR(seconds: 5) {
            errEvents.append(ev)
        }
        XCTAssertEqual(errEvents.last?.phase, "failed")
        XCTAssertEqual(errEvents.last?.error?.code, "strap_not_found")

        // 3. Cancellation cleans up sleeping child promptly.
        let slowMock = try makeMockCLI(script: """
        echo '{"type":"state","phase":"streaming","running":true,"strap_name":"WHOOP 5.0"}'
        sleep 10
        """)
        let slowCLI = OffbeatCLI(executableOverride: slowMock.path)
        let start = Date()
        let task = Task {
            for try await ev in slowCLI.streamLiveHR(seconds: 10) {
                if ev.phase == "streaming" { break }
            }
        }
        try await task.value
        XCTAssertLessThan(Date().timeIntervalSince(start), 3.0)
    }

    @MainActor
    func testShouldCatchUpAfterWakeLogic() {
        let suiteName = "dev.getoffbeat.tests.wake.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suiteName)!
        defer { defaults.removePersistentDomain(forName: suiteName) }

        let store = AppStore(defaults: defaults)
        let now = Date(timeIntervalSince1970: 1_775_000_000)

        // Default hourly + no previous attempt -> due
        XCTAssertTrue(store.shouldCatchUpAfterWake(now: now))

        // Attempted 10 min ago (< 60 min) -> not due
        store.lastSyncAttemptAt = now.addingTimeInterval(-600)
        XCTAssertFalse(store.shouldCatchUpAfterWake(now: now))

        // Attempted 61 min ago (>= 60 min) -> due
        store.lastSyncAttemptAt = now.addingTimeInterval(-3660)
        XCTAssertTrue(store.shouldCatchUpAfterWake(now: now))

        // Off or demo mode -> never due
        store.autoSyncInterval = .off
        XCTAssertFalse(store.shouldCatchUpAfterWake(now: now))
        store.autoSyncInterval = .hour1
        store.demoMode = true
        XCTAssertFalse(store.shouldCatchUpAfterWake(now: now))
    }

    @MainActor
    func testActiveStrapOpMutualExclusionAndDeferReleaseOnError() async throws {
        let slowFailMock = try makeMockCLI(script: """
        sleep 0.25
        echo '{"schema_version":1,"command":"status","ok":false,"error":{"code":"strap_not_found","message":"No strap."},"strap":null,"database":null}'
        exit 2
        """)
        let suiteName = "dev.getoffbeat.tests.lock.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suiteName)!
        defer { defaults.removePersistentDomain(forName: suiteName) }

        let store = AppStore(defaults: defaults)
        store.cliPathOverride = slowFailMock.path

        let checkTask = Task { await store.checkStrapOnline() }
        try? await Task.sleep(for: .milliseconds(50))
        XCTAssertEqual(store.activeStrapOp, .status)
        XCTAssertFalse(store.isLoading)

        // Concurrent Bluetooth doctor must be rejected while strap is busy.
        await store.runDoctor(noBluetooth: false)
        XCTAssertNil(store.doctorReport)
        XCTAssertEqual(store.lastSyncMessage, "Strap is busy (status).")

        await checkTask.value
        XCTAssertNil(store.activeStrapOp)
        XCTAssertEqual(store.lastErrorCode, "strap_not_found")
    }

    func testErrorEnvelopeProbeOnNonZeroExitForDirectJSONCommands() async throws {
        let dbErrMock = try makeMockCLI(script: """
        echo '{"schema_version":1,"command":"life","ok":false,"error":{"code":"database_error","message":"database is corrupt"}}'
        exit 2
        """)
        let cli = OffbeatCLI(executableOverride: dbErrMock.path)

        do {
            _ = try await cli.fetchLife(days: 30)
            XCTFail("Expected commandFailed from ErrorEnvelopeProbe")
        } catch let err as OffbeatCLIError {
            XCTAssertEqual(err, .commandFailed(code: "database_error", message: "database is corrupt"))
        }

        do {
            _ = try await cli.updateProfile(age: 32)
            XCTFail("Expected commandFailed from ErrorEnvelopeProbe")
        } catch let err as OffbeatCLIError {
            XCTAssertEqual(err, .commandFailed(code: "database_error", message: "database is corrupt"))
        }

        // Doctor exit 1 has `ok: false, error: null` and must still decode DoctorDocument normally.
        let doctorFailMock = try makeMockCLI(script: """
        echo '{"schema_version":1,"command":"doctor","ok":false,"error":null,"checks":[{"id":"bluetooth","status":"fail","message":"Off","fix":"Turn on Bluetooth"}]}'
        exit 1
        """)
        let doc = try await OffbeatCLI(executableOverride: doctorFailMock.path).fetchDoctor(noBluetooth: true)
        XCTAssertFalse(doc.ok)
        XCTAssertEqual(doc.checks.first?.id, "bluetooth")
    }

    // MARK: - Sync Progress

    func testSyncProgressEventParsingAndMessage() throws {
        let connected = try XCTUnwrap(SyncProgressEvent.parse(
            line: #"{"type":"sync_progress","phase":"connected","strap_name":"WHOOP 5.0"}"#
        ))
        XCTAssertEqual(connected.phase, "connected")
        XCTAssertEqual(connected.strapName, "WHOOP 5.0")
        XCTAssertEqual(connected.statusMessage, "Connected to WHOOP 5.0. Syncing…")

        let downloading = try XCTUnwrap(SyncProgressEvent.parse(
            line: #"{"type":"sync_progress","phase":"downloading","chunks":3,"records":1234,"newest":1775000000}"#
        ))
        XCTAssertEqual(downloading.chunks, 3)
        XCTAssertEqual(downloading.records, 1234)
        XCTAssertEqual(downloading.newest, 1_775_000_000)
        XCTAssertTrue(downloading.statusMessage?.contains("new records") == true)
        XCTAssertTrue(downloading.statusMessage?.contains("up to ") == true)

        XCTAssertNil(SyncProgressEvent.parse(line: "Pairing with the strap. Accept the request."))
        XCTAssertNil(SyncProgressEvent.parse(line: #"{"type":"hr","bpm":70}"#))
    }

    func testSyncStrapDeliversStderrProgressAndIgnoresOtherLines() async throws {
        let mock = try makeMockCLI(script: """
        echo '{"type":"sync_progress","phase":"connected","strap_name":"WHOOP 5.0"}' >&2
        echo 'Pairing with the strap. Accept the macOS pairing request if one appears...' >&2
        echo '{"type":"sync_progress","phase":"downloading","chunks":2,"records":14,"newest":1775000000}' >&2
        echo '{"schema_version":1,"command":"sync","ok":true,"error":null,"strap_name":"WHOOP 5.0","complete":true,"chunks":2,"new_records":14,"seconds":1.2,"newest_record":"2026-04-01T01:33:20-04:00"}'
        """)
        let cli = OffbeatCLI(executableOverride: mock.path)
        let recorder = SyncProgressRecorder()
        let doc = try await cli.syncStrap(maxMinutes: 5) { recorder.record($0) }
        XCTAssertEqual(doc.newRecords, 14)
        XCTAssertEqual(recorder.events.map(\.phase), ["connected", "downloading"])
        XCTAssertEqual(recorder.events.last?.chunks, 2)
        XCTAssertEqual(recorder.events.last?.records, 14)
        XCTAssertEqual(recorder.events.last?.newest, 1_775_000_000)
    }

    @MainActor
    func testSyncNowShowsProgressWhileSyncing() async throws {
        let mock = try makeMockCLI(script: """
        case "$1" in
          sync)
            echo '{"type":"sync_progress","phase":"connected","strap_name":"WHOOP 5.0"}' >&2
            echo '{"type":"sync_progress","phase":"downloading","chunks":2,"records":14,"newest":1775000000}' >&2
            sleep 0.6
            echo '{"schema_version":1,"command":"sync","ok":true,"error":null,"strap_name":"WHOOP 5.0","complete":true,"chunks":2,"new_records":14,"seconds":1.2,"newest_record":"2026-04-01T01:33:20-04:00"}'
            ;;
          status)
            for arg in "$@"; do
              if [ "$arg" = "--offline" ]; then
                echo '{"schema_version":1,"command":"status","ok":true,"error":null,"strap":null,"database":{"path":"/tmp/test.db","exists":true,"last_sync":"2026-12-13T21:55:00Z"}}'
                exit 0
              fi
            done
            echo '{"schema_version":1,"command":"status","ok":true,"error":null,"strap":{"name":"WHOOP 5.0","battery_pct":81,"firmware":"50.44.1.0","unsynced_hours":0.0,"memory_days":22},"database":{"path":"/tmp/test.db","exists":true,"last_sync":"2026-12-13T21:55:00Z"}}'
            ;;
          report)
            echo '{"schema_version":1,"command":"report","ok":true,"error":null,"days":[]}'
            ;;
          life)
            echo '{}'
            ;;
        esac
        """)
        let suiteName = "dev.getoffbeat.tests.syncprogress.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suiteName)!
        defer { defaults.removePersistentDomain(forName: suiteName) }

        let store = AppStore(defaults: defaults)
        store.cliPathOverride = mock.path
        let syncTask = Task { await store.syncNow(maxMinutes: 5) }

        var seen: String?
        let deadline = Date().addingTimeInterval(2)
        while Date() < deadline {
            if let message = store.syncProgressMessage, message.contains("new records") {
                seen = message
                break
            }
            try await Task.sleep(for: .milliseconds(25))
        }
        XCTAssertTrue(seen?.contains("14 new records") == true)
        XCTAssertTrue(store.isSyncing)

        await syncTask.value
        XCTAssertFalse(store.isSyncing)
        XCTAssertNil(store.syncProgressMessage)
        XCTAssertEqual(store.lastSyncMessage, "Sync complete: 14 new records.")
    }
}

private final class SyncProgressRecorder: @unchecked Sendable {
    private let lock = NSLock()
    private var stored: [SyncProgressEvent] = []

    func record(_ event: SyncProgressEvent) {
        lock.lock()
        stored.append(event)
        lock.unlock()
    }

    var events: [SyncProgressEvent] {
        lock.lock()
        defer { lock.unlock() }
        return stored
    }
}
