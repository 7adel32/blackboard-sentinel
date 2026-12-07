#!/usr/bin/env python3
"""
EduGate University Academic Portal Sentinel & Parser

Generic, portal-agnostic client and watchdog for university EduGate (JSF) portals
(e.g., myut.ut.edu.sa). Monitors and exports:
  - Course Timetable (Attempted Courses)
  - Final Exam Schedule
  - Final Grades & Course Results
  - Academic Transcript & Semester/Cumulative GPA
  - Academic Calendar & Add/Drop Registration Windows (machine-readable JSON)
  - Live Drop-Add Page Change Watcher
  - EduGate Portal Announcements (including calendar image/PDF attachments)

NOTE: Desktop Tray App (tray_app.py) and Setup GUI (config_gui.py / config_gui_mac.py)
integration for EduGate is intentionally not yet implemented and deferred to a later phase.
"""

import argparse
import hashlib
import html as html_lib
import http.client
import http.cookiejar
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser

# Ensure UTF-8 output on Windows consoles to prevent cp1252 UnicodeEncodeError on Arabic strings
if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
if sys.stderr and hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

SCHEMA_VERSION = 1
KEYRING_SERVICE = "BlackboardSentinel"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

# Module-level configuration populated by init_config()
EDUGATE_URL = ""
EDUGATE_USER_ID = ""
EDUGATE_PASSWORD = ""
EDUGATE_LANG = "en"
EDUGATE_CHECK_INTERVAL_MINUTES = 240
EDUGATE_DEGREE = ""
EDUGATE_TIMEOUT = 20
EDUGATE_RETRIES = 3
STATE_DIR = ""
STATE_FILE = ""
LOGS_DIR = ""

DAY_CODE_MAP = {
    "1": "Sunday",
    "2": "Monday",
    "3": "Tuesday",
    "4": "Wednesday",
    "5": "Thursday",
    "6": "Friday",
    "7": "Saturday",
    "sun": "Sunday",
    "mon": "Monday",
    "tue": "Tuesday",
    "wed": "Wednesday",
    "thu": "Thursday",
    "fri": "Friday",
    "sat": "Saturday",
    "ح": "Sunday",
    "ن": "Monday",
    "ث": "Tuesday",
    "ر": "Wednesday",
    "خ": "Thursday",
    "ج": "Friday",
    "س": "Saturday",
    "الأحد": "Sunday",
    "الاحد": "Sunday",
    "الإثنين": "Monday",
    "الاثنين": "Monday",
    "الثلاثاء": "Tuesday",
    "الأربعاء": "Wednesday",
    "الاربعاء": "Wednesday",
    "الخميس": "Thursday",
    "الجمعة": "Friday",
    "السبت": "Saturday",
}

ADD_DROP_KEYWORDS = (
    "registration",
    "drop",
    "add",
    "withdraw",
    "altering timetable",
    "التسجيل",
    "الحذف",
    "الإضافة",
    "الاضافة",
    "حذف",
    "انسحاب",
    "الاعتذار",
    "تعديل الجدول",
)


class EduGateError(RuntimeError):
    """Base error for EduGate client operations."""


class EduGateAuthError(EduGateError):
    """Raised when EduGate authentication fails due to bad credentials or login block."""


class EduGateTransientError(EduGateError):
    """Raised when EduGate returns a blank/white page, timeout, or stale session after retries."""


# ---------------------------------------------------------------------------
# Configuration & State Helpers
# ---------------------------------------------------------------------------

def _keyring_key(username):
    return f"edugate:{username}" if username else ""


def get_keyring_password(username):
    if not username:
        return ""
    try:
        import keyring
        pwd = keyring.get_password(KEYRING_SERVICE, _keyring_key(username))
        return pwd or ""
    except Exception:
        return ""


def set_keyring_password(username, password):
    if not username:
        return False
    try:
        import keyring
        keyring.set_password(KEYRING_SERVICE, _keyring_key(username), password)
        return True
    except Exception:
        return False


def _load_env_file(filepath, override=False, _seen_keys=None):
    if not os.path.isfile(filepath):
        return
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip("'\"")
                if not k:
                    continue
                if _seen_keys is not None and k in _seen_keys:
                    continue
                if override or k not in os.environ:
                    os.environ[k] = v
                if _seen_keys is not None:
                    _seen_keys.add(k)
    except Exception:
        pass


def init_config(override=False):
    """Load EduGate configuration from .env candidates, environment variables, and OS keyring."""
    is_frozen = getattr(sys, "frozen", False)
    candidates = []
    if is_frozen:
        if sys.platform == "win32":
            appdata = os.getenv("APPDATA", os.path.expanduser("~"))
            candidates.append(os.path.join(appdata, "BlackboardSentinel", ".env"))
        elif sys.platform == "darwin":
            candidates.append(os.path.expanduser("~/Library/Application Support/BlackboardSentinel/.env"))
        candidates.append(os.path.join(os.getcwd(), ".env"))
        candidates.append(os.path.expanduser("~/.hermes/.env"))
    else:
        candidates = [
            os.path.join(os.getcwd(), ".env"),
            os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"),
        ]
        if sys.platform == "win32":
            appdata = os.getenv("APPDATA", os.path.expanduser("~"))
            candidates.append(os.path.join(appdata, "BlackboardSentinel", ".env"))
        elif sys.platform == "darwin":
            candidates.append(os.path.expanduser("~/Library/Application Support/BlackboardSentinel/.env"))
        candidates.append(os.path.expanduser("~/.hermes/.env"))

    seen_keys = set()
    for c in candidates:
        if os.path.isfile(c):
            _load_env_file(c, override=override, _seen_keys=seen_keys)

    global EDUGATE_URL, EDUGATE_USER_ID, EDUGATE_PASSWORD, EDUGATE_LANG
    global EDUGATE_CHECK_INTERVAL_MINUTES, EDUGATE_DEGREE, EDUGATE_TIMEOUT, EDUGATE_RETRIES
    global STATE_DIR, STATE_FILE, LOGS_DIR

    EDUGATE_URL = os.getenv("EDUGATE_URL", "").strip().rstrip("/")
    EDUGATE_USER_ID = os.getenv("EDUGATE_USER_ID", "").strip()
    EDUGATE_PASSWORD = os.getenv("EDUGATE_PASSWORD", "")
    if override and EDUGATE_USER_ID and "EDUGATE_PASSWORD" not in seen_keys:
        kp = get_keyring_password(EDUGATE_USER_ID)
        if kp:
            EDUGATE_PASSWORD = kp
    if not EDUGATE_PASSWORD and EDUGATE_USER_ID:
        EDUGATE_PASSWORD = get_keyring_password(EDUGATE_USER_ID)
    elif EDUGATE_PASSWORD and EDUGATE_USER_ID:
        try:
            if not get_keyring_password(EDUGATE_USER_ID):
                set_keyring_password(EDUGATE_USER_ID, EDUGATE_PASSWORD)
        except Exception:
            pass

    lang_raw = (os.getenv("EDUGATE_LANG") or "en").strip().lower()
    EDUGATE_LANG = "ar" if lang_raw.startswith("ar") else "en"

    try:
        EDUGATE_CHECK_INTERVAL_MINUTES = max(15, int(os.getenv("EDUGATE_CHECK_INTERVAL_MINUTES", "240") or 240))
    except ValueError:
        EDUGATE_CHECK_INTERVAL_MINUTES = 240

    EDUGATE_DEGREE = os.getenv("EDUGATE_DEGREE", "").strip()

    try:
        EDUGATE_TIMEOUT = max(5, int(os.getenv("EDUGATE_TIMEOUT", "20") or 20))
    except ValueError:
        EDUGATE_TIMEOUT = 20

    try:
        EDUGATE_RETRIES = max(1, int(os.getenv("EDUGATE_RETRIES", "3") or 3))
    except ValueError:
        EDUGATE_RETRIES = 3

    hermes_state = os.path.normpath(os.path.expanduser("~/.hermes/state"))
    if os.path.exists(hermes_state) or os.path.exists(os.path.expanduser("~/.hermes")):
        STATE_DIR = hermes_state
        LOGS_DIR = os.path.normpath(os.path.expanduser("~/.hermes/logs"))
    elif sys.platform == "win32":
        local_appdata = os.getenv("LOCALAPPDATA", os.path.expanduser("~"))
        STATE_DIR = os.path.join(local_appdata, "BlackboardSentinel", "state")
        LOGS_DIR = os.path.join(local_appdata, "BlackboardSentinel", "logs")
    elif sys.platform == "darwin":
        base_support = os.path.expanduser("~/Library/Application Support/BlackboardSentinel")
        STATE_DIR = os.path.join(base_support, "state")
        LOGS_DIR = os.path.expanduser("~/Library/Logs/BlackboardSentinel")
    else:
        STATE_DIR = os.path.expanduser("~/.blackboard-sentinel/state")
        LOGS_DIR = os.path.expanduser("~/.blackboard-sentinel/logs")

    STATE_FILE = os.path.join(STATE_DIR, "edugate_state.json")


def is_configured():
    return bool(EDUGATE_URL and EDUGATE_USER_ID and EDUGATE_PASSWORD)


def load_state():
    if STATE_FILE and os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return {}


def save_state(state):
    if not STATE_DIR:
        init_config()
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp_path = STATE_FILE + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, STATE_FILE)


def _send_notification(text, title="EduGate Sentinel"):
    if not text:
        return
    try:
        import check_lms
        check_lms.send_notification(text, title=title)
        return
    except Exception:
        pass


def _get_ssl_context():
    env_ca = os.getenv("SSL_CERT_FILE")
    if env_ca and os.path.isfile(env_ca):
        return ssl.create_default_context(cafile=env_ca)
    paths = ssl.get_default_verify_paths()
    has_default_ca = bool(
        (paths.cafile and os.path.isfile(paths.cafile))
        or (paths.openssl_cafile and os.path.isfile(paths.openssl_cafile))
    )
    if sys.platform == "darwin" and not has_default_ca:
        if os.path.isfile("/etc/ssl/cert.pem"):
            return ssl.create_default_context(cafile="/etc/ssl/cert.pem")
        try:
            import certifi
            return ssl.create_default_context(cafile=certifi.where())
        except Exception:
            pass
    return ssl.create_default_context()


# ---------------------------------------------------------------------------
# HTML Parsing Utilities (DOM-aware via html.parser)
# ---------------------------------------------------------------------------

def _clean_text(s):
    if not s:
        return ""
    s = html_lib.unescape(s).replace("\xa0", " ")
    return re.sub(r"\s+", " ", s).strip()


def _strip_tags(raw_html):
    if not raw_html:
        return ""
    cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw_html, flags=re.S | re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    return _clean_text(cleaned)


