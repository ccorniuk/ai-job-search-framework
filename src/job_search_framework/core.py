"""Core deterministic operations for ai-job-search-framework (zero third-party dependencies)."""

from __future__ import annotations

import csv
import io
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import MAX_EMAX, MIN_EMIN, Decimal, localcontext
from importlib import resources
from pathlib import Path

REQUIRED_TRACKER_COLUMNS: tuple[str, ...] = (
    "company",
    "title",
    "track",
    "status",
    "fit_verdict",
    "date_discovered",
    "date_evaluated",
    "date_applied",
    "date_interview_scheduled",
    "next_follow_up_date",
    "url",
    "notes",
)

TRACKER_DATE_COLUMNS: tuple[str, ...] = (
    "date_discovered",
    "date_evaluated",
    "date_applied",
    "date_interview_scheduled",
    "next_follow_up_date",
)

TEMPLATE_FILES: tuple[str, ...] = (
    "experience-library.md",
    "scoring-rubric.md",
    "discovery-queue.md",
    "discovery-overflow.md",
    "company-watchlist.md",
    "tracker.csv",
)

_PLACEHOLDER_RE = re.compile(r"\{\{[A-Z0-9_ ,./-]+\}\}")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_QUEUE_ENTRY_HEAD_RE = re.compile(r"^###\s+(.+?)\s*$")
_SECTION_BOUNDARY_RE = re.compile(r"^#{1,2}\s+")
_DATE_FOUND_RE = re.compile(r"^\s*-\s*\*\*Date Found:\*\*\s*(\d{4}-\d{2}-\d{2})", re.IGNORECASE)
_URL_LINE_RE = re.compile(r"^\s*-\s*\*\*URL:\*\*\s*(.+)$", re.IGNORECASE)
_MD_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
_AUTOLINK_RE = re.compile(r"<(https?://[^>\s]+)>", re.IGNORECASE)

_H2_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$")
_H3_PLUS_HEADING_RE = re.compile(r"^#{3,6}\s+(.+?)\s*$")
_ROLE_ENTRY_HEAD_RE = re.compile(r"^#{3,4}\s+(?:Entry\s*)?#(\d+)\b\s*(.*)$", re.IGNORECASE)
_ROLE_METADATA_RE = re.compile(
    r"^\s*\*\*(?:Company|Title|Dates|Location|Achievements|Role):\*\*",
    re.IGNORECASE,
)
_ACHIEVEMENT_START_RE = re.compile(
    r"^\s*(?:"
    r"[-*+]\s*\*\*(?:Entry\s*)?#(\d+)[:.]?\*\*\s*[:.\-\u2013\u2014]?\s*(.*)"
    r"|[-*+]\s*(?:Entry\s*)?#(\d+)\b\s*[:.\-\u2013\u2014]?\s*(.*)"
    r"|\*\*(?:Entry\s*)?#(\d+)[:.]?\*\*\s*[:.\-\u2013\u2014]?\s*(.*)"
    r"|#(\d+)\b\s*[:.\-\u2013\u2014]\s*(.*)"
    r"|#(\d+)\b\s+(\S.*)"
    r"|(\d+)\.\s+(?!\*\*(?:Company|Title|Dates|Location|Achievements|Role):\*\*)(.*)"
    r")$",
    re.IGNORECASE,
)
_HR_RE = re.compile(r"^\s*(?:---+|\*\*\*+|___+)\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")

_EXCLUDED_LIBRARY_SECTIONS: frozenset[str] = frozenset(
    {
        "validation rules",
        "notes",
        "instructions",
        "contact information",
        "education",
        "certifications",
        "library changelog",
        "changelog",
        "gap coverage roles",
        "professional summary fragments",
        "technical skills",
    }
)

_NON_CITATION_PREFIX_RE = re.compile(
    r"(?:^|[^a-z0-9_])"
    r"(?:pr|pull\s+request|issue|ticket|bug|mr|merge\s+request|rfc|adr|jira|linear|commit|"
    r"ranked|rank|rated|no\.?|num|number|top|"
    r"color|colour|hex|bg|background|fill|stroke|border|accent|tint|shade|palette|css|rgb|"
    r"step|phase|slide|page|row|col|column|line|section|version|fig|figure)"
    r"[\s:=]*$",
    re.IGNORECASE,
)
_RAW_HASH_NUM_RE = re.compile(r"(?<![A-Za-z0-9_/:])#(\d+)(?![A-Za-z0-9_])")
_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
_MD_LINK_URL_RE = re.compile(r"(\[[^\]]*\]\()([^)\s]+)(\))")
_BARE_URL_RE = re.compile(r"(?:https?://|www\.)[^\s)>\]]+", re.IGNORECASE)
_ISO_DATE_INLINE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_NON_CITATION_REF_RE = re.compile(
    r"\b(?:PR|Pull\s+Request|Issue|Ticket|Bug|MR|Merge\s+Request|RFC|ADR|Jira|Linear|Commit)\s*#\d+\b",
    re.IGNORECASE,
)
_ENTRY_KEYWORD_REF_RE = re.compile(r"\b(?:Entries|Entry)\s*#\d+\b", re.IGNORECASE)
_LEADING_MARKER_RE = re.compile(r"^\s*(?:#{1,6}\s+|(?:[-*+]|\d+[.)])\s+)")

_SCALE_MULTIPLIERS: dict[str, Decimal] = {
    "hundred": Decimal(100),
    "k": Decimal(1_000),
    "thousand": Decimal(1_000),
    "m": Decimal(1_000_000),
    "mm": Decimal(1_000_000),
    "mn": Decimal(1_000_000),
    "million": Decimal(1_000_000),
    "b": Decimal(1_000_000_000),
    "bn": Decimal(1_000_000_000),
    "billion": Decimal(1_000_000_000),
    "t": Decimal(1_000_000_000_000),
    "trillion": Decimal(1_000_000_000_000),
}


_HYPHEN_UNIT_DENYLIST = (
    r"sql|shirts?|bars?|cells?|lymphocytes?|rex|resolution|dash|"
    r"long|wide|tall|deep|high|thick|bit|byte|hz|ghz|mhz|watt|volt|"
    r"amp|ohm|fps|rpm|dpi|ppi|nm|cm|mm|km|mg|kg|ms|ns|px"
)


