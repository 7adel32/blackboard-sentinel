---
name: university-portal
description: "University LMS & EduGate academic portal tracking (deadlines, assignments, grades, course timetable, final exams, transcript, add/drop registration dates, and portal announcements). Trigger whenever the user asks about deadlines, assignments, due dates, grades, timetable, schedule, final exams, transcript, GPA, add/drop, or academic calendar."
version: 1.2.0
tags: [LMS, University, Grades, Deadlines, Academic, Blackboard, EduGate, Timetable, Exams]
---

# University Portal Skill

Whenever the user asks about university deadlines, Blackboard grades, or EduGate records (timetable, final exams, final grades, transcript, add/drop dates, or portal announcements):
**DO NOT search local files, do not use search_files or explore directories.**
Execute the dedicated Python script immediately via the terminal tool and reply with its output.

## Triggers & Actions

1. **Deadlines / Due Dates / Assignments / Calendar**:
   - Matches: `"Deadlines"`, `"deadlines"`, `"what are my deadlines"`, `"/deadlines"`, `"due dates"`, `"assignments"`
   - Command:
     ```bash
     python3 ~/.hermes/scripts/lms_deadlines.py
     ```
   - Reply directly with the script output.

2. **Blackboard Grades / Marks / Feedback / Score**:
   - Matches: `"Grades"`, `"grades"`, `"what are my grades"`, `"/grades"`, `"marks"`, `"results"`
   - Command:
     ```bash
     python3 ~/.hermes/scripts/lms_grades.py
     ```
   - Reply directly with the script output.

3. **Course Timetable / Class Schedule (EduGate)**:
   - Matches: `"timetable"`, `"class schedule"`, `"courses schedule"`, `"when are my classes"`, `"/timetable"`
   - Command:
     ```bash
     python3 ~/.hermes/scripts/check_edugate.py --timetable
     ```
   - Reply directly with the script output.

4. **Final Exams Schedule (EduGate)**:
   - Matches: `"final exams"`, `"exam schedule"`, `"when are my finals"`, `"/exams"`
   - Command:
     ```bash
     python3 ~/.hermes/scripts/check_edugate.py --exams
     ```
   - Reply directly with the script output.

5. **Final Grades / Official Course Results (EduGate)**:
   - Matches: `"final grades"`, `"official grades"`, `"course results"`, `"did final grades come out"`, `"/final-grades"`
   - Command:
     ```bash
     python3 ~/.hermes/scripts/check_edugate.py --grades
     ```
   - Reply directly with the script output.

6. **Academic Transcript & GPA (EduGate)**:
   - Matches: `"transcript"`, `"gpa"`, `"my gpa"`, `"academic record"`, `"/transcript"`
   - Command:
     ```bash
     python3 ~/.hermes/scripts/check_edugate.py --transcript
     ```
     (Pass `--all-terms` if the user asks for full multi-semester history.)

7. **Add/Drop Dates & Academic Calendar (EduGate)**:
   - Matches: `"add drop"`, `"adding and removing courses"`, `"registration dates"`, `"academic calendar"`, `"/calendar"`
   - Command:
     ```bash
     python3 ~/.hermes/scripts/check_edugate.py --add-drop
     ```

8. **EduGate Portal Announcements**:
   - Matches: `"edugate announcements"`, `"portal announcements"`, `"university announcements"`
   - Command:
     ```bash
     python3 ~/.hermes/scripts/check_edugate.py --announcements
     ```

## Reply Notes

- Each Blackboard deadline entry includes a Status: line: SUBMITTED, NOT SUBMITTED, or UNVERIFIED (no gradebook record). Graded items are omitted. Mention clearly when an upcoming item is NOT SUBMITTED.
- The Blackboard sentinel cron job (`check_lms.py`) runs hourly and writes a local deadline cache.
- The EduGate sentinel cron job (`check_edugate.py`) runs every 4 hours (`240m`), detects changes to final grades, GPA, final exams, timetable, portal announcements, and live Drop-Add page changes, and writes `edugate_state.json`.

## Optional Environment Settings (`~/.hermes/.env`)

- `LMS_MAX_WORKERS`: parallel course checking threads. `0` (default) = unlimited (capped at 16 internally), `1` = sequential for very old single-core machines.
- `LMS_MAX_FILE_SIZE_MB`: skip downloading files larger than this size. `0` (default) = disabled.
- `LMS_EXPAND_ZIPS`: automatically decompress imported `.zip` files into `<name>_zip` in the same folder (`false` by default; compute intensive and not suitable for low-power machines).
- `LMS_DELETE_ORIGINAL_ZIP`: delete the original `.zip` file after decompression (`false` by default).
- `EDUGATE_URL`: base URL of your EduGate academic portal (e.g., `https://myut.ut.edu.sa`).
- `EDUGATE_USER_ID` / `EDUGATE_PASSWORD`: EduGate student login credentials.
- `EDUGATE_LANG`: portal language (`en` default, or `ar`).
- `EDUGATE_CHECK_INTERVAL_MINUTES`: polling interval in minutes (`240` default = 4 hours).
- `EDUGATE_DEGREE`: optional degree filter for Academic Calendar (`Master's`, `Bachelor`, etc.; auto-inferred if omitted).