class _NestedTableParser(HTMLParser):
    """Parse HTML into structured tables while preserving outer-vs-nested table cell separation."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables = []
        self._table_stack = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in ("script", "style"):
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        attr_map = dict(attrs)
        if t == "table":
            node = {
                "id": attr_map.get("id", ""),
                "class": attr_map.get("class", ""),
                "rows": [],
                "cur_row": None,
                "cur_cell": None,
            }
            if self._table_stack and self._table_stack[-1]["cur_cell"] is not None:
                self._table_stack[-1]["cur_cell"]["nested_tables"].append(node)
            self.tables.append(node)
            self._table_stack.append(node)
        elif t == "tr" and self._table_stack:
            top = self._table_stack[-1]
            top["cur_row"] = []
        elif t in ("td", "th") and self._table_stack:
            top = self._table_stack[-1]
            if top["cur_row"] is None:
                top["cur_row"] = []
            top["cur_cell"] = {
                "tag": t,
                "parts": [],
                "inputs": {},
                "links": [],
                "nested_tables": [],
            }
        elif self._table_stack and self._table_stack[-1]["cur_cell"] is not None:
            cell = self._table_stack[-1]["cur_cell"]
            if t == "input":
                name = attr_map.get("name") or attr_map.get("id") or ""
                if name:
                    cell["inputs"][name] = attr_map.get("value", "")
            elif t == "a":
                cell["links"].append({
                    "id": attr_map.get("id", ""),
                    "href": attr_map.get("href", ""),
                    "onclick": attr_map.get("onclick", ""),
                })
            elif t == "br":
                cell["parts"].append(" ")

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in ("script", "style"):
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth or not self._table_stack:
            return
        top = self._table_stack[-1]
        if t in ("td", "th") and top["cur_cell"] is not None:
            cell = top["cur_cell"]
            cell["text"] = _clean_text("".join(cell["parts"]))
            if top["cur_row"] is not None:
                top["cur_row"].append(cell)
            top["cur_cell"] = None
        elif t == "tr" and top["cur_row"] is not None:
            if top["cur_cell"] is not None:
                cell = top["cur_cell"]
                cell["text"] = _clean_text("".join(cell["parts"]))
                top["cur_row"].append(cell)
                top["cur_cell"] = None
            if top["cur_row"]:
                top["rows"].append(top["cur_row"])
            top["cur_row"] = None
        elif t == "table":
            if top["cur_row"] is not None:
                if top["cur_cell"] is not None:
                    cell = top["cur_cell"]
                    cell["text"] = _clean_text("".join(cell["parts"]))
                    top["cur_row"].append(cell)
                    top["cur_cell"] = None
                if top["cur_row"]:
                    top["rows"].append(top["cur_row"])
                top["cur_row"] = None
            self._table_stack.pop()

    def handle_data(self, data):
        if self._skip_depth or not self._table_stack:
            return
        top = self._table_stack[-1]
        if top["cur_cell"] is not None:
            top["cur_cell"]["parts"].append(data)


def _cell_full_text(cell):
    """Return text of cell including any text inside nested tables."""
    chunks = []
    if cell.get("text"):
        chunks.append(cell["text"])
    for nt in cell.get("nested_tables", []):
        for r in nt["rows"]:
            for nc in r:
                t = _cell_full_text(nc)
                if t:
                    chunks.append(t)
    return _clean_text(" ".join(chunks))


def _parse_tables(raw_html):
    parser = _NestedTableParser()
    parser.feed(raw_html or "")
    parser.close()
    return parser.tables


def _normalize_time_token(tok):
    """Convert '05:00 PM' or '16:30' -> '17:00' / '16:30'."""
    tok = _clean_text(tok).upper()
    m = re.match(r"^(\d{1,2}):(\d{2})(?:\s*(AM|PM|ص|م))?$", tok)
    if not m:
        return None
    hh, mm, mer = int(m.group(1)), int(m.group(2)), m.group(3)
    if mer in ("PM", "م") and hh < 12:
        hh += 12
    elif mer in ("AM", "ص") and hh == 12:
        hh = 0
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None
    return f"{hh:02d}:{mm:02d}"


def _parse_time_range(raw):
    raw_c = _clean_text(raw)
    if not raw_c or "-" not in raw_c:
        return None, None
    parts = [p.strip() for p in raw_c.split("-", 1)]
    return _normalize_time_token(parts[0]), _normalize_time_token(parts[1])


def _normalize_date_dmy_to_iso(raw):
    """Convert DD/MM/YYYY or DD-MM-YYYY -> YYYY-MM-DD (returns raw if unparseable)."""
    raw_c = _clean_text(raw)
    m = re.match(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$", raw_c)
    if not m:
        return raw_c
    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return f"{y:04d}-{mo:02d}-{d:02d}"


def _normalize_day_tokens(raw_days):
    tokens = [t.strip() for t in re.split(r"[\s,،/]+", _clean_text(raw_days)) if t.strip()]
    out = []
    for tok in tokens:
        mapped = DAY_CODE_MAP.get(tok) or DAY_CODE_MAP.get(tok.lower()) or tok
        if mapped not in out:
            out.append(mapped)
    return out


def _normalize_course_code(code):
    return _clean_text(code)


def _strip_jsessionid(url_or_path):
    if not url_or_path:
        return ""
    parsed = urllib.parse.urlparse(url_or_path)
    path = re.sub(r";jsessionid=[^/?#]*", "", parsed.path, flags=re.I)
    return path


def _extract_forms(raw_html):
    forms = {}
    for m in re.finditer(r"<form([^>]*)>(.*?)</form>", raw_html or "", re.S | re.I):
        attrs_str, body = m.groups()
        id_m = re.search(r'\bid\s*=\s*["\']([^"\']+)["\']', attrs_str, re.I)
        name_m = re.search(r'\bname\s*=\s*["\']([^"\']+)["\']', attrs_str, re.I)
        act_m = re.search(r'\baction\s*=\s*["\']([^"\']*)["\']', attrs_str, re.I)
        fid = (id_m or name_m).group(1) if (id_m or name_m) else ""
        if not fid:
            continue
        hiddens = {}
        for inp in re.finditer(r"<input([^>]*)>", body, re.I):
            ia = inp.group(1)
            tm = re.search(r'\btype\s*=\s*["\']([^"\']+)["\']', ia, re.I)
            if tm and tm.group(1).lower() != "hidden":
                continue
            nm = re.search(r'\bname\s*=\s*["\']([^"\']+)["\']', ia, re.I)
            vl = re.search(r'\bvalue\s*=\s*["\']([^"\']*)["\']', ia, re.I)
            if nm:
                hiddens[html_lib.unescape(nm.group(1))] = html_lib.unescape(vl.group(1)) if vl else ""
        forms[fid] = {
            "action": html_lib.unescape(act_m.group(1)) if act_m else "",
            "hiddens": hiddens,
            "body": body,
        }
    return forms


def _extract_viewstate(raw_html):
    m = re.search(
        r'name=["\']javax\.faces\.ViewState["\'][^>]*value=["\']([^"\']*)["\']',
        raw_html or "",
        re.I,
    )
    if not m:
        m = re.search(
            r'value=["\']([^"\']*)["\'][^>]*name=["\']javax\.faces\.ViewState["\']',
            raw_html or "",
            re.I,
        )
    return html_lib.unescape(m.group(1)) if m else ""


def _extract_selects(raw_html):
    selects = {}
    for m in re.finditer(r"<select([^>]*)>(.*?)</select>", raw_html or "", re.S | re.I):
        s_attrs, body = m.groups()
        nm = re.search(r'\bname\s*=\s*["\']([^"\']+)["\']', s_attrs, re.I)
        if not nm:
            continue
        opts = []
        selected = None
        for om in re.finditer(r"<option([^>]*)>(.*?)</option>", body, re.S | re.I):
            oa, ot = om.groups()
            vm = re.search(r'\bvalue\s*=\s*["\']([^"\']*)["\']', oa, re.I)
            val = html_lib.unescape(vm.group(1)) if vm else ""
            label = _strip_tags(ot)
            is_sel = bool(re.search(r"\bselected\b", oa, re.I))
            opts.append({"value": val, "label": label, "selected": is_sel})
            if is_sel:
                selected = val
        if selected is None and opts:
            selected = opts[0]["value"]
        selects[html_lib.unescape(nm.group(1))] = {
            "selected": selected,
            "options": opts,
        }
    return selects


# ---------------------------------------------------------------------------
# EduGate Page Parsers
# ---------------------------------------------------------------------------

def parse_student_profile(raw_html):
    """Extract student metadata (ID, name, semester, status, faculty, major, advisor)."""
    profile = {
        "student_id": "",
        "student_name": "",
        "semester": "",
        "status": "",
        "faculty": "",
        "major": "",
        "advisor": "",
        "degree": "",
    }
    label_map = {
        "semester": ("semester", "الفصل الدراسي", "الفصل"),
        "status": ("status", "academic status", "الحالة", "الحالة الأكاديمية"),
        "student_id": ("student id", "الرقم الجامعي"),
        "student_name": ("student name", "اسم الطالب"),
        "faculty": ("faculty", "الكلية"),
        "major": ("major name", "major", "التخصص"),
        "advisor": ("advisor", "المرشد الأكاديمي", "المرشد"),
    }

    for tbl in _parse_tables(raw_html):
        for row in tbl["rows"]:
            if any(c.get("nested_tables") for c in row):
                continue
            texts = [c.get("text", "") for c in row]
            texts = [t for t in texts if t != ""]
            i = 0
            while i < len(texts):
                cell_t = texts[i]
                # Handle "Key : Value" in single cell
                if ":" in cell_t:
                    k_part, v_part = cell_t.split(":", 1)
                    k_norm = k_part.strip().lower()
                    v_norm = v_part.strip()
                    matched_field = None
                    for field, aliases in label_map.items():
                        if k_norm in aliases:
                            matched_field = field
                            break
                    if matched_field:
                        if not v_norm and i + 1 < len(texts):
                            v_norm = texts[i + 1].lstrip(":").strip()
                            i += 1
                        if v_norm and not profile[matched_field]:
                            profile[matched_field] = v_norm
                else:
                    k_norm = cell_t.rstrip(":").strip().lower()
                    for field, aliases in label_map.items():
                        if k_norm in aliases and i + 1 < len(texts):
                            nxt = texts[i + 1].lstrip(":").strip()
                            if nxt and not profile[field]:
                                profile[field] = nxt
                            i += 1
                            break
                i += 1

    # Infer degree if obvious from text or major/campus
    low = (raw_html or "").lower()
    if "postgraduate" in low or "master" in low or "دبلوم عالي" in (raw_html or "") or "ماجستير" in (raw_html or ""):
        profile["degree"] = "Master's"
    elif "doctor" in low or "دكتوراه" in (raw_html or ""):
        profile["degree"] = "Doctor"
    elif "bachelor" in low or "بكالوريوس" in (raw_html or ""):
        profile["degree"] = "Bachelor"
    return profile


def _parse_slot_payload(section_val):
    """Parse EduGate hidden ':section' value: '1 @t 05:00 PM - 07:30 PM @r 1-4-1-17 @n ...'."""
    slots = []
    if not section_val:
        return slots
    for part in str(section_val).split("@n"):
        part = part.strip()
        if not part:
            continue
        room = ""
        if "@r" in part:
            left, room = part.split("@r", 1)
            room = _clean_text(room)
        else:
            left = part
        if "@t" in left:
            days_raw, time_raw = left.split("@t", 1)
        else:
            days_raw, time_raw = left, ""
        days_raw = _clean_text(days_raw)
        time_raw = _clean_text(time_raw)
        start_24, end_24 = _parse_time_range(time_raw)
        slots.append({
            "days_raw": days_raw,
            "days": _normalize_day_tokens(days_raw),
            "time_raw": time_raw,
            "start_time_24h": start_24,
            "end_time_24h": end_24,
            "room": room,
        })
    return slots


def parse_timetable(raw_html):
    """Parse Attempted Courses / Student Schedule page into structured courses."""
    profile = parse_student_profile(raw_html)
    semester = profile.get("semester", "")
    advisor = profile.get("advisor", "")
    total_credit_hours = None
    remaining_hours = None
    courses = []

    tables = _parse_tables(raw_html)
    for tbl in tables:
        if not tbl["rows"]:
            continue
        # Extract summary rows (Total Credit Hours / Student Remain Hours / Semester title)
        for row in tbl["rows"]:
            row_texts = [_cell_full_text(c) for c in row]
            joined = " ".join(row_texts)
            if not semester and re.search(r"(?:Semester|الفصل الدراسي)\s+\d{4}", joined, re.I):
                for rt in row_texts:
                    if re.search(r"Semester|الفصل", rt, re.I) and "print" not in rt.lower():
                        semester = rt
                        break
            if len(row_texts) >= 2:
                k_low = row_texts[0].rstrip(":").strip().lower()
                if "total credit hours" in k_low or "مجموع الساعات" in k_low:
                    try:
                        total_credit_hours = float(row_texts[1]) if "." in row_texts[1] else int(row_texts[1])
                    except ValueError:
                        pass
                elif "remain hours" in k_low or "الساعات المتبقية" in k_low:
                    try:
                        remaining_hours = float(row_texts[1]) if "." in row_texts[1] else int(row_texts[1])
                    except ValueError:
                        pass
                elif k_low in ("advisor", "المرشد الأكاديمي", "المرشد") and row_texts[1]:
                    advisor = row_texts[1]

        header = [_cell_full_text(c).lower() for c in tbl["rows"][0]]
        is_schedule_tbl = (
            tbl["id"].endswith("dataTbl")
            or (
                any("course code" in h or "رمز المقرر" in h for h in header)
                and any("course name" in h or "اسم المقرر" in h for h in header)
            )
        )
        if not is_schedule_tbl:
            continue

        # Map column indices dynamically
        col_idx = {}
        for idx, h in enumerate(header):
            if "course code" in h or "رمز المقرر" in h:
                col_idx["code"] = idx
            elif "course name" in h or "اسم المقرر" in h:
                col_idx["name"] = idx
            elif "activity" in h or "النشاط" in h:
                col_idx["activity"] = idx
            elif "section" in h or "الشعبة" in h:
                col_idx["section"] = idx
            elif "credit" in h or "الساعات" in h:
                col_idx["credits"] = idx
            elif "day" in h or "اليوم" in h or "الوقت" in h:
                col_idx["day_time"] = idx
            elif "registration" in h or "تاريخ التسجيل" in h:
                col_idx["reg_date"] = idx

        for row in tbl["rows"][1:]:
            if len(row) < 4:
                continue
            code = _normalize_course_code(_cell_full_text(row[col_idx.get("code", 0)]))
            name = _cell_full_text(row[col_idx.get("name", 1)])
            if not code and not name:
                continue
            activity = _cell_full_text(row[col_idx["activity"]]) if "activity" in col_idx and col_idx["activity"] < len(row) else ""
            section = _cell_full_text(row[col_idx["section"]]) if "section" in col_idx and col_idx["section"] < len(row) else ""
            credits_raw = _cell_full_text(row[col_idx["credits"]]) if "credits" in col_idx and col_idx["credits"] < len(row) else ""
            try:
                credits = float(credits_raw) if "." in credits_raw else (int(credits_raw) if credits_raw else None)
            except ValueError:
                credits = None
            reg_date = _cell_full_text(row[col_idx["reg_date"]]) if "reg_date" in col_idx and col_idx["reg_date"] < len(row) else ""

            # Hidden inputs in Details cell
            instructor = ""
            section_payload = ""
            for c in row:
                for inp_name, inp_val in c.get("inputs", {}).items():
                    if inp_name.endswith(":instructor"):
                        instructor = _clean_text(inp_val)
                    elif inp_name.endswith(":section"):
                        section_payload = inp_val

            slots = _parse_slot_payload(section_payload)
            if not slots and "day_time" in col_idx and col_idx["day_time"] < len(row):
                dt_cell = row[col_idx["day_time"]]
                # Check nested table rows for day/time
                for nt in dt_cell.get("nested_tables", []):
                    for nr in nt["rows"]:
                        vals = [_cell_full_text(nc) for nc in nr if _cell_full_text(nc)]
                        if len(vals) >= 2:
                            s24, e24 = _parse_time_range(vals[1])
                            slots.append({
                                "days_raw": vals[0],
                                "days": _normalize_day_tokens(vals[0]),
                                "time_raw": vals[1],
                                "start_time_24h": s24,
                                "end_time_24h": e24,
                                "room": vals[2] if len(vals) > 2 else "",
                            })
                        elif len(vals) == 1 and re.search(r"\d{1,2}:\d{2}", vals[0]):
                            s24, e24 = _parse_time_range(vals[0])
                            slots.append({
                                "days_raw": "",
                                "days": [],
                                "time_raw": vals[0],
                                "start_time_24h": s24,
                                "end_time_24h": e24,
                                "room": "",
                            })

            courses.append({
                "course_code": code,
                "course_name": name,
                "activity": activity,
                "section": section,
                "credit_hours": credits,
                "instructor": instructor,
                "registration_date": reg_date,
                "slots": slots,
            })

    return {
        "available": True,
        "semester": semester,
        "advisor": advisor,
        "total_credit_hours": total_credit_hours,
        "remaining_hours": remaining_hours,
        "courses": courses,
    }


def parse_final_exams(raw_html):
    """Parse Final Exams schedule page."""
    profile = parse_student_profile(raw_html)
    exams = []
    for tbl in _parse_tables(raw_html):
        if len(tbl["rows"]) < 2:
            continue
        header_row_idx = None
        for r_idx, row in enumerate(tbl["rows"][:3]):
            cells_low = [_cell_full_text(c).lower() for c in row]
            if any("course code" in h or "رمز المقرر" in h for h in cells_low) and any(
                "exam date" in h or "تاريخ" in h for h in cells_low
            ):
                header_row_idx = r_idx
                break
        if header_row_idx is None:
            continue

        header = [_cell_full_text(c).lower() for c in tbl["rows"][header_row_idx]]
        col_idx = {}
        for idx, h in enumerate(header):
            if "course code" in h or "رمز المقرر" in h:
                col_idx["code"] = idx
            elif "course name" in h or "اسم المقرر" in h:
                col_idx["name"] = idx
            elif "section" in h or "الشعبة" in h:
                col_idx["section"] = idx
            elif "exam date" in h or "تاريخ" in h:
                col_idx["date"] = idx
            elif "exam day" in h or "اليوم" in h:
                col_idx["day"] = idx
            elif "session" in h or "الفترة" in h or "الجلسة" in h:
                col_idx["session"] = idx
            elif "time" in h or "الوقت" in h:
                col_idx["time"] = idx
            elif "campus" in h or "المقر" in h or "القاعة" in h or "place" in h:
                col_idx["campus"] = idx

        for row in tbl["rows"][header_row_idx + 1:]:
            if len(row) < 4:
                continue
            code = _normalize_course_code(_cell_full_text(row[col_idx.get("code", 0)]))
            name = _cell_full_text(row[col_idx.get("name", 1)])
            if not code and not name:
                continue
            date_raw = _cell_full_text(row[col_idx["date"]]) if "date" in col_idx and col_idx["date"] < len(row) else ""
            day_raw = _cell_full_text(row[col_idx["day"]]) if "day" in col_idx and col_idx["day"] < len(row) else ""
            time_raw = _cell_full_text(row[col_idx["time"]]) if "time" in col_idx and col_idx["time"] < len(row) else ""
            s24, e24 = _parse_time_range(time_raw)
            exams.append({
                "course_code": code,
                "course_name": name,
                "section": _cell_full_text(row[col_idx["section"]]) if "section" in col_idx and col_idx["section"] < len(row) else "",
                "exam_date_raw": date_raw,
                "exam_date_hijri": _normalize_date_dmy_to_iso(date_raw) if re.search(r"14\d{2}", date_raw) else "",
                "exam_day": day_raw,
                "session": _cell_full_text(row[col_idx["session"]]) if "session" in col_idx and col_idx["session"] < len(row) else "",
                "time_raw": time_raw,
                "start_time_24h": s24,
                "end_time_24h": e24,
                "campus": _cell_full_text(row[col_idx["campus"]]) if "campus" in col_idx and col_idx["campus"] < len(row) else "",
            })

    return {
        "available": True,
        "semester": profile.get("semester", ""),
        "exams": exams,
    }


def parse_courses_results(raw_html):
    """Parse Courses Results (Final Grades) page."""
    profile = parse_student_profile(raw_html)
    selects = _extract_selects(raw_html)

    term_select_name = ""
    available_terms = []
    selected_term_code = ""
    selected_term_name = profile.get("semester", "")
    for sname, sdata in selects.items():
        if sdata["options"]:
            term_select_name = sname
            available_terms = [{"code": o["value"], "name": o["label"], "selected": o["selected"]} for o in sdata["options"]]
            selected_term_code = sdata["selected"] or ""
            for o in sdata["options"]:
                if o["value"] == selected_term_code:
                    selected_term_name = o["label"]
                    break
            break

    notice = ""
    courses = []
    for tbl in _parse_tables(raw_html):
        if not tbl["rows"]:
            continue
        if len(tbl["rows"]) == 1:
            txt = " ".join(_cell_full_text(c) for c in tbl["rows"][0]).strip()
            if "evaluation" in txt.lower() or "تقييم" in txt:
                notice = txt
            continue
        header = [_cell_full_text(c).lower() for c in tbl["rows"][0]]
        if not (any("course code" in h or "رمز المقرر" in h for h in header) and any("grade" in h or "التقدير" in h for h in header)):
            continue
        col_idx = {}
        for idx, h in enumerate(header):
            if "course code" in h or "رمز المقرر" in h:
                col_idx["code"] = idx
            elif "course name" in h or "اسم المقرر" in h:
                col_idx["name"] = idx
            elif "grade" in h or "التقدير" in h:
                col_idx["grade"] = idx
            elif "mark" in h or "الدرجة" in h or "العلامة" in h:
                col_idx["mark"] = idx
        for row in tbl["rows"][1:]:
            if len(row) < 2:
                continue
            code = _normalize_course_code(_cell_full_text(row[col_idx.get("code", 0)]))
            name = _cell_full_text(row[col_idx.get("name", 1)])
            if not code and not name:
                continue
            grade = _cell_full_text(row[col_idx["grade"]]) if "grade" in col_idx and col_idx["grade"] < len(row) else ""
            mark_raw = _cell_full_text(row[col_idx["mark"]]) if "mark" in col_idx and col_idx["mark"] < len(row) else ""
            mark = None
            if mark_raw:
                try:
                    mark = float(mark_raw) if "." in mark_raw else int(mark_raw)
                except ValueError:
                    mark = mark_raw
            courses.append({
                "course_code": code,
                "course_name": name,
                "grade": grade or None,
                "mark": mark,
            })

    return {
        "available": True,
        "semester": selected_term_name,
        "term_code": selected_term_code,
        "term_select_name": term_select_name,
        "available_terms": available_terms,
        "notice": notice,
        "courses": courses,
    }


def _parse_gpa_summary_table(tbl):
    """Parse EduGate transcript 3-row summary table (Semester / Cumulative GPA)."""
    if len(tbl["rows"]) < 2:
        return None
    header = [_cell_full_text(c).lower() for c in tbl["rows"][0]]
    if not any("gpa" in h or "المعدل" in h for h in header):
        return None
    col_idx = {}
    for idx, h in enumerate(header):
        if "registered" in h or "المسجلة" in h:
            col_idx["registered_hours"] = idx
        elif "passed" in h or "المجتازة" in h:
            col_idx["passed_hours"] = idx
        elif "graded" in h or "المحتسبة" in h:
            col_idx["graded_hours"] = idx
        elif "points" in h or "النقاط" in h:
            col_idx["points"] = idx
        elif "gpa" in h or "المعدل" in h:
            col_idx["gpa"] = idx

    def _num(val):
        if not val:
            return None
        try:
            f = float(val)
            return int(f) if f.is_integer() and "." not in val else f
        except ValueError:
            return None

    out = {"semester": {}, "cumulative": {}}
    for row in tbl["rows"][1:]:
        label = _cell_full_text(row[0]).lower()
        target = None
        if "semester" in label or "الفصل" in label:
            target = "semester"
        elif "cumulative" in label or "التراكمي" in label:
            target = "cumulative"
        if not target:
            continue
        entry = {}
        for k, ci in col_idx.items():
            entry[k] = _num(_cell_full_text(row[ci])) if ci < len(row) else None
        out[target] = entry
    return out


def parse_transcript(raw_html):
    """Parse Academic Transcript page (all semesters + semester/cumulative GPAs)."""
    general_status = ""
    terms = []
    cur_term = None

    tables = _parse_tables(raw_html)
    for tbl in tables:
        if not tbl["rows"]:
            continue
        flat_first = " ".join(_cell_full_text(c) for c in tbl["rows"][0])

        # Detect General Status outside or inside small tables
        if len(tbl["rows"]) == 1 and len(tbl["rows"][0]) >= 1:
            # Term header e.g. "First Semester 2025/2026 (471)"
            m_term = re.match(r"^(.+?)\s*\((\d+)\)\s*$", flat_first)
            if m_term and any(w in flat_first.lower() for w in ("semester", "فصل")):
                if cur_term:
                    terms.append(cur_term)
                cur_term = {
                    "term_name": m_term.group(1).strip(),
                    "term_code": m_term.group(2).strip(),
                    "major": "",
                    "plan_type": "",
                    "probation_count": None,
                    "courses": [],
                    "semester_summary": {},
                    "cumulative_summary": {},
                }
                continue

            # Metadata row under term e.g. ['Major name : Computer Science', 'Plan Type : Major Plan', 'Probation Count : 0']
            if cur_term and any("major" in c.lower() or "التخصص" in c for c in [_cell_full_text(x) for x in tbl["rows"][0]]):
                for c in tbl["rows"][0]:
                    ct = _cell_full_text(c)
                    if ":" in ct:
                        k, v = [p.strip() for p in ct.split(":", 1)]
                        kl = k.lower()
                        if "major" in kl or "التخصص" in kl:
                            cur_term["major"] = v
                        elif "plan" in kl or "الخطة" in kl:
                            cur_term["plan_type"] = v
                        elif "probation" in kl or "الإنذار" in kl:
                            try:
                                cur_term["probation_count"] = int(v)
                            except ValueError:
                                cur_term["probation_count"] = v
                continue

        if not cur_term:
            continue

        header = [_cell_full_text(c).lower() for c in tbl["rows"][0]]
        if any("course code" in h or "رمز المقرر" in h for h in header) and any(
            "credit" in h or "الساعات" in h for h in header
        ):
            col_idx = {}
            for idx, h in enumerate(header):
                if "course code" in h or "رمز المقرر" in h:
                    col_idx["code"] = idx
                elif "course name" in h or "اسم المقرر" in h:
                    col_idx["name"] = idx
                elif "credit" in h or "الساعات" in h:
                    col_idx["credits"] = idx
                elif "mark" in h or "الدرجة" in h or "العلامة" in h:
                    col_idx["mark"] = idx
                elif "grade" in h or "التقدير" in h:
                    col_idx["grade"] = idx

            for row in tbl["rows"][1:]:
                if len(row) < 2:
                    continue
                code = _normalize_course_code(_cell_full_text(row[col_idx.get("code", 0)]))
                name = _cell_full_text(row[col_idx.get("name", 1)])
                if not code and not name:
                    continue
                cr_raw = _cell_full_text(row[col_idx["credits"]]) if "credits" in col_idx and col_idx["credits"] < len(row) else ""
                mk_raw = _cell_full_text(row[col_idx["mark"]]) if "mark" in col_idx and col_idx["mark"] < len(row) else ""
                gr_raw = _cell_full_text(row[col_idx["grade"]]) if "grade" in col_idx and col_idx["grade"] < len(row) else ""
                try:
                    cr = float(cr_raw) if "." in cr_raw else (int(cr_raw) if cr_raw else None)
                except ValueError:
                    cr = None
                mk = None
                if mk_raw:
                    try:
                        mk = float(mk_raw) if "." in mk_raw else int(mk_raw)
                    except ValueError:
                        mk = mk_raw
                cur_term["courses"].append({
                    "course_code": code,
                    "course_name": name,
                    "credit_hours": cr,
                    "mark": mk,
                    "grade": gr_raw or None,
                })
            continue

        gpa_sum = _parse_gpa_summary_table(tbl)
        if gpa_sum:
            cur_term["semester_summary"] = gpa_sum.get("semester", {})
            cur_term["cumulative_summary"] = gpa_sum.get("cumulative", {})

    if cur_term:
        terms.append(cur_term)

    plain = _strip_tags(raw_html)
    m_gs2 = re.search(
        r"General Status\s*:?\s*([A-Za-z][A-Za-z ]*?)(?=\s+(?:Probation|First|Second|Third|Summer|\d)|$)",
        plain,
    )
    if m_gs2:
        general_status = _clean_text(m_gs2.group(1))
    else:
        m_ar = re.search(r"الحالة العامة\s*:?\s*([^\s:]+)", plain)
        if m_ar:
            general_status = _clean_text(m_ar.group(1))

    latest_term = terms[0] if terms else None
    return {
        "available": True,
        "general_status": general_status,
        "terms_count": len(terms),
        "latest_term": latest_term,
        "terms": terms,
    }


def _normalize_cal_status(raw_status):
    s = _clean_text(raw_status).upper()
    if "END" in s or "انتهى" in raw_status or "منتهي" in raw_status:
        return "ended"
    if "NOW" in s or "الآن" in raw_status or "جاري" in raw_status or "مفتوح" in raw_status:
        return "active"
    if "SOON" in s or "قريباً" in raw_status or "قريبا" in raw_status:
        return "upcoming"
    return _clean_text(raw_status).lower() or "unknown"


def parse_academic_calendar(raw_html):
    """Parse EduGate Academic Calendar page into machine-readable events."""
    selects = _extract_selects(raw_html)
    degree = ""
    degree_select_name = ""
    degree_options = []
    semester = ""
    term_code = ""
    term_select_name = ""

    for sname, sdata in selects.items():
        labels = [o["label"].lower() for o in sdata["options"]]
        if any(w in " ".join(labels) for w in ("bachelor", "master", "diploma", "بكالوريوس", "ماجستير")):
            degree_select_name = sname
            degree_options = sdata["options"]
            for o in sdata["options"]:
                if o["value"] == sdata["selected"]:
                    degree = o["label"]
                    break
        elif any(w in " ".join(labels) for w in ("semester", "فصل")):
            term_select_name = sname
            term_code = sdata["selected"] or ""
            for o in sdata["options"]:
                if o["value"] == sdata["selected"]:
                    semester = o["label"]
                    break

    tables = _parse_tables(raw_html)
    events = []

    # EduGate's calendar layout puts Event/Start/End headers in an outer table whose row 2 contains
    # 6 nested column tables (Event, Start Gregorian, Start Hijri, End Gregorian, End Hijri, Status).
    event_tbl_idx = None
    for idx, tbl in enumerate(tables):
        if len(tbl["rows"]) >= 3:
            first_row = [c.get("text", "").lower() for c in tbl["rows"][0]]
            if any(h in ("event", "الحدث") for h in first_row):
                event_tbl_idx = idx
                break

    if event_tbl_idx is not None:
        outer = tables[event_tbl_idx]
        nested_cols = [
            c["nested_tables"][0]
            for c in outer["rows"][2]
            if c.get("nested_tables")
        ] if len(outer["rows"]) >= 3 else []

        if len(nested_cols) >= 6:
            ev_rows = [_cell_full_text(r[0]) for r in nested_cols[0]["rows"] if r]
            sg_rows = [_cell_full_text(r[0]) for r in nested_cols[1]["rows"] if r]
            sh_rows = [_cell_full_text(r[0]) for r in nested_cols[2]["rows"] if r]
            eg_rows = [_cell_full_text(r[0]) for r in nested_cols[3]["rows"] if r]
            eh_rows = [_cell_full_text(r[0]) for r in nested_cols[4]["rows"] if r]
            st_rows = [_cell_full_text(r[0]) for r in nested_cols[5]["rows"] if r]
        elif event_tbl_idx + 5 < len(tables):
            ev_rows = [_cell_full_text(r[0]) for r in outer["rows"][2:] if r]
            sg_rows = [_cell_full_text(r[0]) for r in tables[event_tbl_idx + 1]["rows"] if r]
            sh_rows = [_cell_full_text(r[0]) for r in tables[event_tbl_idx + 2]["rows"] if r]
            eg_rows = [_cell_full_text(r[0]) for r in tables[event_tbl_idx + 3]["rows"] if r]
            eh_rows = [_cell_full_text(r[0]) for r in tables[event_tbl_idx + 4]["rows"] if r]
            st_rows = [_cell_full_text(r[0]) for r in tables[event_tbl_idx + 5]["rows"] if r]
        else:
            ev_rows = sg_rows = sh_rows = eg_rows = eh_rows = st_rows = []

        count = min(len(ev_rows), len(sg_rows), len(sh_rows), len(eg_rows), len(eh_rows), len(st_rows))
        for i in range(count):
            ev_name = ev_rows[i]
            if not ev_name:
                continue
            raw_st = st_rows[i]
            events.append({
                "event": ev_name,
                "start_date": _normalize_date_dmy_to_iso(sg_rows[i]),
                "start_date_hijri": _normalize_date_dmy_to_iso(sh_rows[i]),
                "end_date": _normalize_date_dmy_to_iso(eg_rows[i]),
                "end_date_hijri": _normalize_date_dmy_to_iso(eh_rows[i]),
                "status": _normalize_cal_status(raw_st),
                "raw_status": raw_st,
            })
    else:
        # Fallback: standard single 6-column table
        for tbl in tables:
            if len(tbl["rows"]) < 2:
                continue
            hdr = " ".join(_cell_full_text(c).lower() for c in tbl["rows"][0])
            if ("event" in hdr or "الحدث" in hdr) and len(tbl["rows"][0]) >= 5:
                for row in tbl["rows"][1:]:
                    vals = [_cell_full_text(c) for c in row]
                    if len(vals) >= 6 and vals[0]:
                        events.append({
                            "event": vals[0],
                            "start_date": _normalize_date_dmy_to_iso(vals[1]),
                            "start_date_hijri": _normalize_date_dmy_to_iso(vals[2]),
                            "end_date": _normalize_date_dmy_to_iso(vals[3]),
                            "end_date_hijri": _normalize_date_dmy_to_iso(vals[4]),
                            "status": _normalize_cal_status(vals[5]),
                            "raw_status": vals[5],
                        })

    add_drop_events = [
        ev for ev in events
        if any(kw in ev["event"].lower() for kw in ADD_DROP_KEYWORDS)
    ]

    return {
        "available": bool(events),
        "note": "EduGate internal system windows; check official university announcements for exact holidays and midterms.",
        "degree": degree,
        "degree_select_name": degree_select_name,
        "degree_options": degree_options,
        "semester": semester,
        "term_code": term_code,
        "term_select_name": term_select_name,
        "add_drop_events": add_drop_events,
        "all_events": events,
    }


def parse_drop_add_page(url, raw_html, menu_available=True):
    """
    Fingerprint the Drop-Add Courses page (menuForm:stdOnlineRegistration2).
    Strips volatile JSF ViewState/jsessionid/form tokens so any genuine change
    (opening registration, updated notice message, or new controls) triggers an alert.
    """
    if not menu_available or raw_html is None:
        return {
            "menu_available": False,
            "is_open": False,
            "page_path": "",
            "messages": [],
            "content_hash": "",
        }

    page_path = _strip_jsessionid(url)
    # Extract main content form (myForm) or body
    m_main = re.search(r'<form[^>]+id=["\']myForm["\'][^>]*>(.*?)</form>', raw_html, re.S | re.I)
    area = m_main.group(1) if m_main else raw_html

    # Strip scripts, styles, hidden inputs, jsessionids, and marquee announcements
    cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", area, flags=re.S | re.I)
    cleaned = re.sub(r"<input[^>]+type=[\"']hidden[\"'][^>]*>", " ", cleaned, flags=re.I)
    cleaned = re.sub(r";jsessionid=[^\"'&\s<]+", "", cleaned, flags=re.I)

    # Collect visible error/notice/status lines (excluding repeated profile box headers)
    messages = []
    for tbl in _parse_tables(cleaned):
        if tbl["id"].endswith("dataTbl"):
            continue
        for row in tbl["rows"]:
            row_txt = _clean_text(" ".join(_cell_full_text(c) for c in row))
            if not row_txt:
                continue
            low = row_txt.lower()
            if any(skip in low for skip in ("student id :", "student name :", "semester :", "status :", "faculty :", "major name :")):
                continue
            if row_txt not in messages:
                messages.append(row_txt)

    if not messages:
        plain = _strip_tags(cleaned)
        if plain:
            messages.append(plain[:500])

    # Determine if Drop-Add actually opened vs redirected back to homeIndex with a closed message
    joined_msg = " ".join(messages).lower()
    closed_hints = (
        "contact your deanship",
        "not allowed",
        "closed",
        "غير متاح",
        "مراجعة عمادة",
        "غير مسموح",
        "انتهت فترة",
    )
    redirected_home = page_path.endswith("homeIndex.faces") or page_path.endswith("home.faces")
    has_reg_controls = bool(
        re.search(r"(?:add\s*course|drop\s*course|register|إضافة\s*مقرر|حذف\s*مقرر|الشعب\s*المتاحة)", cleaned, re.I)
    ) and not redirected_home

    is_open = bool((not redirected_home or has_reg_controls) and not any(h in joined_msg for h in closed_hints))

    # Build deterministic content fingerprint
    norm_payload = json.dumps(
        {
            "page_path": page_path,
            "is_open": is_open,
            "messages": messages,
            "normalized_text": _strip_tags(cleaned),
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    content_hash = hashlib.sha256(norm_payload.encode("utf-8")).hexdigest()

    return {
        "menu_available": True,
        "is_open": is_open,
        "page_path": page_path,
        "messages": messages,
        "content_hash": content_hash,
    }


def _resolve_url(base_url, rel_or_abs):
    if not rel_or_abs:
        return ""
    rel_or_abs = html_lib.unescape(rel_or_abs).strip()
    if rel_or_abs.startswith(("http://", "https://")):
        return rel_or_abs
    return urllib.parse.urljoin(base_url.rstrip("/") + "/", rel_or_abs.lstrip("/"))


def parse_announcement_detail_html(raw_html, base_url="", fallback_title=""):
    """Parse studentMessagesIndex.faces detail view into title, body, links, and images."""
    m_main = re.search(r'<form[^>]+id=["\']myForm["\'][^>]*>(.*?)</form>', raw_html or "", re.S | re.I)
    area = m_main.group(1) if m_main else (raw_html or "")
    area_clean = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", area, flags=re.S | re.I)

    images = []
    for im in re.finditer(r'<img[^>]+src=["\']([^"\']+)["\']', area_clean, re.I):
        src = im.group(1).strip()
        low = src.lower()
        if any(skip in low for skip in ("loading", "arrow", "follow.png", "facebook", "googleplus", "youtube", "twitter", "icon", "logo", "banner")):
            continue
        if low.endswith("/temp/") or low.endswith("/temp"):
            continue
        full_src = _resolve_url(base_url, src)
        if full_src and full_src not in images:
            images.append(full_src)

    links = []
    chrome_link_hints = ("homeindex.faces", "sdl.edu.sa", "facebook", "linkedin", "youtube", "twitter", "googleplus", "instagram")
    for am in re.finditer(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', area_clean, re.S | re.I):
        href, inner = am.groups()
        href = href.strip()
        if not href or href == "#" or href.lower().startswith("javascript:"):
            continue
        if any(h in href.lower() for h in chrome_link_hints):
            continue
        full_href = _resolve_url(base_url, href)
        if full_href and full_href not in links:
            links.append(full_href)

    # Extract meaningful text lines excluding navigation/chrome
    skip_exact = {"Back", "رجوع", "Print", "طباعة", "Student Messages", "Details", "Student Messages Details", "Student Messages Details Back", "رسائل الطالب", "التفاصيل"}
    lines = []
    for tbl in _parse_tables(area_clean):
        for row in tbl["rows"]:
            if any(c.get("nested_tables") for c in row):
                continue
            row_txt = _clean_text(" ".join(c.get("text", "") for c in row))
            if not row_txt or row_txt in skip_exact:
                continue
            low = row_txt.lower()
            if any(skip in low for skip in ("student id :", "student name :", "semester :", "status :", "faculty :", "major name :")):
                continue
            if row_txt not in lines:
                lines.append(row_txt)

    title = fallback_title or (lines[0] if lines else ("EduGate Announcement" if (links or images) else ""))
    body = "\n".join(lines)
    if not title and not body and not links and not images:
        return None
    ann_id = hashlib.sha256(f"{title}|{body}|{','.join(links)}|{','.join(images)}".encode("utf-8")).hexdigest()[:16]
    return {
        "id": ann_id,
        "title": title,
        "body": body,
        "links": links,
        "images": images,
    }


def parse_home_announcement_rows(home_html):
    """Extract announcement row trigger params and titles from homeIndex.faces myForm:dataTbl."""
    rows_out = []
    for tbl in _parse_tables(home_html):
        if not tbl["id"].endswith("dataTbl"):
            continue
        for r_idx, row in enumerate(tbl["rows"]):
            if r_idx == 0 and any(
                "subject" in _cell_full_text(c).lower() or "الموضوع" in _cell_full_text(c)
                for c in row
            ):
                continue
            title = _cell_full_text(row[0]) if row else ""
            snippet = _cell_full_text(row[1]) if len(row) > 1 else ""
            trigger = None
            for c in row:
                for lnk in c.get("links", []):
                    oc = lnk.get("onclick", "")
                    m_dict = re.search(r"\{([^}]+)\}", oc)
                    if m_dict and "messageDetails" in oc:
                        pairs = dict(re.findall(r"'([^']+)':'([^']*)'", m_dict.group(1)))
                        if pairs:
                            trigger = pairs
                            break
                if trigger:
                    break
            if trigger or title or snippet:
                rows_out.append({
                    "title": title or snippet,
                    "snippet": snippet,
                    "trigger": trigger,
                })
    return rows_out


# ---------------------------------------------------------------------------
# EduGate Resilient JSF Client
# ---------------------------------------------------------------------------

class _HttpsUpgradeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Upgrade same-host http:// 30x redirects to https:// when base_url is HTTPS (avoids flaky port-80 hops)."""

    def __init__(self, target_host):
        super().__init__()
        self.target_host = (target_host or "").lower()

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlparse(newurl)
        if parsed.scheme == "http" and (parsed.hostname or "").lower() == self.target_host:
            netloc = parsed.hostname
            if parsed.port and parsed.port not in (80, 443):
                netloc = f"{parsed.hostname}:{parsed.port}"
            newurl = urllib.parse.urlunparse(("https", netloc, parsed.path, parsed.params, parsed.query, parsed.fragment))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class EduGateClient:
    """Standard-library HTTP/JSF client for EduGate portals with blank-page & session recovery."""

    def __init__(self, base_url, user_id, password, lang="en", timeout=20, retries=3):
        self.base_url = (base_url or "").strip().rstrip("/")
        self.user_id = user_id or ""
        self.password = password or ""
        self.lang = "ar" if str(lang).lower().startswith("ar") else "en"
        self.timeout = timeout
        self.retries = max(1, retries)
        self.prefix = ""
        self.cj = None
        self.opener = None
        self.last_url = ""
        self.last_html = ""
        self._home_url = ""
        self._home_html = ""
        self.logged_in = False
        self._reset_session()

    def _reset_session(self):
        self.cj = http.cookiejar.CookieJar()
        handlers = [
            urllib.request.HTTPSHandler(context=_get_ssl_context()),
            urllib.request.HTTPCookieProcessor(self.cj),
        ]
        parsed_base = urllib.parse.urlparse(self.base_url)
        if parsed_base.scheme == "https" and parsed_base.hostname:
            handlers.insert(0, _HttpsUpgradeRedirectHandler(parsed_base.hostname))
        self.opener = urllib.request.build_opener(*handlers)
        self.opener.addheaders = [
            ("User-Agent", DEFAULT_USER_AGENT),
            ("Accept-Language", "en-US,en;q=0.9,ar;q=0.8" if self.lang == "en" else "ar,en-US;q=0.8,en;q=0.7"),
        ]
        self.last_url = ""
        self.last_html = ""
        self._home_url = ""
        self._home_html = ""
        self.logged_in = False

    def _validate_html(self, url, body):
        if body is None:
            raise EduGateTransientError(f"EduGate returned an empty/white response from {url}")
        stripped = body.strip()
        low = stripped.lower()
        # Handle tiny JS redirect wrapper on root landing (e.g. document.location.href="/ut/init")
        if len(stripped) < 600 and "location.href" in low:
            return
        if len(stripped) < 300:
            raise EduGateTransientError(f"EduGate returned an empty/white response from {url}")
        if "<html" not in low and "<form" not in low:
            raise EduGateTransientError(f"EduGate returned malformed/blank HTML from {url}")
        # Check completely blank body
        m_body = re.search(r"<body[^>]*>(.*?)</body>", body, re.S | re.I)
        if m_body and not _strip_tags(m_body.group(1)):
            raise EduGateTransientError(f"EduGate returned an empty <body> (white screen) from {url}")

    def _raw_get(self, path_or_url):
        url = path_or_url if path_or_url.startswith(("http://", "https://")) else self.base_url + path_or_url
        try:
            resp = self.opener.open(url, timeout=self.timeout)
            final_url = resp.geturl()
            body = resp.read().decode("utf-8", "replace")
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as e:
            raise EduGateTransientError(f"Network error fetching {url}: {e}") from e

        self._validate_html(final_url, body)
        # Follow JS-only root redirect if present
        m_js = re.search(r'location\.href\s*=\s*["\']([^"\']+)["\']', body)
        if len(body) < 600 and m_js:
            nxt = urllib.parse.urljoin(final_url, m_js.group(1))
            return self._raw_get(nxt)

        self.last_url = final_url
        self.last_html = body
        return final_url, body

    def _raw_post_jsf(self, form_id, extra_params, source_url=None, source_html=None):
        src_url = source_url or self.last_url
        src_html = source_html or self.last_html
        forms = _extract_forms(src_html)
        form = forms.get(form_id)
        if not form:
            raise EduGateTransientError(f"JSF form '{form_id}' not found on {src_url}")
        action = form["action"] or src_url
        if not action.startswith(("http://", "https://")):
            action = urllib.parse.urljoin(src_url, action)

        data = dict(form["hiddens"])
        if "javax.faces.ViewState" not in data:
            vs = _extract_viewstate(src_html)
            if vs:
                data["javax.faces.ViewState"] = vs
        data.update(extra_params)

        encoded = urllib.parse.urlencode(data).encode("utf-8")
        req = urllib.request.Request(action, data=encoded)
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
        req.add_header("Referer", src_url)
        try:
            resp = self.opener.open(req, timeout=self.timeout)
            final_url = resp.geturl()
            body = resp.read().decode("utf-8", "replace")
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as e:
            raise EduGateTransientError(f"Network error posting JSF form '{form_id}': {e}") from e

        self._validate_html(final_url, body)
        self.last_url = final_url
        self.last_html = body
        return final_url, body

    def _detect_prefix(self, url, body):
        path = _strip_jsessionid(url)
        m = re.match(r"^(/[^/]+)/(?:init|ui/)", path)
        if m:
            self.prefix = m.group(1)
            return
        m2 = re.search(r'action=["\'](/[^/]+)/ui/', body or "")
        if m2:
            self.prefix = m2.group(1)

    def _is_login_page(self, url, body):
        p = _strip_jsessionid(url)
        return ("loginUsersLink" in (body or "") and "username" in (body or "")) or p.endswith("/ui/home.faces")

    def _login_once(self):
        self._reset_session()
        init_path = f"{self.prefix}/init" if self.prefix else "/"
        url, body = self._raw_get(init_path)
        self._detect_prefix(url, body)

        # Toggle language on login page if requested
        if self.lang == "en":
            m_eng = re.search(
                r"jsfcljs\(document\.getElementById\('([^']+)'\),\s*\{'([^']+)':'([^']+)'\}[^>]*>\s*English\s*<",
                body,
                re.I,
            )
            if m_eng:
                url, body = self._raw_post_jsf(m_eng.group(1), {m_eng.group(2): m_eng.group(3)})

        forms = _extract_forms(body)
        login_form_id = "myForm" if "myForm" in forms else (next(iter(forms.keys()), "myForm"))
        url, body = self._raw_post_jsf(
            login_form_id,
            {
                "username": self.user_id,
                "password": self.password,
                "loginUsersLink": "loginUsersLink",
                "tabs": "on",
            },
        )

        if self._is_login_page(url, body):
            # Look for explicit authentication error message
            err_m = re.search(r'class=["\'][^"\']*ERR[^"\']*["\'][^>]*>(.*?)</', body, re.S | re.I)
            err_txt = _strip_tags(err_m.group(1)) if err_m else ""
            if err_txt:
                raise EduGateAuthError(f"EduGate login failed: {err_txt}")
            raise EduGateAuthError("EduGate login failed: invalid username/password or rejected session.")

        self._detect_prefix(url, body)
        self._home_url = url
        self._home_html = body
        self.logged_in = True
        return url, body

    def login(self):
        """Authenticate into EduGate with automatic retries on blank pages or timeouts."""
        last_err = None
        for attempt in range(self.retries):
            try:
                return self._login_once()
            except EduGateAuthError:
                raise
            except EduGateTransientError as e:
                last_err = e
                if attempt < self.retries - 1:
                    time.sleep(min(6, 1.5 * (2 ** attempt)))
        raise last_err or EduGateTransientError("EduGate login failed after retries.")

    def _run_with_recovery(self, fn):
        """Execute an authenticated operation with blank-page retry and session re-login."""
        if not self.logged_in:
            self.login()
        last_err = None
        for attempt in range(self.retries):
            try:
                return fn()
            except EduGateTransientError as e:
                last_err = e
                if attempt < self.retries - 1:
                    time.sleep(min(6, 1.5 * (2 ** attempt)))
                    self.login()
        raise last_err or EduGateTransientError("EduGate operation failed after retries.")

    def discover_menu(self):
        """Parse sidebar menuForm links into {jsf_param_key: {'label': ..., 'params': ...}}."""
        html_src = self._home_html or self.last_html
        forms = _extract_forms(html_src)
        menu_body = forms.get("menuForm", {}).get("body", "")
        items = {}
        for m in re.finditer(r'<a[^>]+onclick="([^"]*jsfcljs[^"]*)"[^>]*>(.*?)</a>', menu_body, re.S | re.I):
            onclick, inner = m.groups()
            label = _strip_tags(inner)
            m_dict = re.search(r"\{([^}]+)\}", onclick)
            if not m_dict:
                continue
            pairs = dict(re.findall(r"'([^']+)':'([^']*)'", m_dict.group(1)))
            if not pairs:
                continue
            key = next(iter(pairs.keys()))
            items[key] = {"label": label, "params": pairs}
        return items

    def _find_menu_entry(self, id_candidates=(), label_candidates=()):
        menu = self.discover_menu()
        for cid in id_candidates:
            if cid in menu:
                return menu[cid]
            # Suffix match in case university adds a container prefix
            for k, entry in menu.items():
                if k.endswith(":" + cid) or k.endswith(cid):
                    return entry
        for lbl in label_candidates:
            lbl_low = lbl.lower()
            for entry in menu.values():
                if lbl_low in entry["label"].lower():
                    return entry
        return None

    def open_menu_page(self, id_candidates=(), label_candidates=()):
        """Open a sidebar page from homeIndex, returning (available, url, html)."""
        entry = self._find_menu_entry(id_candidates, label_candidates)
        if not entry:
            return False, None, None

        def _do():
            url, body = self._raw_post_jsf(
                "menuForm",
                entry["params"],
                source_url=self._home_url,
                source_html=self._home_html,
            )
            if self._is_login_page(url, body):
                raise EduGateTransientError("Session expired while opening menu page")
            return True, url, body

        return self._run_with_recovery(_do)

    def fetch_home(self):
        if not self.logged_in:
            self.login()
        return self._home_url, self._home_html

    def fetch_timetable(self):
        avail, _, body = self.open_menu_page(
            id_candidates=("menuForm:stdRegisteredCourses2",),
            label_candidates=("attempted courses", "student schedule", "استلام الجدول"),
        )
        if not avail:
            return {"available": False, "semester": "", "advisor": "", "total_credit_hours": None, "remaining_hours": None, "courses": []}
        return parse_timetable(body)

    def fetch_final_exams(self):
        avail, _, body = self.open_menu_page(
            id_candidates=("menuForm:stdFinalExams",),
            label_candidates=("final exams", "الإختبارات النهائية", "الاختبارات النهائية"),
        )
        if not avail:
            return {"available": False, "semester": "", "exams": []}
        return parse_final_exams(body)

    def fetch_courses_results(self, term_code=None):
        avail, url, body = self.open_menu_page(
            id_candidates=("menuForm:stdCoursesResults2",),
            label_candidates=("courses results", "نتائج المقررات"),
        )
        if not avail:
            return {
                "available": False,
                "semester": "",
                "term_code": "",
                "available_terms": [],
                "notice": "",
                "courses": [],
            }
        parsed = parse_courses_results(body)
        if term_code and term_code != parsed.get("term_code") and parsed.get("term_select_name"):
            sel_name = parsed["term_select_name"]
            form_id = sel_name.split(":", 1)[0] if ":" in sel_name else "form1"
            _, body2 = self._raw_post_jsf(form_id, {sel_name: str(term_code)}, source_url=url, source_html=body)
            if not self._is_login_page(self.last_url, body2):
                parsed = parse_courses_results(body2)
        return parsed

    def fetch_transcript(self):
        avail, _, body = self.open_menu_page(
            id_candidates=("menuForm:stdTranscriptAll",),
            label_candidates=("transcript", "السجل الأكاديمي"),
        )
        if not avail:
            return {"available": False, "general_status": "", "terms_count": 0, "latest_term": None, "terms": []}
        return parse_transcript(body)

    def fetch_drop_add_page(self):
        avail, url, body = self.open_menu_page(
            id_candidates=("menuForm:stdOnlineRegistration2",),
            label_candidates=("drop-add courses", "الحذف والإضافة"),
        )
        return parse_drop_add_page(url, body, menu_available=avail)

    def fetch_academic_calendar(self, degree=None):
        """Fetch EduGate's structured guest Academic Calendar page for the target degree."""
        def _do():
            # EduGate blocks /ui/guest/* with 'Access Denied' when called with a logged-in student cookie.
            # Use an isolated guest client whenever this client is logged in.
            guest = EduGateClient(
                self.base_url, "", "", lang=self.lang, timeout=self.timeout, retries=1
            ) if self.logged_in else self

            if not guest.prefix:
                init_url, init_body = guest._raw_get("/")
                guest._detect_prefix(init_url, init_body)
            if guest.lang == "en":
                init_path = f"{guest.prefix}/init" if guest.prefix else "/"
                _, h0 = guest._raw_get(init_path)
                m_eng = re.search(
                    r"jsfcljs\(document\.getElementById\('([^']+)'\),\s*\{'([^']+)':'([^']+)'\}[^>]*>\s*English\s*<",
                    h0,
                    re.I,
                )
                if m_eng:
                    guest._raw_post_jsf(m_eng.group(1), {m_eng.group(2): m_eng.group(3)})

            cal_path = f"{guest.prefix}/ui/guest/academic_calendar/index/academicCalendarIndex.faces"
            cal_url, cal_html = guest._raw_get(cal_path)
            parsed = parse_academic_calendar(cal_html)

            target_deg = (degree or "").strip()
            if target_deg and parsed.get("degree_select_name"):
                opts = parsed.get("degree_options", [])
                match_val = None
                for o in opts:
                    if target_deg.lower() == o["label"].lower() or target_deg.lower() in o["label"].lower():
                        match_val = o["value"]
                        break
                if match_val and parsed.get("degree", "").lower() != target_deg.lower():
                    sel_name = parsed["degree_select_name"]
                    form_id = sel_name.split(":", 1)[0] if ":" in sel_name else "j_id_id53"
                    params = {sel_name: match_val}
                    if parsed.get("term_select_name") and parsed.get("term_code"):
                        params[parsed["term_select_name"]] = parsed["term_code"]
                    _, cal_html2 = guest._raw_post_jsf(form_id, params, source_url=cal_url, source_html=cal_html)
                    parsed = parse_academic_calendar(cal_html2)
            return parsed

        last_err = None
        for attempt in range(self.retries):
            try:
                return _do()
            except EduGateTransientError as e:
                last_err = e
                if attempt < self.retries - 1:
                    time.sleep(min(6, 1.5 * (2 ** attempt)))
        raise last_err or EduGateTransientError("Failed to fetch Academic Calendar")

    def fetch_announcements(self):
        """Fetch EduGate home announcements & attachment URLs (including calendar images)."""
        _, home_html = self.fetch_home()
        rows = parse_home_announcement_rows(home_html)
        if not rows:
            return {"available": False, "items": []}

        items = []
        seen_ids = set()
        for row in rows:
            trigger = row.get("trigger")
            if not trigger:
                continue
            try:
                _, detail_html = self._raw_post_jsf(
                    "myForm",
                    trigger,
                    source_url=self._home_url,
                    source_html=self._home_html,
                )
                detail = parse_announcement_detail_html(
                    detail_html,
                    base_url=self.base_url,
                    fallback_title=row.get("title", ""),
                )
                if detail and detail["id"] not in seen_ids:
                    seen_ids.add(detail["id"])
                    items.append(detail)
            except EduGateTransientError:
                continue

        return {"available": bool(items), "items": items}