def _scale_group(prefix: str, *, currency: bool = False) -> str:
    if currency:
        return (
            rf"(?P<{prefix}_scale>"
            r"\s*hundred\b(?:\s+(?:thousand|million|billion|trillion)\b)?"
            r"|\s*(?:thousand|million|billion|trillion|mm|mn|bn)\b"
            rf"|[kKmMbBtT](?![A-Za-z0-9_\u00c0-\u024f]|-(?:{_HYPHEN_UNIT_DENYLIST})\b)"
            rf"|[^\S\r\n]+[kKmMbBtT](?![A-Za-z0-9_\u00c0-\u024f]|(?<=[bB])/[cCwW]\b|(?<=[mM])&[aA]\b|-(?:{_HYPHEN_UNIT_DENYLIST})\b)"
            r")"
        )
    return (
        rf"(?P<{prefix}_scale>"
        r"\s*hundred\b(?:\s+(?:thousand|million|billion|trillion)\b)?"
        r"|\s*(?:thousand|million|billion|trillion|(?-i:MM)|mn|bn)\b"
        rf"|[kKmMbBtT](?![A-Za-z0-9_\u00c0-\u024f]|-(?:{_HYPHEN_UNIT_DENYLIST})\b)"
        r")"
    )


_METRIC_RE = re.compile(
    r"(?P<sci>(?<![A-Za-z0-9_\$.])(?<!\d,)(?:"
    r"(?P<sci_curr>\$|usd\s+)(?P<sci_cnum>\d+(?:\.\d+)?)[eE](?P<sci_cexp>[+-]?\d+)(?P<sci_cplus>\+)?"
    r"|(?P<sci_num>\d+(?:\.\d+)?)[eE](?P<sci_exp>[+-]?\d+)(?P<sci_pct>[^\S\r\n]*(?:%|percent\b|pct\b))?(?P<sci_plus>\+)?"
    r")(?![A-Za-z0-9_]|\.\d))"
    r"|(?P<curr>(?<![A-Za-z0-9_])(?:\$|usd\s+)(?P<curr_num>\d+(?:,\d{3})*(?:\.\d+)?)(?!\d|,\d)"
    rf"(?:{_scale_group('curr', currency=True)})?"
    r"(?P<curr_plus>\+)?(?:(?:\s+|-)?(?:dollars?|bucks?|usd)\b)?(?![A-Za-z0-9_]|\.\d))"
    r"|(?P<curr_post>(?<![A-Za-z0-9_\$.])(?<!\d,)(?P<currp_num>\d+(?:,\d{3})*(?:\.\d+)?)(?!\d|,\d)"
    rf"(?:{_scale_group('currp', currency=True)})?"
    r"(?P<currp_plus>\+)?(?:\s+|-)?(?:dollars?|bucks?|usd)\b)"
    r"|(?P<pct>(?<![A-Za-z0-9_\$.])(?<!\d,)(?P<pct_num>(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+))(?!\d|,\d)"
    r"(?:\s*(?:%|percent\b|pct\b))(?P<pct_plus>\+)?)"
    r"|(?P<mult>(?<![A-Za-z0-9_\$.])(?<!\d,)(?P<mult_num>(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+))(?!\d|,\d)"
    r"(?:\s*(?:[xX](?![A-Za-z0-9_])|times\b)|(?:\s+|-)?fold\b)(?P<mult_plus>\+)?)"
    r"|(?P<mag>(?<![A-Za-z0-9_\$.])(?<!\d,)(?P<mag_num>\d+(?:,\d{3})*(?:\.\d+)?)(?!\d|,\d)"
    rf"{_scale_group('mag', currency=False)}"
    r"(?P<mag_plus>\+)?)"
    r"|(?P<num>(?<![A-Za-z0-9_\$.])(?<!\d,)(?P<num_val>\d+(?:,\d{3})*(?:\.\d+)?)(?!\d|,\d)"
    r"(?P<num_plus>\+)?(?![A-Za-z0-9_]|\.\d))",
    re.IGNORECASE | re.ASCII,
)

_YEAR_UNIT_NOUNS_RE = re.compile(
    r"^\s+(?:users|clients|customers|records|rows|endpoints|systems|servers|accounts|"
    r"engineers|teams|employees|leads|deals|orders|requests|tickets|files|skills|"
    r"repos|dollars|bucks|hours|days|weeks|months)\b",
    re.IGNORECASE | re.ASCII,
)

_WORD_TOKEN_RE = re.compile(r"[A-Za-z]+")
_WORD_GAP_RE = re.compile(r"^(?:\s+|-)$")

_WORD_DIGITS: dict[str, int] = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
}
_WORD_ONES: dict[str, int] = {
    **_WORD_DIGITS,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
}
_WORD_TENS: dict[str, int] = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}
_WORD_SCALES: dict[str, Decimal] = {
    "hundred": Decimal(100),
    "thousand": Decimal(1_000),
    "million": Decimal(1_000_000),
    "billion": Decimal(1_000_000_000),
    "trillion": Decimal(1_000_000_000_000),
}
_LARGE_SCALES: frozenset[str] = frozenset({"thousand", "million", "billion", "trillion"})
_CURRENCY_WORDS: frozenset[str] = frozenset({"dollar", "dollars", "buck", "bucks", "usd"})
_PERCENT_WORDS: frozenset[str] = frozenset({"percent", "pct"})
_MULTIPLIER_WORDS: frozenset[str] = frozenset({"times", "fold"})
_MULTIPLIER_VERBS: dict[str, Decimal] = {
    "doubled": Decimal(2),
    "tripled": Decimal(3),
    "quadrupled": Decimal(4),
}
_DOUBLED_IDIOM_PARTICLES: frozenset[str] = frozenset({"down", "back", "up"})
_DOUBLED_OVER_IDIOMS: frozenset[str] = frozenset(
    {"laughing", "in", "with", "crying", "coughing", "vomiting", "gasping", "gagging", "screaming", "pain"}
)
_DOUBLED_AS_ROLES: frozenset[str] = frozenset(
    {
        "lead", "leader", "manager", "director", "vp", "cto", "ceo", "cfo", "coo",
        "engineer", "architect", "analyst", "owner", "chair", "host", "reviewer", "mentor",
        "advisor", "consultant", "editor", "admin", "administrator", "coordinator", "specialist",
        "backup", "fallback", "proxy", "gateway", "cache", "broker", "router",
    }
)
_DOUBLED_AS_ROLE_MODIFIERS: frozenset[str] = frozenset(
    {
        "team", "project", "product", "program", "tech", "technical", "engineering",
        "account", "sales", "ops", "software", "systems", "data", "ux", "ui", "design",
        "scrum", "business", "customer", "support", "security", "cloud", "network",
        "devops", "frontend", "backend", "fullstack", "staff", "senior", "principal",
        "interim", "acting", "deputy", "associate", "assistant", "chief", "vice",
        "solutions", "platform", "revenue", "marketing", "finance", "hr", "it", "qa", "test",
        "lead", "vp",
    }
)
_DOUBLED_AS_TEAM_HEADS: frozenset[str] = frozenset(
    {
        "lead", "leader", "captain", "member", "owner", "manager", "director",
        "architect", "analyst", "engineer", "designer", "master", "specialist",
        "developer", "consultant", "advisor", "coordinator", "administrator", "admin",
        "officer", "scientist", "researcher", "strategist", "editor", "writer",
        "mentor", "reviewer", "host", "chair", "liaison", "representative", "rep", "partner",
        "engineering", "operator",
    }
)
_DOUBLED_AS_ROLE_HEADS: frozenset[str] = _DOUBLED_AS_ROLES | _DOUBLED_AS_TEAM_HEADS
_DOUBLED_AS_ROLE_FOLLOWERS: frozenset[str] = frozenset(
    {
        "", "for", "on", "of", "to", "at", "in", "and", "or", "with", "during", "since",
        "from", "until", "while", "before", "after", "across", "through", "throughout", "when",
    }
)
_FOLD_BASES: dict[str, Decimal] = {
    **{k: Decimal(v) for k, v in _WORD_ONES.items()},
    **{k: Decimal(v) for k, v in _WORD_TENS.items()},
    **_WORD_SCALES,
}


