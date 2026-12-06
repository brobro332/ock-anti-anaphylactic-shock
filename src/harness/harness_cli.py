import sys
import os
import argparse
import getpass
from datetime import datetime, timedelta

# Windows 콘솔 UnicodeEncodeError 방지 (utf-8 강제)
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except Exception:
        pass
from .parser import HistParser
from .validator import ClinicalValidator
from .storage import StorageManager
from .analyzer import CausalAnalyzer
from .reporter import MedicalReporter
from .safety_timer import SafetyTimerCalculator, SafetyZone
from .auth import AuthManager


def main():
    parser = argparse.ArgumentParser(description="OCK Anaphylaxis Sentinel Harness CLI")
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # Ingest
    ingest_p = subparsers.add_parser("ingest", help="Ingest and validate a markdown file into DB")
    ingest_p.add_argument("filepath", help="Path to markdown file (e.g. hist/20261129.md)")

    # Validate
    val_p = subparsers.add_parser("validate", help="Validate a markdown file without modifying DB")
    val_p.add_argument("filepath", help="Path to markdown file")

    # Analyze
    subparsers.add_parser("analyze", help="Run causal analysis and statistics across all stored episodes")

    # Report
    rep_p = subparsers.add_parser("report", help="Generate A4 Clinical Summary Report for doctor")
    rep_p.add_argument("--episode-id", help="Episode ID (default: most recent)")
    rep_p.add_argument("--output", help="Filepath to save report (e.g. docs/doctor_report.md)")

    # Rehydrate
    reh_p = subparsers.add_parser("rehydrate", help="100%% Disaster Recovery: Rebuild DB from markdown files")
    reh_p.add_argument("--dir", default="hist", help="Directory containing markdown records")

    # Timer
    timer_p = subparsers.add_parser("timer", help="Check post-meal exercise safety timer")
    timer_p.add_argument("--meal-end", help="Meal end time (HH:MM), defaults to 1 hour ago")
    timer_p.add_argument("--safe-hours", type=float, default=4.0, help="Configured safe window (hours)")

    # Status
    subparsers.add_parser("status", help="Show system status, profile, and episode list")

    # Reset Password (interactive by default so password is not saved to shell history)
    rp_p = subparsers.add_parser("reset-password", help="Reset password for an account (or create admin if --create-admin)")
    rp_p.add_argument("--username", required=True, help="Account username (e.g. brobro332)")
    rp_p.add_argument("--password", help="New password (omit to enter interactively)")
    rp_p.add_argument("--create-admin", action="store_true", help="Create admin account if it does not exist")

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(1)

    storage = StorageManager()

    if args.command == "ingest":
        if not os.path.exists(args.filepath):
            print(f"Error: File not found: {args.filepath}")
            sys.exit(1)
        profile, episode = HistParser.parse_file(args.filepath)
        val_res = ClinicalValidator.validate_episode(episode, profile)

        print(f"=== [Harness Ingestion] {args.filepath} ===")
        print(f"Episode ID: {episode.id}")
        print(f"Incident Date: {episode.incident_date} {episode.onset_time}")
        print(f"Suspected Triggers: {episode.suspected_triggers}")
        print(f"Affected Organ Systems: {', '.join(val_res.diagnostic_summary['affected_organ_systems'])} "
              f"({val_res.diagnostic_summary['affected_count']} systems)")
        print(f"WAO Anaphylaxis Met: {val_res.diagnostic_summary['wao_anaphylaxis_criteria_met']}")

        if val_res.clinical_alerts:
            print("\n[Clinical Alerts]")
            for a in val_res.clinical_alerts:
                print(f" - {a}")

        if val_res.warnings:
            print("\n[Warnings]")
            for w in val_res.warnings:
                print(f" - {w}")

        storage.save_patient_profile(profile)
        storage.save_episode(episode)
        print(f"\n[OK] Successfully saved episode {episode.id} to SQLite DB and created snapshot backup.")

    elif args.command == "validate":
        if not os.path.exists(args.filepath):
            print(f"Error: File not found: {args.filepath}")
            sys.exit(1)
        profile, episode = HistParser.parse_file(args.filepath)
        val_res = ClinicalValidator.validate_episode(episode, profile)
        print(f"Validation Result: {'VALID' if val_res.is_valid else 'INVALID'}")
        for alert in val_res.clinical_alerts:
            print(f" [ALERT] {alert}")
        for warn in val_res.warnings:
            print(f" [WARN] {warn}")
        for err in val_res.errors:
            print(f" [ERROR] {err}")

    elif args.command == "analyze":
        episodes = storage.list_all_episodes()
        stats = CausalAnalyzer.analyze_episodes(episodes)
        print("=== [FDEIA Causal Analysis & Statistics] ===")
        print(f"Total Recorded Episodes: {stats['total_episodes']}")
        if stats['total_episodes'] > 0:
            print("\n[Systemic Involvement]")
            for k, v in stats['systemic_involvement'].items():
                print(f" - {k}: {v}")
            print("\n[Allergen Frequencies]")
            for k, v in stats['allergen_frequency'].items():
                print(f" - {k}: {v} times")
            print("\n[FDEIA Vulnerability Observation]")
            print(f" - {stats['fdeia_summary']['vulnerability_window_observation']}")
            print(f" - Primary Suspect: {stats['fdeia_summary']['primary_trigger_combination']}")

    elif args.command == "report":
        episodes = storage.list_all_episodes()
        if not episodes:
            print("No episodes found in DB. Run 'rehydrate' or 'ingest' first.")
            sys.exit(1)
        target_ep = episodes[0]
        if args.episode_id:
            found = [e for e in episodes if e.id == args.episode_id]
            if found:
                target_ep = found[0]
        profile = storage.get_patient_profile()
        md_report = MedicalReporter.generate_markdown_report(target_ep, profile)

        if args.output:
            os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(md_report)
            print(f"[OK] Doctor Clinical Summary Report saved to {args.output}")
        else:
            print(md_report)

    elif args.command == "rehydrate":
        count = storage.rehydrate_from_markdown_directory(args.dir)
        print(f"[Disaster Recovery] 100% Rehydration complete. Loaded {count} episodes from '{args.dir}'.")

    elif args.command == "timer":
        now = datetime.now()
        if args.meal_end:
            h, m = map(int, args.meal_end.split(":"))
            meal_time = now.replace(hour=h, minute=m, second=0, microsecond=0)
        else:
            meal_time = now - timedelta(hours=1)
        res = SafetyTimerCalculator.calculate_status(meal_time, now, safe_hours=args.safe_hours)
        print("=== [FDEIA Post-Meal Safety Timer] ===")
        print(f"Meal End: {meal_time.strftime('%H:%M')} | Now: {now.strftime('%H:%M')}")
        print(f"Configured Safe Window: {args.safe_hours} hours")
        print(f"Zone: {res['current_zone']} (Elapsed: {res['elapsed_hours']}h / Remaining: {res['remaining_formatted']})")
        print(f"Status: {res['message']}")

    elif args.command == "status":
        profile = storage.get_patient_profile()
        episodes = storage.list_all_episodes()
        active_timer = storage.get_active_timer()
        print("=== [Sentinel System Status] ===")
        print(f"Patient: {profile.name} | Total IgE: {profile.total_ige}")
        print(f"Diagnosis: {profile.primary_diagnosis}")
        print(f"Total Stored Episodes: {len(episodes)}")
        for ep in episodes:
            print(f" - [{ep.id}] {ep.incident_date} {ep.onset_time} | Triggers: {ep.suspected_triggers}")
        if active_timer:
            print(f"\n[Active Safety Timer]")
            print(
                f" - Meal: {active_timer.get('meal_date')} {active_timer.get('meal_time')} "
                f"[{active_timer.get('meal_type')}] {active_timer.get('meal_desc') or '-'}"
            )
            print(
                f" - Effective Safe Hours: {active_timer.get('effective_safe_hours')}h "
                f"| Allergens: {active_timer.get('allergen_tags')} | Cofactors: {active_timer.get('cofactor_tags')}"
            )

    elif args.command == "reset-password":
        auth = AuthManager()
        pw = args.password
        if not pw:
            pw = getpass.getpass(f"[{args.username}] 새 비밀번호 입력: ")
            pw2 = getpass.getpass(f"[{args.username}] 새 비밀번호 확인: ")
            if pw != pw2:
                print("Error: 입력한 두 비밀번호가 일치하지 않습니다.")
                sys.exit(1)
        try:
            if args.create_admin:
                res = auth.create_or_reset_admin_cli(args.username, pw)
                print(f"[OK] 관리자 계정 처리 완료 ({res['action']}): {res['username']} (기존 세션 모두 만료됨)")
            else:
                ok = auth.reset_password_by_username_cli(args.username, pw)
                if ok:
                    print(f"[OK] '{args.username}' 비밀번호가 재설정되고 기존 세션이 모두 만료되었습니다.")
                else:
                    print(f"Error: '{args.username}' 계정을 찾을 수 없습니다. 새로 생성하려면 --create-admin 옵션을 사용하세요.")
                    sys.exit(1)
        except Exception as e:
            print(f"Error: {e}")
            sys.exit(1)


if __name__ == "__main__":
    main()