# ---------------------------------------------------------------------------
# Snapshot Builder & Diff / Notification Engine
# ---------------------------------------------------------------------------

def _extract_gpa_summary(transcript_data):
    latest = (transcript_data or {}).get("latest_term") or {}
    sem_sum = latest.get("semester_summary") or {}
    cum_sum = latest.get("cumulative_summary") or {}
    return {
        "term_code": latest.get("term_code"),
        "term_name": latest.get("term_name"),
        "semester": sem_sum.get("gpa"),
        "cumulative": cum_sum.get("gpa"),
    }


def build_snapshot(client, degree_override=None, include_all_transcript_terms=False):
    """Fetch all EduGate sections into the normalized, web-friendly schema."""
    _, home_html = client.fetch_home()
    profile = parse_student_profile(home_html)
    timetable = client.fetch_timetable()
    final_exams = client.fetch_final_exams()
    courses_results = client.fetch_courses_results()
    transcript = client.fetch_transcript()
    drop_add_page = client.fetch_drop_add_page()
    announcements = client.fetch_announcements()

    # Determine degree for calendar (explicit env/arg -> profile/exam inference)
    inferred_degree = degree_override or EDUGATE_DEGREE or profile.get("degree")
    if not inferred_degree and final_exams.get("exams"):
        campuses = " ".join(ex.get("campus", "") for ex in final_exams["exams"]).lower()
        if "postgraduate" in campuses or "master" in campuses:
            inferred_degree = "Master's"
    if not inferred_degree and timetable.get("courses"):
        codes = " ".join(c.get("course_code", "") for c in timetable["courses"])
        if re.search(r"\b6\d{2}\b", codes):
            inferred_degree = "Master's"

    academic_calendar = client.fetch_academic_calendar(degree=inferred_degree)

    # Clean internal select metadata from public JSON schema
    cal_public = {
        "available": academic_calendar.get("available", False),
        "note": academic_calendar.get("note", ""),
        "degree": academic_calendar.get("degree", ""),
        "semester": academic_calendar.get("semester", ""),
        "term_code": academic_calendar.get("term_code", ""),
        "add_drop_events": academic_calendar.get("add_drop_events", []),
        "all_events": academic_calendar.get("all_events", []),
    }

    gpa_info = _extract_gpa_summary(transcript)
    final_grades_public = {
        "available": courses_results.get("available", False),
        "semester": courses_results.get("semester", ""),
        "term_code": courses_results.get("term_code", ""),
        "available_terms": courses_results.get("available_terms", []),
        "notice": courses_results.get("notice", ""),
        "courses": courses_results.get("courses", []),
        "gpa": gpa_info,
    }

    transcript_public = {
        "available": transcript.get("available", False),
        "general_status": transcript.get("general_status", ""),
        "terms_count": transcript.get("terms_count", 0),
        "latest_term": transcript.get("latest_term"),
    }
    if include_all_transcript_terms:
        transcript_public["terms"] = transcript.get("terms", [])

    return {
        "schema_version": SCHEMA_VERSION,
        "portal_url": client.base_url,
        "lang": client.lang,
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "profile": profile,
        "timetable": timetable,
        "final_exams": final_exams,
        "final_grades": final_grades_public,
        "transcript": transcript_public,
        "academic_calendar": cal_public,
        "drop_add_page": drop_add_page,
        "announcements": announcements,
    }