@dataclass
class QueueItem:
    heading: str
    date_found: date | None
    url: str
    is_watchlist: bool
    is_stale: bool


@dataclass
class FollowUpItem:
    company: str
    title: str
    status: str
    due_date: date
    days_overdue: int
    url: str


@dataclass
class CheckResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return len(self.errors) == 0


@dataclass
class UngroundedClaim:
    line_number: int
    cited_ids: list[int]
    metric: str
    line_text: str


@dataclass
class ChangelogAuditResult:
    library_ids: set[int]
    cited_ids: set[int]
    missing_ids: list[int]
    ungrounded_claims: list[UngroundedClaim] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return len(self.missing_ids) == 0 and len(self.ungrounded_claims) == 0 and len(self.cited_ids) > 0


def _parse_iso_date(raw: str) -> date | None:
    s = raw.strip()
    if not s or not _ISO_DATE_RE.fullmatch(s):
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        return None


def _extract_url(raw: str) -> str:
    s = raw.strip()
    md = _MD_LINK_RE.search(s)
    if md:
        return md.group(1).strip()
    auto = _AUTOLINK_RE.search(s)
    if auto:
        return auto.group(1).strip()
    return s


def _read_tracker_text(tracker_path: Path) -> str:
    try:
        return tracker_path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return tracker_path.read_text(encoding="cp1252", errors="replace")


def _default_repo_root() -> Path:
    return Path(__file__).resolve().parent.parent.parent


def _resolve_skills_dir(repo_root: Path | None) -> str:
    if repo_root is not None:
        return str((repo_root / "skills").resolve())
    local_skills = _default_repo_root() / "skills"
    if local_skills.is_dir():
        return str(local_skills.resolve())
    return "https://github.com/ccorniuk/ai-job-search-framework/tree/main/skills"


def init_workspace(
    target_dir: Path,
    *,
    user_name: str,
    tracks: int = 2,
    repo_root: Path | None = None,
    force: bool = False,
) -> list[Path]:
    """Copy templates into `target_dir`, create `applications/`, and configure placeholders."""
    clean_name = user_name.strip()
    if not clean_name:
        raise ValueError("user_name cannot be empty.")

    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / "applications").mkdir(parents=True, exist_ok=True)

    written: list[Path] = []
    skills_dir = _resolve_skills_dir(repo_root)

    if repo_root is not None:
        templates_dir = repo_root / "templates"
        if not templates_dir.is_dir():
            raise FileNotFoundError(f"Templates directory not found at {templates_dir}")

        for fname in TEMPLATE_FILES:
            src = templates_dir / fname
            dest = target_dir / fname
            if src.is_file() and (force or not dest.exists()):
                if fname == "experience-library.md":
                    text = src.read_text(encoding="utf-8").replace("{{USER_NAME}}", clean_name)
                    dest.write_text(text, encoding="utf-8")
                else:
                    dest.write_bytes(src.read_bytes())
                written.append(dest)

        proj_src = repo_root / "PROJECT-INSTRUCTIONS.md"
        proj_dest = target_dir / "PROJECT-INSTRUCTIONS.md"
        if proj_src.is_file() and (force or not proj_dest.exists()):
            text = proj_src.read_text(encoding="utf-8")
            text = text.replace("{{USER_NAME}}", clean_name)
            text = text.replace("{{NUMBER_OF_TRACKS}}", str(tracks))
            text = text.replace("{{WORKING_DIR}}", str(target_dir.resolve()))
            text = text.replace("{{SKILLS_DIR}}", skills_dir)
            proj_dest.write_text(text, encoding="utf-8")
            written.append(proj_dest)
    else:
        pkg_root = resources.files("job_search_framework")
        templates_res = pkg_root.joinpath("templates")
        if not templates_res.is_dir():
            raise FileNotFoundError(f"Bundled templates directory not found in package: {templates_res}")

        for fname in TEMPLATE_FILES:
            src_res = templates_res.joinpath(fname)
            dest = target_dir / fname
            if src_res.is_file() and (force or not dest.exists()):
                if fname == "experience-library.md":
                    text = src_res.read_text(encoding="utf-8").replace("{{USER_NAME}}", clean_name)
                    dest.write_text(text, encoding="utf-8")
                else:
                    dest.write_bytes(src_res.read_bytes())
                written.append(dest)

        proj_res = pkg_root.joinpath("PROJECT-INSTRUCTIONS.md")
        proj_dest = target_dir / "PROJECT-INSTRUCTIONS.md"
        if proj_res.is_file() and (force or not proj_dest.exists()):
            text = proj_res.read_text(encoding="utf-8")
            text = text.replace("{{USER_NAME}}", clean_name)
            text = text.replace("{{NUMBER_OF_TRACKS}}", str(tracks))
            text = text.replace("{{WORKING_DIR}}", str(target_dir.resolve()))
            text = text.replace("{{SKILLS_DIR}}", skills_dir)
            proj_dest.write_text(text, encoding="utf-8")
            written.append(proj_dest)

    return written


