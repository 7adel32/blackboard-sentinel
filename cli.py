#!/usr/bin/env python3
"""
Blackboard Sentinel command-line runner.

A console executable with simple, predictable subcommands and plain-text or JSON output,
so scripts and automated agents never need to drive the tray app or its windows.

Usage:
    BlackboardSentinelCLI <command> [options]

Commands:
    status                 Show configuration state and cached summary (no network)
    check                  Run a full Blackboard sync now (files, announcements, grades, deadlines)
    deadlines              List upcoming Blackboard deadlines   [--json] [--notify]
    grades                 List current Blackboard grades       [--json] [--notify]
    courses                List monitored Blackboard courses    [--json]
    edugate-check          Run a full EduGate sync & diff check [--manual] [--json]
    timetable              Show EduGate course timetable        [--json] [--notify] [--cached]
    exams                  Show EduGate final exam schedule     [--json] [--notify] [--cached]
    final-grades           Show EduGate final grades & GPA      [--json] [--notify] [--all-terms] [--term T] [--cached]
    transcript             Show EduGate academic transcript     [--json] [--notify] [--all-terms] [--term T] [--cached]
    calendar               Show EduGate calendar & Add/Drop     [--json] [--notify] [--add-drop] [--cached]
    edugate-announcements  Show EduGate portal announcements    [--json] [--notify] [--cached]
    help                   Show this message

Exit code: 0 on success, 1 on error (a line starting with "ERROR:" is printed to stderr).
"""

import os
import sys
import json

current_dir = os.path.dirname(os.path.abspath(__file__))
if current_dir not in sys.path:
    sys.path.insert(0, current_dir)

HELP = __doc__.strip()


def _fail(msg):
    sys.stderr.write(f"ERROR: {msg}\n")
    return 1


def _require_config(check_lms):
    check_lms.init_config()
    if not check_lms.is_configured():
        raise RuntimeError(
            "LMS credentials are not configured. Run BlackboardSentinel.exe --setup once, "
            "or set LMS_URL, LMS_USER_ID and LMS_PASSWORD in the environment or .env."
        )


def cmd_status(args):
    import check_lms
    import check_edugate

    check_lms.init_config()
    configured = check_lms.is_configured()
    state = check_lms.load_state() if configured else {}
    cache = (state.get("deadline_cache") or {}).get("items", [])

    check_edugate.init_config()
    eg_configured = check_edugate.is_configured()
    eg_state = check_edugate.load_state()

    info = {
        "configured": configured,
        "lms_url": check_lms.LMS_URL,
        "storage_dir": check_lms.LMS_STORAGE_DIR,
        "state_file": check_lms.STATE_FILE,
        "max_workers": check_lms.MAX_WORKERS,
        "max_file_size_mb": round(check_lms.MAX_FILE_BYTES / 1048576, 2),
        "expand_zips": check_lms.EXPAND_ZIPS,
        "delete_original_zip": check_lms.DELETE_ORIGINAL_ZIP,
        "download_messages": check_lms.DOWNLOAD_MESSAGES,
        "cached_deadlines": len(cache),
        "tracked_files": len(state.get("seen_files", [])),
        "tracked_grades": len(state.get("seen_grades", {})),
        "tracked_messages": len(state.get("seen_messages", [])),
        "edugate_configured": eg_configured,
        "edugate_url": check_edugate.EDUGATE_URL,
        "edugate_lang": check_edugate.EDUGATE_LANG,
        "edugate_interval_minutes": check_edugate.EDUGATE_CHECK_INTERVAL_MINUTES,
        "edugate_state_file": check_edugate.STATE_FILE,
        "edugate_last_updated": eg_state.get("updated_at"),
        "edugate_cached_courses": len((eg_state.get("timetable") or {}).get("courses", [])),
        "edugate_cached_exams": len((eg_state.get("final_exams") or {}).get("exams", [])),
        "edugate_drop_add_open": bool((eg_state.get("drop_add_page") or {}).get("is_open")),
    }
    if "--json" in args:
        print(json.dumps(info, indent=2))
    else:
        for k, v in info.items():
            print(f"{k}: {v}")
    return 0 if (configured or eg_configured) else 1


def cmd_check(args):
    import check_lms
    _require_config(check_lms)
    sys.argv = ["check_lms.py", "--manual"]
    check_lms.main()
    return 0


def cmd_deadlines(args):
    import lms_deadlines
    if "--json" not in args:
        sys.argv = ["lms_deadlines.py"] + [a for a in args]
        lms_deadlines.main()
        return 0
    items = lms_deadlines.get_deadlines()
    out = []
    for it in items:
        row = dict(it)
        row["due_utc"] = row.pop("due_dt").isoformat()
        out.append(row)
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def cmd_grades(args):
    import lms_grades
    if "--json" not in args:
        sys.argv = ["lms_grades.py"] + [a for a in args]
        lms_grades.main()
        return 0
    print(json.dumps(lms_grades.get_all_grades(), indent=2, ensure_ascii=False))
    return 0


def cmd_courses(args):
    import check_lms
    _require_config(check_lms)
    client = check_lms.LMSClient(check_lms.USER_ID, check_lms.PASSWORD)
    client.login()
    courses = check_lms.get_courses_map(client)
    rows = [
        {"id": cid, "name": c.get("name", ""), "code": c.get("code", ""), "doctor": c.get("doctor", "")}
        for cid, c in courses.items()
    ]
    if "--json" in args:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
    else:
        for r in rows:
            print(f"{r['id']}: {r['name']} ({r['code']}) - {r['doctor']}")
    return 0


def _run_edugate(flag, args):
    import check_edugate
    argv = ([flag] if flag else []) + list(args)
    return check_edugate.main(argv)


def cmd_edugate_check(args):
    return _run_edugate(None, args)


def cmd_timetable(args):
    return _run_edugate("--timetable", args)


def cmd_exams(args):
    return _run_edugate("--exams", args)


def cmd_final_grades(args):
    return _run_edugate("--grades", args)


def cmd_transcript(args):
    return _run_edugate("--transcript", args)


def cmd_calendar(args):
    mapped = ["--add-drop-only" if a == "--add-drop" else a for a in args]
    return _run_edugate("--add-drop", mapped)


def cmd_edugate_announcements(args):
    return _run_edugate("--announcements", args)


COMMANDS = {
    "status": cmd_status,
    "check": cmd_check,
    "deadlines": cmd_deadlines,
    "grades": cmd_grades,
    "courses": cmd_courses,
    "edugate-check": cmd_edugate_check,
    "timetable": cmd_timetable,
    "exams": cmd_exams,
    "final-grades": cmd_final_grades,
    "transcript": cmd_transcript,
    "calendar": cmd_calendar,
    "edugate-announcements": cmd_edugate_announcements,
}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("help", "-h", "--help"):
        print(HELP)
        return 0
    cmd, rest = argv[0].lower(), argv[1:]
    handler = COMMANDS.get(cmd)
    if handler is None:
        sys.stderr.write(f"ERROR: unknown command '{cmd}'\n")
        print(HELP)
        return 1
    try:
        return handler(rest)
    except SystemExit as e:
        return int(e.code or 0)
    except Exception as e:
        return _fail(str(e))


if __name__ == "__main__":
    sys.exit(main())