def _course_key(item):
    return f"{item.get('course_code', '')}::{item.get('section', '')}".strip(":")


def diff_edugate_states(prev_state, curr_state):
    """
    Compare previous and current EduGate snapshots and return alert dicts.
    Returns [] on initial seed (when prev_state is empty).
    Never emits false removal alerts when a portal section becomes temporarily unavailable.
    """
    if not prev_state:
        return []

    alerts = []

    # 1. Final Grades & GPA changes
    prev_fg = prev_state.get("final_grades") or {}
    curr_fg = curr_state.get("final_grades") or {}
    if curr_fg.get("available") and prev_fg.get("available"):
        prev_map = {c.get("course_code", ""): c for c in prev_fg.get("courses", [])}
        grade_changes = []
        for c in curr_fg.get("courses", []):
            code = c.get("course_code", "")
            old = prev_map.get(code, {})
            new_gr, old_gr = c.get("grade"), old.get("grade")
            new_mk, old_mk = c.get("mark"), old.get("mark")
            if (new_gr is not None and new_gr != old_gr) or (new_mk is not None and new_mk != old_mk):
                grade_changes.append({
                    "course_code": code,
                    "course_name": c.get("course_name", ""),
                    "old_grade": old_gr,
                    "new_grade": new_gr,
                    "old_mark": old_mk,
                    "new_mark": new_mk,
                })
        if grade_changes:
            alerts.append({"type": "final_grades", "changes": grade_changes})

    prev_gpa = (prev_fg.get("gpa") or {})
    curr_gpa = (curr_fg.get("gpa") or {})
    if curr_gpa and (
        (curr_gpa.get("semester") is not None and curr_gpa.get("semester") != prev_gpa.get("semester"))
        or (curr_gpa.get("cumulative") is not None and curr_gpa.get("cumulative") != prev_gpa.get("cumulative"))
    ):
        if prev_gpa.get("semester") is not None or prev_gpa.get("cumulative") is not None or curr_gpa.get("semester") is not None:
            alerts.append({"type": "gpa_updated", "old": prev_gpa, "new": curr_gpa})

    # 2. Final Exam Schedule changes
    prev_ex = prev_state.get("final_exams") or {}
    curr_ex = curr_state.get("final_exams") or {}
    if curr_ex.get("available"):
        if not prev_ex.get("available") and curr_ex.get("exams"):
            alerts.append({"type": "final_exams_published", "exams": curr_ex["exams"]})
        elif prev_ex.get("available"):
            prev_ex_map = {_course_key(e): e for e in prev_ex.get("exams", [])}
            curr_ex_map = {_course_key(e): e for e in curr_ex.get("exams", [])}
            ex_changes = []
            for k, ex in curr_ex_map.items():
                if k not in prev_ex_map:
                    ex_changes.append({"action": "added", "exam": ex})
                else:
                    old_ex = prev_ex_map[k]
                    sig_fields = ("exam_date_raw", "exam_day", "session", "time_raw", "campus")
                    if any(ex.get(f) != old_ex.get(f) for f in sig_fields):
                        ex_changes.append({"action": "updated", "old": old_ex, "exam": ex})
            for k, old_ex in prev_ex_map.items():
                if k not in curr_ex_map:
                    ex_changes.append({"action": "removed", "exam": old_ex})
            if ex_changes:
                alerts.append({"type": "final_exams_changed", "changes": ex_changes})

    # 3. Timetable changes
    prev_tt = prev_state.get("timetable") or {}
    curr_tt = curr_state.get("timetable") or {}
    if curr_tt.get("available") and prev_tt.get("available"):
        prev_tt_map = {_course_key(c): c for c in prev_tt.get("courses", [])}
        curr_tt_map = {_course_key(c): c for c in curr_tt.get("courses", [])}
        tt_changes = []
        for k, c in curr_tt_map.items():
            if k not in prev_tt_map:
                tt_changes.append({"action": "added", "course": c})
            else:
                old_c = prev_tt_map[k]
                if (c.get("slots") != old_c.get("slots")) or (c.get("instructor") != old_c.get("instructor")):
                    tt_changes.append({"action": "updated", "old": old_c, "course": c})
        for k, old_c in prev_tt_map.items():
            if k not in curr_tt_map:
                tt_changes.append({"action": "dropped", "course": old_c})
        if tt_changes:
            alerts.append({"type": "timetable_changed", "changes": tt_changes})

    # 4. Live Drop-Add Page Watcher (alerts whenever the page or menu changes!)
    prev_da = prev_state.get("drop_add_page") or {}
    curr_da = curr_state.get("drop_add_page") or {}
    if prev_da and curr_da:
        da_changed = (
            prev_da.get("menu_available") != curr_da.get("menu_available")
            or prev_da.get("is_open") != curr_da.get("is_open")
            or prev_da.get("page_path") != curr_da.get("page_path")
            or prev_da.get("content_hash") != curr_da.get("content_hash")
        )
        if da_changed:
            alerts.append({"type": "drop_add_page_changed", "old": prev_da, "new": curr_da})

    # 5. Academic Calendar Add/Drop Window transitions
    prev_cal = prev_state.get("academic_calendar") or {}
    curr_cal = curr_state.get("academic_calendar") or {}
    if curr_cal.get("available") and prev_cal.get("available"):
        prev_ev_map = {ev.get("event", ""): ev for ev in prev_cal.get("add_drop_events", [])}
        cal_changes = []
        for ev in curr_cal.get("add_drop_events", []):
            name = ev.get("event", "")
            old_ev = prev_ev_map.get(name)
            if not old_ev:
                if ev.get("status") == "active":
                    cal_changes.append({"action": "active", "event": ev})
            else:
                if ev.get("status") == "active" and old_ev.get("status") != "active":
                    cal_changes.append({"action": "opened", "event": ev})
                elif (ev.get("start_date") != old_ev.get("start_date")) or (ev.get("end_date") != old_ev.get("end_date")):
                    cal_changes.append({"action": "dates_changed", "old": old_ev, "event": ev})
        if cal_changes:
            alerts.append({"type": "academic_calendar_add_drop", "changes": cal_changes})

    # 6. EduGate Portal Announcements
    prev_ann = prev_state.get("announcements") or {}
    curr_ann = curr_state.get("announcements") or {}
    if curr_ann.get("available"):
        seen_ann_ids = {it.get("id") for it in prev_ann.get("items", [])}
        new_anns = [it for it in curr_ann.get("items", []) if it.get("id") not in seen_ann_ids]
        if new_anns:
            alerts.append({"type": "announcements", "items": new_anns})

    return alerts