def read_tracker_rows(tracker_path: Path) -> list[dict[str, str]]:
    if not tracker_path.is_file():
        return []
    text = _read_tracker_text(tracker_path)
    reader = csv.DictReader(io.StringIO(text, newline=""))
    return [dict(row) for row in reader]


def parse_discovery_queue(queue_path: Path, *, today: date | None = None, ttl_days: int = 7) -> list[QueueItem]:
    if not queue_path.is_file():
        return []
    ref_day = today or date.today()
    items: list[QueueItem] = []

    cur_heading: str | None = None
    cur_date: date | None = None
    cur_url = ""
    cur_watchlist = False

    def _flush() -> None:
        nonlocal cur_heading, cur_date, cur_url, cur_watchlist
        heading = cur_heading
        found_date = cur_date
        url = cur_url
        watchlist = cur_watchlist
        # Always reset state unconditionally so skipped placeholder entries never leak fields
        cur_heading = None
        cur_date = None
        cur_url = ""
        cur_watchlist = False

        if heading is None:
            return
        if "[job title]" in heading.lower():
            return
        stale = bool(found_date is not None and (ref_day - found_date).days > ttl_days)
        items.append(
            QueueItem(
                heading=heading,
                date_found=found_date,
                url=url,
                is_watchlist=watchlist,
                is_stale=stale,
            )
        )

    for line in queue_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if _SECTION_BOUNDARY_RE.match(line):
            _flush()
            continue
        hm = _QUEUE_ENTRY_HEAD_RE.match(line)
        if hm:
            _flush()
            cur_heading = hm.group(1).strip()
            cur_watchlist = "[watchlist]" in cur_heading.lower()
            continue
        if cur_heading is None:
            continue
        dm = _DATE_FOUND_RE.match(line)
        if dm:
            cur_date = _parse_iso_date(dm.group(1))
        um = _URL_LINE_RE.match(line)
        if um:
            cur_url = _extract_url(um.group(1))
        if "[watchlist]" in line.lower():
            cur_watchlist = True

    _flush()
    return items


def find_due_followups(tracker_path: Path, *, today: date | None = None) -> list[FollowUpItem]:
    """Return all tracker rows whose `next_follow_up_date` is today or overdue (excluding closed statuses)."""
    ref_day = today or date.today()
    closed_statuses = {"rejected", "withdrawn", "passed", "pass", "closed", "accepted", "offer_declined"}
    due: list[FollowUpItem] = []

    for row in read_tracker_rows(tracker_path):
        status = (row.get("status") or "").strip().lower()
        if status in closed_statuses:
            continue
        due_d = _parse_iso_date(row.get("next_follow_up_date") or "")
        if due_d is None:
            continue
        delta = (ref_day - due_d).days
        if delta >= 0:
            due.append(
                FollowUpItem(
                    company=(row.get("company") or "").strip(),
                    title=(row.get("title") or "").strip(),
                    status=status or "unknown",
                    due_date=due_d,
                    days_overdue=delta,
                    url=(row.get("url") or "").strip(),
                )
            )
    due.sort(key=lambda x: (-x.days_overdue, x.company.lower()))
    return due


def summarize_pipeline(work_dir: Path, *, today: date | None = None) -> dict[str, object]:
    rows = read_tracker_rows(work_dir / "tracker.csv")
    by_status = Counter(((r.get("status") or "").strip().lower() or "unknown") for r in rows)
    queue = parse_discovery_queue(work_dir / "discovery-queue.md", today=today)
    overflow = parse_discovery_queue(work_dir / "discovery-overflow.md", today=today)
    due = find_due_followups(work_dir / "tracker.csv", today=today)
    return {
        "work_dir": str(work_dir),
        "tracker_total": len(rows),
        "by_status": dict(sorted(by_status.items())),
        "queue_total": len(queue),
        "queue_stale": sum(1 for q in queue if q.is_stale),
        "queue_watchlist": sum(1 for q in queue if q.is_watchlist),
        "overflow_total": len(overflow),
        "followups_due": len(due),
    }


def check_workspace(work_dir: Path, *, today: date | None = None, ttl_days: int = 7) -> CheckResult:
    """Validate workspace files, tracker CSV schema/rows, stale queue items, and unfilled placeholders."""
    res = CheckResult()

    for fname in TEMPLATE_FILES:
        if not (work_dir / fname).is_file():
            res.errors.append(f"Missing required workspace file: {fname}")

    tracker_path = work_dir / "tracker.csv"
    if tracker_path.is_file():
        text = _read_tracker_text(tracker_path)
        reader = csv.reader(io.StringIO(text, newline=""))
        header = next(reader, [])
        missing_cols = [c for c in REQUIRED_TRACKER_COLUMNS if c not in header]
        if missing_cols:
            res.errors.append(f"tracker.csv is missing required column(s): {', '.join(missing_cols)}")
        else:
            dict_reader = csv.DictReader(io.StringIO(text, newline=""))
            for idx, raw_row in enumerate(dict_reader, start=2):
                row = dict(raw_row)
                company = (row.get("company") or "").strip() or "?"
                if None in row:
                    res.errors.append(
                        f"tracker.csv row {idx} ({company}) has extra column(s) from unquoted comma(s)."
                    )
                for col in TRACKER_DATE_COLUMNS:
                    raw_d = (row.get(col) or "").strip()
                    if raw_d and _parse_iso_date(raw_d) is None:
                        res.errors.append(
                            f"tracker.csv row {idx} ({company}) has malformed {col} date {raw_d!r} (expected YYYY-MM-DD)."
                        )
                raw_url = (row.get("url") or "").strip()
                if not raw_url:
                    res.warnings.append(f"tracker.csv row {idx} ({company}) is missing a listing URL.")
                elif not raw_url.lower().startswith(("http://", "https://")):
                    res.errors.append(
                        f"tracker.csv row {idx} ({company}) has non-HTTP(S) listing URL: {raw_url}"
                    )

    queue_items = parse_discovery_queue(work_dir / "discovery-queue.md", today=today, ttl_days=ttl_days)
    for item in queue_items:
        if item.is_stale:
            res.warnings.append(
                f"Stale discovery queue entry (> {ttl_days}d TTL): {item.heading} (found {item.date_found})"
            )
        if not item.url or not item.url.lower().startswith(("http://", "https://")):
            res.errors.append(f"Discovery queue entry missing clickable URL: {item.heading}")

    for fname in ("PROJECT-INSTRUCTIONS.md", "experience-library.md", "scoring-rubric.md"):
        fpath = work_dir / fname
        if fpath.is_file():
            hits = sorted(set(_PLACEHOLDER_RE.findall(fpath.read_text(encoding="utf-8", errors="replace"))))
            if hits:
                res.warnings.append(f"{fname} still contains unfilled placeholder(s): {', '.join(hits[:5])}")

    return res