# ---------------------------------------------------------------------------
# Human-Readable Formatters
# ---------------------------------------------------------------------------

def format_alerts_text(alerts):
    if not alerts:
        return ""
    blocks = []
    for al in alerts:
        t = al.get("type")
        if t == "final_grades":
            lines = ["[EduGate Final Grade] **Final Grade Posted / Updated**"]
            for ch in al["changes"]:
                mk = f" ({ch['new_mark']})" if ch.get("new_mark") is not None else ""
                lines.append(f"• **{ch['course_code']} — {ch['course_name']}**: **{ch['new_grade'] or '—'}**{mk}")
            blocks.append("\n".join(lines))
        elif t == "gpa_updated":
            nw = al["new"]
            lines = ["[EduGate GPA] **GPA Updated**"]
            if nw.get("term_name"):
                lines.append(f"• Term: {nw['term_name']}")
            if nw.get("semester") is not None:
                lines.append(f"• Semester GPA: **{nw['semester']}**")
            if nw.get("cumulative") is not None:
                lines.append(f"• Cumulative GPA: **{nw['cumulative']}**")
            blocks.append("\n".join(lines))
        elif t == "final_exams_published":
            lines = ["[EduGate Exams] **Final Exam Schedule Published**"]
            for ex in al["exams"]:
                lines.append(
                    f"• **{ex['course_code']} — {ex['course_name']}**: "
                    f"{ex.get('exam_day', '')} {ex.get('exam_date_raw', '')} | {ex.get('time_raw', '')} ({ex.get('campus', '')})"
                )
            blocks.append("\n".join(lines))
        elif t == "final_exams_changed":
            lines = ["[EduGate Exams] **Final Exam Schedule Updated**"]
            for ch in al["changes"]:
                ex = ch["exam"]
                lines.append(
                    f"• [{ch['action'].upper()}] **{ex['course_code']} — {ex['course_name']}**: "
                    f"{ex.get('exam_day', '')} {ex.get('exam_date_raw', '')} | {ex.get('time_raw', '')} ({ex.get('campus', '')})"
                )
            blocks.append("\n".join(lines))
        elif t == "timetable_changed":
            lines = ["[EduGate Timetable] **Course Timetable Changed**"]
            for ch in al["changes"]:
                c = ch["course"]
                slots_str = "; ".join(
                    f"{'/'.join(s.get('days', []))} {s.get('time_raw', '')} (Room {s.get('room', '')})".strip()
                    for s in c.get("slots", [])
                )
                lines.append(f"• [{ch['action'].upper()}] **{c['course_code']} — {c['course_name']}**: {slots_str or 'No slots'}")
            blocks.append("\n".join(lines))
        elif t == "drop_add_page_changed":
            nw = al["new"]
            status_lbl = "OPEN" if nw.get("is_open") else ("CLOSED" if nw.get("menu_available") else "UNAVAILABLE")
            lines = [f"[EduGate Add/Drop] **Drop-Add Courses Page Changed ({status_lbl})**"]
            lines.append(f"• Path: `{nw.get('page_path', '')}`")
            if nw.get("messages"):
                lines.append(f"• Portal Notice: {' | '.join(nw['messages'])}")
            blocks.append("\n".join(lines))
        elif t == "academic_calendar_add_drop":
            lines = ["[EduGate Calendar] **Add/Drop Calendar Window Update**"]
            for ch in al["changes"]:
                ev = ch["event"]
                lines.append(f"• **{ev['event']}** [{ev['status']}]: {ev['start_date']} -> {ev['end_date']}")
            blocks.append("\n".join(lines))
        elif t == "announcements":
            lines = ["[EduGate Announcement] **New EduGate Portal Announcement**"]
            for it in al["items"]:
                lines.append(f"• **{it.get('title', 'Announcement')}**")
                if it.get("body") and it["body"] != it.get("title"):
                    lines.append(f"  {it['body'][:300]}")
                for lnk in it.get("links", []):
                    lines.append(f"  Link: {lnk}")
                for img in it.get("images", []):
                    lines.append(f"  Image: {img}")
            blocks.append("\n".join(lines))
    return "\n\n---\n\n".join(blocks).strip()


def format_timetable_text(tt):
    if not tt or not tt.get("available"):
        return "[EduGate Timetable] Timetable page is currently unavailable on EduGate."
    lines = [f"[EduGate Timetable] **{tt.get('semester') or 'Current Semester'}**\n"]
    courses = tt.get("courses") or []
    if not courses:
        lines.append("No registered courses found.")
    for c in courses:
        sec = f" (Sec {c['section']})" if c.get("section") else ""
        cr = f" [{c['credit_hours']} cr]" if c.get("credit_hours") is not None else ""
        lines.append(f"• **{c['course_code']} — {c['course_name']}**{sec}{cr}")
        if c.get("instructor"):
            lines.append(f"  Instructor: {c['instructor']}")
        for s in c.get("slots", []):
            days = ", ".join(s.get("days", [])) or s.get("days_raw", "")
            room = f" | Room: {s['room']}" if s.get("room") else ""
            lines.append(f"  Time: {days} {s.get('time_raw', '')}{room}")
    if tt.get("total_credit_hours") is not None:
        lines.append(f"\nTotal Credit Hours: {tt['total_credit_hours']} | Remaining: {tt.get('remaining_hours', '—')}")
    return "\n".join(lines).strip()


def format_exams_text(ex_data):
    if not ex_data or not ex_data.get("available"):
        return "[EduGate Final Exams] Final Exams schedule is currently unavailable on EduGate."
    lines = [f"[EduGate Final Exams] **{ex_data.get('semester') or 'Current Semester'}**\n"]
    exams = ex_data.get("exams") or []
    if not exams:
        lines.append("No final exams scheduled yet.")
    for ex in exams:
        lines.append(
            f"• **{ex['course_code']} — {ex['course_name']}** (Sec {ex.get('section', '—')})\n"
            f"  {ex.get('exam_day', '')} {ex.get('exam_date_raw', '')} | {ex.get('time_raw', '')} | {ex.get('campus', '')}"
        )
    return "\n".join(lines).strip()