def _scope_experience_lines(library_text: str) -> list[str]:
    """Return lines from `## Work Experience`, or all non-excluded sections if absent."""
    lines = library_text.splitlines()
    sections: list[tuple[str | None, list[str]]] = []
    cur_title: str | None = None
    cur_lines: list[str] = []
    in_fence = False

    for line in lines:
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        hm = _H2_HEADING_RE.match(line)
        if hm:
            sections.append((cur_title, cur_lines))
            cur_title = hm.group(1).strip().lower()
            cur_lines = []
            continue
        cur_lines.append(line)
    sections.append((cur_title, cur_lines))

    work_exp_sections = [
        sec_lines for title, sec_lines in sections if title is not None and title.startswith("work experience")
    ]
    if work_exp_sections:
        scoped: list[str] = []
        for sec_lines in work_exp_sections:
            scoped.extend(sec_lines)
        return scoped

    scoped = []
    for title, sec_lines in sections:
        if title is not None and title in _EXCLUDED_LIBRARY_SECTIONS:
            continue
        scoped.extend(sec_lines)
    return scoped


def _match_achievement_start(line: str) -> tuple[int, str] | None:
    m = _ACHIEVEMENT_START_RE.match(line)
    if not m:
        return None
    pairs = (
        (1, 2),
        (3, 4),
        (5, 6),
        (7, 8),
        (9, 10),
        (11, 12),
    )
    for num_idx, text_idx in pairs:
        num_str = m.group(num_idx)
        if num_str is not None:
            return int(num_str), (m.group(text_idx) or "").strip()
    return None


def _is_role_container(lines: list[str], start_idx: int) -> bool:
    """Return True if a `### Entry #N` heading wraps role metadata or child achievements."""
    saw_content = False
    for line in lines[start_idx:]:
        stripped = line.strip()
        if not stripped:
            continue
        if _HR_RE.match(line) or _H3_PLUS_HEADING_RE.match(line):
            break
        if _ROLE_METADATA_RE.match(line):
            return True
        if _match_achievement_start(line) is not None:
            return not saw_content
        saw_content = True
    return False


def extract_library_entries(library_text: str) -> dict[int, str]:
    """Map each numbered achievement ID `#N` to its full entry text from experience-library.md."""
    lines = _scope_experience_lines(library_text)
    entries: dict[int, list[str]] = {}
    cur_id: int | None = None

    for idx, line in enumerate(lines):
        if _HR_RE.match(line):
            cur_id = None
            continue

        rm = _ROLE_ENTRY_HEAD_RE.match(line)
        if rm:
            cur_id = None
            entry_num = int(rm.group(1))
            if _is_role_container(lines, idx + 1):
                continue
            cur_id = entry_num
            entries.setdefault(cur_id, [])
            trailing = rm.group(2).strip()
            if trailing:
                entries[cur_id].append(trailing)
            continue

        if _H3_PLUS_HEADING_RE.match(line):
            cur_id = None
            continue

        am = _match_achievement_start(line)
        if am is not None:
            cur_id, body = am
            entries.setdefault(cur_id, [])
            if body:
                entries[cur_id].append(body)
            continue

        if cur_id is not None:
            stripped = line.strip()
            if stripped:
                entries[cur_id].append(stripped)

    return {entry_id: "\n".join(parts).strip() for entry_id, parts in entries.items()}


def extract_library_entry_ids(library_text: str) -> set[int]:
    """Extract all numbered achievement IDs (`#1`, `**#1**`, `- #1`, or `1. ...`) from experience-library.md."""
    return set(extract_library_entries(library_text).keys())


def _strip_ignored_spans(text: str, *, strip_inline_code: bool = True) -> str:
    """Strip fenced code blocks, URLs, and optionally inline code spans while preserving line lengths."""
    out_lines: list[str] = []
    fence_marker: str | None = None

    for line in text.splitlines():
        fm = _FENCE_RE.match(line)
        if fence_marker is not None:
            if fm and fm.group(1) == fence_marker:
                fence_marker = None
            out_lines.append("")
            continue
        if fm:
            fence_marker = fm.group(1)
            out_lines.append("")
            continue

        cleaned = _INLINE_CODE_RE.sub(lambda m: "\x00" * len(m.group(0)), line) if strip_inline_code else line
        cleaned = _MD_LINK_URL_RE.sub(lambda m: m.group(1) + ("\x00" * len(m.group(2))) + m.group(3), cleaned)
        cleaned = _BARE_URL_RE.sub(lambda m: "\x00" * len(m.group(0)), cleaned)
        out_lines.append(cleaned)

    return "\n".join(out_lines)


def _find_line_citation_spans(cleaned_line: str) -> tuple[list[int], list[tuple[int, int]]]:
    """Return `(cited_ids, mask_spans)` for `#N`, non-citation `#N`, and `Entry #N` tokens."""
    cited: list[int] = []
    spans: list[tuple[int, int]] = []

    for m in _RAW_HASH_NUM_RE.finditer(cleaned_line):
        digits = m.group(1)
        prefix = cleaned_line[: m.start()]
        spans.append((m.start(), m.end()))
        if len(digits) >= 6 or _NON_CITATION_PREFIX_RE.search(prefix):
            continue
        cited.append(int(digits))

    for m in _ENTRY_KEYWORD_REF_RE.finditer(cleaned_line):
        spans.append((m.start(), m.end()))

    return cited, spans