def format_final_grades_text(fg_data):
    if not fg_data or not fg_data.get("available"):
        return "[EduGate Final Grades] Courses Results page is currently unavailable on EduGate."
    lines = [f"[EduGate Final Grades] **{fg_data.get('semester') or 'Current Semester'}**\n"]
    if fg_data.get("notice"):
        lines.append(f"Notice: {fg_data['notice']}\n")
    courses = fg_data.get("courses") or []
    if not courses:
        lines.append("No courses listed for this term.")
    for c in courses:
        gr = c.get("grade") or "Pending"
        mk = f" ({c['mark']})" if c.get("mark") is not None else ""
        lines.append(f"• **{c['course_code']} — {c['course_name']}**: **{gr}**{mk}")
    gpa = fg_data.get("gpa") or {}
    if gpa.get("semester") is not None or gpa.get("cumulative") is not None:
        lines.append(
            f"\nGPA ({gpa.get('term_name') or 'Latest'}): "
            f"Semester **{gpa.get('semester', '—')}** | Cumulative **{gpa.get('cumulative', '—')}**"
        )
    return "\n".join(lines).strip()


def format_transcript_text(tr_data, all_terms=False, term_filter=None):
    if not tr_data or not tr_data.get("available"):
        return "[EduGate Transcript] Academic Transcript is currently unavailable on EduGate."
    terms = tr_data.get("terms") or []
    if term_filter:
        tf = str(term_filter).strip().lower()
        terms = [t for t in terms if tf == t.get("term_code", "").lower() or tf in t.get("term_name", "").lower()]
    elif not all_terms and terms:
        terms = [terms[0]]

    lines = [f"[EduGate Transcript] Status: **{tr_data.get('general_status') or 'Active'}**\n"]
    if not terms:
        lines.append("No matching transcript terms found.")
        return "\n".join(lines).strip()

    for t in terms:
        lines.append(f"### {t['term_name']} ({t['term_code']}) — {t.get('major', '')}")
        for c in t.get("courses", []):
            mk = f" ({c['mark']})" if c.get("mark") is not None else ""
            lines.append(f"  • {c['course_code']} — {c['course_name']} [{c.get('credit_hours', '—')} cr]: **{c.get('grade') or '—'}**{mk}")
        sem = t.get("semester_summary") or {}
        cum = t.get("cumulative_summary") or {}
        if sem or cum:
            lines.append(
                f"  Semester GPA: **{sem.get('gpa', '—')}** | Cumulative GPA: **{cum.get('gpa', '—')}** "
                f"(Passed: {cum.get('passed_hours', '—')} hrs)"
            )
        lines.append("")
    return "\n".join(lines).strip()