def _extract_line_citations(cleaned_line: str) -> tuple[list[int], str]:
    """Extract cited entry IDs from a preprocessed changelog line and mask those citation tokens."""
    cited, spans = _find_line_citation_spans(cleaned_line)
    chars = list(cleaned_line)
    for start, end in spans:
        for pos in range(start, end):
            chars[pos] = "\x00"
    return cited, "".join(chars)


def _format_decimal(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text if text and text != "-0" else "0"


def _format_metric_key(kind: str, value: Decimal, *, has_plus: bool = False) -> str:
    suffix = "+" if has_plus else ""
    return f"{kind}:{_format_decimal(value)}{suffix}"


def _scale_decimal(num_str: str, scale_str: str | None) -> Decimal:
    value = Decimal(num_str.replace(",", ""))
    if scale_str:
        for part in scale_str.lower().split():
            value *= _SCALE_MULTIPLIERS[part]
    return value


def _canonicalize_regex_match(m: re.Match[str]) -> str | None:
    """Return canonical `kind:value[+]` key for a `_METRIC_RE` match, or None to skip (e.g. years)."""
    if m.group("curr") is not None:
        val = _scale_decimal(m.group("curr_num"), m.group("curr_scale"))
        return _format_metric_key("currency", val, has_plus=bool(m.group("curr_plus")))
    if m.group("curr_post") is not None:
        val = _scale_decimal(m.group("currp_num"), m.group("currp_scale"))
        return _format_metric_key("currency", val, has_plus=bool(m.group("currp_plus")))
    if m.group("pct") is not None:
        val = _scale_decimal(m.group("pct_num"), None)
        return _format_metric_key("percent", val, has_plus=bool(m.group("pct_plus")))
    if m.group("mult") is not None:
        val = _scale_decimal(m.group("mult_num"), None)
        return _format_metric_key("multiplier", val, has_plus=bool(m.group("mult_plus")))
    if m.group("mag") is not None:
        val = _scale_decimal(m.group("mag_num"), m.group("mag_scale"))
        return _format_metric_key("number", val, has_plus=bool(m.group("mag_plus")))
    if m.group("sci") is not None:
        if m.group("sci_curr") is not None:
            kind = "currency"
            raw_num = m.group("sci_cnum")
            raw_exp = m.group("sci_cexp")
            has_plus = bool(m.group("sci_cplus"))
        else:
            kind = "percent" if m.group("sci_pct") is not None else "number"
            raw_num = m.group("sci_num")
            raw_exp = m.group("sci_exp")
            has_plus = bool(m.group("sci_plus"))
        with localcontext() as ctx:
            raw_digits_len = len(raw_num.replace(".", ""))
            sign = "-" if raw_exp.startswith("-") else ""
            digits = raw_exp.lstrip("+-").lstrip("0") or "0"
            ctx.prec = max(28, raw_digits_len + len(digits) + 32)
            ctx.Emax = MAX_EMAX
            ctx.Emin = MIN_EMIN
            d = Decimal(raw_num).normalize()
            if d.is_zero():
                return _format_metric_key(kind, Decimal(0), has_plus=has_plus)
            adj = d.adjusted()
            mantissa_dec = d.scaleb(-adj)
            mantissa = _format_decimal(mantissa_dec)
            if len(digits) > 6 and abs(adj) < 1000:
                if adj == 0:
                    return f"{kind}:{mantissa}e{sign}{digits}{'+' if has_plus else ''}"
            e = Decimal(sign + digits) + adj
            if abs(e) > 100:
                exp_str = format(e, "f")
                if exp_str == "-0":
                    exp_str = "0"
                suffix = "+" if has_plus else ""
                return f"{kind}:{mantissa}e{exp_str}{suffix}"
            val = mantissa_dec * (Decimal(10) ** int(e))
            return _format_metric_key(kind, val, has_plus=has_plus)

    num_str = m.group("num_val")
    has_plus = bool(m.group("num_plus"))
    if not has_plus and re.fullmatch(r"\d{4}", num_str):
        year_val = int(num_str)
        if 1900 <= year_val <= 2099:
            trailing = m.string[m.end() :]
            if not _YEAR_UNIT_NOUNS_RE.match(trailing):
                return None
    val = _scale_decimal(num_str, None)
    return _format_metric_key("number", val, has_plus=has_plus)


def _normalize_metric(raw: str) -> str:
    stripped = re.sub(r"[^\S\r\n]", " ", raw.strip())
    m = _METRIC_RE.fullmatch(stripped)
    if m is not None:
        key = _canonicalize_regex_match(m)
        if key is not None:
            return key
    word_metrics = _extract_word_metrics_with_spans(stripped)
    if len(word_metrics) == 1:
        return word_metrics[0][2]
    return stripped.lower().replace(",", "").replace(" ", "")


def _is_valid_word_gap(text: str, left_end: int, right_start: int) -> bool:
    gap = text[left_end:right_start]
    return "\x00" not in gap and "\n\n" not in gap and bool(_WORD_GAP_RE.fullmatch(gap))


def _is_number_starter(tok: str) -> bool:
    return tok in _WORD_ONES or tok in _WORD_TENS or tok in _WORD_SCALES


def _extract_word_metrics_with_spans(text: str) -> list[tuple[int, str, str]]:
    """Extract `(start_idx, display, canonical_key)` for English written-out numbers/metrics."""
    tokens = [(m.group(0).lower(), m.start(), m.end()) for m in _WORD_TOKEN_RE.finditer(text)]
    if not tokens:
        return []

    def _gap_ok(left_i: int, right_i: int) -> bool:
        return _is_valid_word_gap(text, tokens[left_i][2], tokens[right_i][1])

    def _attach_unit_and_emit(start_char: int, end_i: int, value: Decimal, *, has_mag: bool) -> tuple[int, tuple[int, str, str] | None]:
        kind = "number"
        has_unit = False
        has_plus = False
        num_end_char = tokens[end_i][2]
        if num_end_char < len(text) and text[num_end_char] == "+":
            has_plus = True
            num_end_char += 1

        if end_i + 1 < len(tokens) and _is_valid_word_gap(text, num_end_char, tokens[end_i + 1][1]):
            nxt = tokens[end_i + 1][0]
            if nxt in _CURRENCY_WORDS:
                kind = "currency"
                end_i += 1
                has_unit = True
            elif nxt in _PERCENT_WORDS:
                kind = "percent"
                end_i += 1
                has_unit = True
            elif nxt in _MULTIPLIER_WORDS:
                kind = "multiplier"
                end_i += 1
                has_unit = True

        end_char = tokens[end_i][2] if has_unit else num_end_char
        if has_unit and not has_plus and end_char < len(text) and text[end_char] == "+":
            has_plus = True
            end_char += 1

        if not (has_unit or has_mag or has_plus or value >= Decimal(2)):
            return end_i + 1, None

        display = text[start_char:end_char]
        return end_i + 1, (start_char, display, _format_metric_key(kind, value, has_plus=has_plus))

    results: list[tuple[int, str, str]] = []
    i = 0
    n = len(tokens)

    while i < n:
        word, start_char, end_char = tokens[i]

        # Unambiguous standalone multiplier verbs (e.g., doubled, tripled, quadrupled)
        if word in _MULTIPLIER_VERBS:
            left_ok = start_char == 0 or text[start_char - 1] != "-"
            right_ok = end_char == len(text) or text[end_char] != "-"
            if (
                word == "doubled"
                and i + 1 < n
                and _gap_ok(i, i + 1)
                and text[end_char : tokens[i + 1][1]].strip() == ""
            ):
                nxt = tokens[i + 1][0]
                after = tokens[i + 2][0] if i + 2 < n and _gap_ok(i + 1, i + 2) else ""
                is_doubled_as_role = False
                if nxt == "as":
                    idx = i + 2
                    if idx < n and _gap_ok(idx - 1, idx) and tokens[idx][0] in {"a", "an", "the"}:
                        idx += 1
                    mods = 0
                    while (
                        mods < 3
                        and idx < n
                        and _gap_ok(idx - 1, idx)
                        and tokens[idx][0] in _DOUBLED_AS_ROLE_MODIFIERS
                        and (
                            tokens[idx][0] not in _DOUBLED_AS_ROLE_HEADS
                            or (
                                idx + 1 < n
                                and _gap_ok(idx, idx + 1)
                                and tokens[idx + 1][0] in (_DOUBLED_AS_ROLE_MODIFIERS | _DOUBLED_AS_ROLE_HEADS)
                            )
                        )
                    ):
                        idx += 1
                        mods += 1
                    if idx < n and _gap_ok(idx - 1, idx) and tokens[idx][0] in _DOUBLED_AS_ROLE_HEADS:
                        tail = tokens[idx + 1][0] if idx + 1 < n and _gap_ok(idx, idx + 1) else ""
                        is_doubled_as_role = tail in _DOUBLED_AS_ROLE_FOLLOWERS
                if (
                    nxt in _DOUBLED_IDIOM_PARTICLES
                    or (nxt == "over" and after in _DOUBLED_OVER_IDIOMS)
                    or is_doubled_as_role
                ):
                    i += 1
                    continue
            if left_ok and right_ok:
                results.append(
                    (start_char, text[start_char:end_char], _format_metric_key("multiplier", _MULTIPLIER_VERBS[word]))
                )
            i += 1
            continue

        # Single-token compound *fold words (e.g., threefold, tenfold, hundredfold)
        if word.endswith("fold") and len(word) > 4:
            base = word[:-4]
            if base in _FOLD_BASES:
                val = _FOLD_BASES[base]
                has_plus = end_char < len(text) and text[end_char] == "+"
                disp_end = end_char + 1 if has_plus else end_char
                results.append((start_char, text[start_char:disp_end], _format_metric_key("multiplier", val, has_plus=has_plus)))
                i += 1
                continue

        # Idiomatic fractional/article quantities: "half a million", "a quarter million", "a million", etc.
        if word == "half":
            j = i
            if j + 1 < n and _gap_ok(j, j + 1) and tokens[j + 1][0] == "a":
                j += 1
            if j + 1 < n and _gap_ok(j, j + 1) and tokens[j + 1][0] in _LARGE_SCALES:
                val = Decimal("0.5") * _WORD_SCALES[tokens[j + 1][0]]
                next_i, item = _attach_unit_and_emit(start_char, j + 1, val, has_mag=True)
                if item is not None:
                    results.append(item)
                i = next_i
                continue

        if word == "quarter" or (
            word == "a" and i + 1 < n and _gap_ok(i, i + 1) and tokens[i + 1][0] == "quarter"
        ):
            j = i + 1 if word == "a" else i
            if (
                j + 2 < n
                and _gap_ok(j, j + 1)
                and tokens[j + 1][0] == "of"
                and _gap_ok(j + 1, j + 2)
                and tokens[j + 2][0] == "a"
            ):
                j += 2
            if j + 1 < n and _gap_ok(j, j + 1) and tokens[j + 1][0] in _LARGE_SCALES:
                val = Decimal("0.25") * _WORD_SCALES[tokens[j + 1][0]]
                next_i, item = _attach_unit_and_emit(start_char, j + 1, val, has_mag=True)
                if item is not None:
                    results.append(item)
                i = next_i
                continue

        if word == "a":
            if not (i + 1 < n and _gap_ok(i, i + 1) and tokens[i + 1][0] in _WORD_SCALES):
                i += 1
                continue
        elif not _is_number_starter(word):
            i += 1
            continue

        # General compound English number parser
        total = Decimal(0)
        current = Decimal(0)
        saw_mag = False
        last_kind = ""
        last_large_scale: Decimal | None = None
        end_i = i

        j = i
        while j < n:
            if j > i and not _gap_ok(j - 1, j):
                break
            tok = tokens[j][0]

            if j == i and tok == "a":
                j += 1
                continue

            if tok == "and":
                if (
                    saw_mag
                    and j + 1 < n
                    and _gap_ok(j, j + 1)
                    and (tokens[j + 1][0] in _WORD_ONES or tokens[j + 1][0] in _WORD_TENS)
                ):
                    j += 1
                    continue
                break

            if tok in _WORD_ONES:
                val_one = _WORD_ONES[tok]
                if last_kind == "one":
                    break
                if last_kind == "ten" and not (1 <= val_one <= 9):
                    break
                current += Decimal(val_one)
                last_kind = "one"
                end_i = j
                j += 1
                continue

            if tok in _WORD_TENS:
                if last_kind in ("one", "ten"):
                    break
                current += Decimal(_WORD_TENS[tok])
                last_kind = "ten"
                end_i = j
                j += 1
                continue

            if tok == "hundred":
                if last_kind == "hundred":
                    break
                current = (current if current != 0 else Decimal(1)) * Decimal(100)
                saw_mag = True
                last_kind = "hundred"
                end_i = j
                j += 1
                continue

            if tok in _LARGE_SCALES:
                scale_val = _WORD_SCALES[tok]
                if last_large_scale is not None and scale_val >= last_large_scale:
                    break
                current = (current if current != 0 else Decimal(1)) * scale_val
                total += current
                current = Decimal(0)
                saw_mag = True
                last_kind = "large"
                last_large_scale = scale_val
                end_i = j
                j += 1
                continue

            break

        value = total + current

        # Handle fractional word phrases like "three and a half million dollars" / "two and a half thousand"
        if (
            j + 2 < n
            and _gap_ok(end_i, j)
            and tokens[j][0] == "and"
            and _gap_ok(j, j + 1)
            and tokens[j + 1][0] == "a"
            and _gap_ok(j + 1, j + 2)
            and tokens[j + 2][0] == "half"
        ):
            k = j + 3
            value += Decimal("0.5")
            end_i = j + 2
            if k < n and _gap_ok(end_i, k) and tokens[k][0] in _WORD_SCALES:
                value *= _WORD_SCALES[tokens[k][0]]
                saw_mag = True
                end_i = k
        # Handle decimal word phrases like "one point five million dollars"
        elif (
            j + 1 < n
            and _gap_ok(end_i, j)
            and tokens[j][0] == "point"
            and _gap_ok(j, j + 1)
            and tokens[j + 1][0] in _WORD_DIGITS
        ):
            k = j + 1
            frac_digits: list[str] = []
            while k < n and _gap_ok(k - 1, k) and tokens[k][0] in _WORD_DIGITS:
                frac_digits.append(str(_WORD_DIGITS[tokens[k][0]]))
                end_i = k
                k += 1
            value = Decimal(f"{_format_decimal(value)}.{''.join(frac_digits)}")
            if k < n and _gap_ok(end_i, k) and tokens[k][0] in _WORD_SCALES:
                value *= _WORD_SCALES[tokens[k][0]]
                saw_mag = True
                end_i = k

        next_i, item = _attach_unit_and_emit(start_char, end_i, value, has_mag=saw_mag)
        if item is not None:
            results.append(item)
        i = next_i

    return results


def _extract_word_metrics(text: str) -> list[tuple[str, str]]:
    """Extract `(display, canonical_key)` pairs for English written-out numbers/metrics."""
    return [(display, key) for _, display, key in _extract_word_metrics_with_spans(text)]


def _extract_metrics(text: str, *, strip_leading_marker: bool = False) -> list[tuple[str, str]]:
    """Extract (display, canonical_key) numeric and written-out metrics from text."""
    working = re.sub(r"[^\S\r\n]", " ", text)
    if strip_leading_marker:
        working = _LEADING_MARKER_RE.sub(lambda m: "\x00" * len(m.group(0)), working)
    working = _ISO_DATE_INLINE_RE.sub(lambda m: "\x00" * len(m.group(0)), working)
    working = _NON_CITATION_REF_RE.sub(lambda m: "\x00" * len(m.group(0)), working)

    found: list[tuple[int, str, str]] = []
    residual_chars = list(working)

    for m in _METRIC_RE.finditer(working):
        raw = m.group(0).strip()
        for pos in range(m.start(), m.end()):
            residual_chars[pos] = "\x00"
        key = _canonicalize_regex_match(m)
        if key is None:
            continue
        found.append((m.start(), raw, key))

    residual = "".join(residual_chars)
    found.extend(_extract_word_metrics_with_spans(residual))
    found.sort(key=lambda item: item[0])
    return [(display, key) for _, display, key in found]


def audit_resume_changelog(library_path: Path, changelog_path: Path) -> ChangelogAuditResult:
    """Verify every `#N` entry exists in experience-library.md and numeric metrics are grounded."""
    if not library_path.is_file():
        raise FileNotFoundError(f"Experience library not found: {library_path}")
    if not changelog_path.is_file():
        raise FileNotFoundError(f"Changelog/scorecard file not found: {changelog_path}")

    library_entries = extract_library_entries(library_path.read_text(encoding="utf-8", errors="replace"))
    lib_ids = set(library_entries.keys())

    raw_changelog = changelog_path.read_text(encoding="utf-8", errors="replace")
    raw_lines = raw_changelog.splitlines()
    citation_lines = _strip_ignored_spans(raw_changelog, strip_inline_code=True).splitlines()
    metric_lines = _strip_ignored_spans(raw_changelog, strip_inline_code=False).splitlines()

    cited_ids: set[int] = set()
    ungrounded_claims: list[UngroundedClaim] = []

    for line_no, (raw_line, citation_line, metric_line) in enumerate(
        zip(raw_lines, citation_lines, metric_lines), start=1
    ):
        line_refs, mask_spans = _find_line_citation_spans(citation_line)
        if not line_refs:
            continue
        cited_ids.update(line_refs)

        unique_line_refs = sorted(set(line_refs))
        pooled_texts = [library_entries[ref] for ref in unique_line_refs if ref in library_entries]
        if not pooled_texts:
            continue

        metric_chars = list(metric_line)
        for start, end in mask_spans:
            for pos in range(start, end):
                metric_chars[pos] = "\x00"
        line_for_metrics = "".join(metric_chars)
        line_for_metrics = _RAW_HASH_NUM_RE.sub(lambda m: "\x00" * len(m.group(0)), line_for_metrics)
        line_for_metrics = _ENTRY_KEYWORD_REF_RE.sub(lambda m: "\x00" * len(m.group(0)), line_for_metrics)

        grounded_norms: set[str] = set()
        for _, norm in _extract_metrics("\n".join(pooled_texts)):
            grounded_norms.add(norm)
            if norm.endswith("+"):
                grounded_norms.add(norm[:-1])

        for display_metric, norm_metric in _extract_metrics(line_for_metrics, strip_leading_marker=True):
            if norm_metric not in grounded_norms:
                ungrounded_claims.append(
                    UngroundedClaim(
                        line_number=line_no,
                        cited_ids=unique_line_refs,
                        metric=display_metric,
                        line_text=raw_line.strip(),
                    )
                )

    missing = sorted(cited_ids - lib_ids)
    return ChangelogAuditResult(
        library_ids=lib_ids,
        cited_ids=cited_ids,
        missing_ids=missing,
        ungrounded_claims=ungrounded_claims,
    )