def format_calendar_text(cal_data, drop_add_page=None, add_drop_only=False):
    lines = ["[EduGate Calendar & Add/Drop]"]
    if drop_add_page is not None:
        da_state = (
            "OPEN"
            if drop_add_page.get("is_open")
            else ("CLOSED" if drop_add_page.get("menu_available") else "NOT IN MENU")
        )
        lines.append(f"Drop-Add Portal Status: **{da_state}** (`{drop_add_page.get('page_path', '')}`)")
        if drop_add_page.get("messages"):
            lines.append(f"Portal Notice: {' | '.join(drop_add_page['messages'])}")
        lines.append("")

    if not cal_data or not cal_data.get("available"):
        lines.append("Academic calendar data is unavailable.")
        return "\n".join(lines).strip()

    lines.append(f"Term: **{cal_data.get('semester', '')}** | Degree: **{cal_data.get('degree', '')}**")
    if cal_data.get("note"):
        lines.append(f"Note: {cal_data['note']}")
    lines.append("")

    events = cal_data.get("add_drop_events") if add_drop_only else cal_data.get("all_events")
    for ev in events or []:
        lines.append(
            f"• **{ev['event']}** [{ev['status'].upper()}]: "
            f"{ev['start_date']} ({ev['start_date_hijri']}) -> {ev['end_date']} ({ev['end_date_hijri']})"
        )
    return "\n".join(lines).strip()


def format_announcements_text(ann_data):
    if not ann_data or not ann_data.get("available") or not ann_data.get("items"):
        return "[EduGate Announcements] No portal announcements posted for this account."
    lines = ["[EduGate Announcements]\n"]
    for it in ann_data["items"]:
        lines.append(f"• **{it.get('title', 'Announcement')}**")
        if it.get("body") and it["body"] != it.get("title"):
            lines.append(f"  {it['body']}")
        for lnk in it.get("links", []):
            lines.append(f"  Link: {lnk}")
        for img in it.get("images", []):
            lines.append(f"  Image: {img}")
        lines.append("")
    return "\n".join(lines).strip()


# ---------------------------------------------------------------------------
# Public Check Entrypoint & CLI
# ---------------------------------------------------------------------------

def run_edugate_check(manual=False):
    """Run a full EduGate sync, diff against cached state, save atomically, and notify."""
    init_config()
    if not is_configured():
        raise RuntimeError(
            "EduGate credentials are not configured. Set EDUGATE_URL, EDUGATE_USER_ID, "
            "and EDUGATE_PASSWORD in .env or environment."
        )

    prev_state = load_state()
    client = EduGateClient(
        EDUGATE_URL,
        EDUGATE_USER_ID,
        EDUGATE_PASSWORD,
        lang=EDUGATE_LANG,
        timeout=EDUGATE_TIMEOUT,
        retries=EDUGATE_RETRIES,
    )
    client.login()
    curr_state = build_snapshot(client)
    alerts = diff_edugate_states(prev_state, curr_state)
    save_state(curr_state)
    return curr_state, alerts


def _make_client():
    init_config()
    if not is_configured():
        raise RuntimeError(
            "EduGate credentials are not configured. Set EDUGATE_URL, EDUGATE_USER_ID, "
            "and EDUGATE_PASSWORD in .env or environment."
        )
    client = EduGateClient(
        EDUGATE_URL,
        EDUGATE_USER_ID,
        EDUGATE_PASSWORD,
        lang=EDUGATE_LANG,
        timeout=EDUGATE_TIMEOUT,
        retries=EDUGATE_RETRIES,
    )
    client.login()
    return client


def main(argv=None):
    parser = argparse.ArgumentParser(description="EduGate Academic Portal Sentinel & Query CLI")
    parser.add_argument("--manual", "-m", action="store_true", help="Print status even when no changes are found.")
    parser.add_argument("--timetable", action="store_true", help="Fetch and display current course timetable.")
    parser.add_argument("--exams", action="store_true", help="Fetch and display final exam schedule.")
    parser.add_argument("--grades", "--final-grades", action="store_true", help="Fetch and display final course results.")
    parser.add_argument("--transcript", action="store_true", help="Fetch and display academic transcript & GPA.")
    parser.add_argument("--add-drop", "--calendar", action="store_true", help="Fetch academic calendar & Drop-Add page status.")
    parser.add_argument("--add-drop-only", action="store_true", help="Filter calendar view to Add/Drop & Registration events.")
    parser.add_argument("--announcements", action="store_true", help="Fetch EduGate portal announcements.")
    parser.add_argument("--all-terms", action="store_true", help="Include all historical terms in transcript output.")
    parser.add_argument("--term", default=None, help="Filter courses results / transcript by term code or name.")
    parser.add_argument("--cached", action="store_true", help="Read from local edugate_state.json cache instead of network.")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON output.")
    parser.add_argument("--notify", "-n", action="store_true", help="Dispatch notification via Hermes / OS toast.")
    args = parser.parse_args(argv)

    init_config()

    # Targeted query modes
    if args.timetable:
        data = (load_state().get("timetable") if args.cached else _make_client().fetch_timetable()) or {}
        out = json.dumps(data, indent=2, ensure_ascii=False) if args.json else format_timetable_text(data)
        print(out)
        if args.notify and not args.json:
            _send_notification(out, title="EduGate Timetable")
        return 0

    if args.exams:
        data = (load_state().get("final_exams") if args.cached else _make_client().fetch_final_exams()) or {}
        out = json.dumps(data, indent=2, ensure_ascii=False) if args.json else format_exams_text(data)
        print(out)
        if args.notify and not args.json:
            _send_notification(out, title="EduGate Final Exams")
        return 0

    if args.grades:
        if args.cached:
            data = load_state().get("final_grades") or {}
        elif args.all_terms:
            client = _make_client()
            tr = client.fetch_transcript()
            fg = client.fetch_courses_results()
            fg["transcript_terms"] = tr.get("terms", [])
            data = fg
        else:
            client = _make_client()
            data = client.fetch_courses_results(term_code=args.term)
            tr = client.fetch_transcript()
            data["gpa"] = _extract_gpa_summary(tr)
        out = json.dumps(data, indent=2, ensure_ascii=False) if args.json else format_final_grades_text(data)
        print(out)
        if args.notify and not args.json:
            _send_notification(out, title="EduGate Final Grades")
        return 0

    if args.transcript:
        data = (load_state().get("transcript") if args.cached else _make_client().fetch_transcript()) or {}
        if not args.all_terms and not args.term and isinstance(data, dict) and "terms" in data and not args.json:
            pass
        if args.json:
            if args.term and "terms" in data:
                tf = str(args.term).strip().lower()
                filtered = [t for t in data["terms"] if tf == t.get("term_code", "").lower() or tf in t.get("term_name", "").lower()]
                data = dict(data, terms=filtered)
            elif not args.all_terms and "terms" in data:
                data = dict(data, terms=data["terms"][:1])
            print(json.dumps(data, indent=2, ensure_ascii=False))
        else:
            out = format_transcript_text(data, all_terms=args.all_terms, term_filter=args.term)
            print(out)
            if args.notify:
                _send_notification(out, title="EduGate Transcript")
        return 0

    if args.add_drop or args.add_drop_only:
        if args.cached:
            st = load_state()
            cal = st.get("academic_calendar") or {}
            da = st.get("drop_add_page") or {}
        else:
            client = _make_client()
            _, home_html = client.fetch_home()
            prof = parse_student_profile(home_html)
            da = client.fetch_drop_add_page()
            cal = client.fetch_academic_calendar(degree=EDUGATE_DEGREE or prof.get("degree"))
            cal.pop("degree_select_name", None)
            cal.pop("degree_options", None)
            cal.pop("term_select_name", None)
        if args.json:
            payload = {"academic_calendar": cal, "drop_add_page": da}
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            out = format_calendar_text(cal, drop_add_page=da, add_drop_only=args.add_drop_only)
            print(out)
            if args.notify:
                _send_notification(out, title="EduGate Add/Drop & Calendar")
        return 0

    if args.announcements:
        data = (load_state().get("announcements") if args.cached else _make_client().fetch_announcements()) or {}
        out = json.dumps(data, indent=2, ensure_ascii=False) if args.json else format_announcements_text(data)
        print(out)
        if args.notify and not args.json:
            _send_notification(out, title="EduGate Announcements")
        return 0

    # Default: full sentinel check (for 4-hour cron or manual check)
    curr_state, alerts = run_edugate_check(manual=args.manual)
    if args.json:
        print(json.dumps({"state": curr_state, "alerts": alerts}, indent=2, ensure_ascii=False))
        return 0

    text = format_alerts_text(alerts)
    if text:
        print(text)
        _send_notification(text, title="EduGate Sentinel")
    elif args.manual:
        print("[Status] **EduGate Sentinel Check Completed**\nAll EduGate records are up to date. No new grades, exam changes, timetable changes, or Add/Drop updates detected.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        sys.exit(1)
