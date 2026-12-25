"""Core deterministic operations for ai-job-search-framework (zero third-party dependencies)."""

from __future__ import annotations

import csv
import io
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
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

_METRIC_RE = re.compile(
    r"(?P<curr>(?<![A-Za-z0-9_])\$[\d,]+(?:\.\d+)?(?:\s*(?:thousand|million|billion|[kKmMbBtT]))?(?![A-Za-z0-9_.]|\.\d))"
    r"|(?P<pct>(?<![A-Za-z0-9_\$])\d+(?:,\d{3})*(?:\.\d+)?\s*%)"
    r"|(?P<mult>(?<![A-Za-z0-9_\$])\d+(?:\.\d+)?\s*[xX](?![A-Za-z0-9_]))"
    r"|(?P<mag>(?<![A-Za-z0-9_\$])\d+(?:,\d{3})*(?:\.\d+)?\s*(?:thousand|million|billion|[kKmMbB])\+?(?![A-Za-z0-9_.]|\.\d))"
    r"|(?P<num>(?<![A-Za-z0-9_\$.])\d+(?:,\d{3})*(?:\.\d+)?\+?(?![A-Za-z0-9_]|\.\d))",
    re.IGNORECASE,
)
_MAGNITUDE_WORD_MAP: tuple[tuple[str, str], ...] = (
    ("thousand", "k"),
    ("million", "m"),
    ("billion", "b"),
)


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


def _strip_ignored_spans(text: str) -> str:
    """Strip fenced code blocks, inline code spans, and URLs while preserving line numbers."""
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

        cleaned = _INLINE_CODE_RE.sub(lambda m: " " * len(m.group(0)), line)
        cleaned = _MD_LINK_URL_RE.sub(lambda m: f"{m.group(1)}{' ' * len(m.group(2))}{m.group(3)}", cleaned)
        cleaned = _BARE_URL_RE.sub(lambda m: " " * len(m.group(0)), cleaned)
        out_lines.append(cleaned)

    return "\n".join(out_lines)


def _extract_line_citations(cleaned_line: str) -> tuple[list[int], str]:
    """Extract cited entry IDs from a preprocessed changelog line and blank those citation tokens."""
    cited: list[int] = []
    chars = list(cleaned_line)

    for m in _RAW_HASH_NUM_RE.finditer(cleaned_line):
        digits = m.group(1)
        prefix = cleaned_line[: m.start()]
        if len(digits) >= 6 or _NON_CITATION_PREFIX_RE.search(prefix):
            # Blank non-citation tokens (hex colors, PR/Issue/Ranked #N) so metric check skips them too
            for pos in range(m.start(), m.end()):
                chars[pos] = " "
            continue
        cited.append(int(digits))
        for pos in range(m.start(), m.end()):
            chars[pos] = " "

    line_without_refs = "".join(chars)
    line_without_refs = _ENTRY_KEYWORD_REF_RE.sub(lambda m: " " * len(m.group(0)), line_without_refs)
    return cited, line_without_refs


def _normalize_metric(raw: str) -> str:
    norm = raw.lower().replace(",", "")
    norm = re.sub(r"\s+", "", norm)
    for word, suffix in _MAGNITUDE_WORD_MAP:
        norm = re.sub(rf"{word}(\+?)$", rf"{suffix}\1", norm)
    return norm


def _extract_metrics(text: str, *, strip_leading_marker: bool = False) -> list[tuple[str, str]]:
    """Extract (display, normalized) numeric metrics from text."""
    working = text
    if strip_leading_marker:
        working = _LEADING_MARKER_RE.sub(lambda m: " " * len(m.group(0)), working)
    working = _ISO_DATE_INLINE_RE.sub(lambda m: " " * len(m.group(0)), working)
    working = _NON_CITATION_REF_RE.sub(lambda m: " " * len(m.group(0)), working)

    metrics: list[tuple[str, str]] = []
    for m in _METRIC_RE.finditer(working):
        raw = m.group(0).strip()
        if m.group("num") is not None and re.fullmatch(r"\d{4}", raw):
            year_val = int(raw)
            if 1900 <= year_val <= 2099:
                continue
        metrics.append((raw, _normalize_metric(raw)))
    return metrics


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
    cleaned_lines = _strip_ignored_spans(raw_changelog).splitlines()

    cited_ids: set[int] = set()
    ungrounded_claims: list[UngroundedClaim] = []

    for line_no, (raw_line, cleaned_line) in enumerate(zip(raw_lines, cleaned_lines), start=1):
        line_refs, line_without_refs = _extract_line_citations(cleaned_line)
        if not line_refs:
            continue
        cited_ids.update(line_refs)

        unique_line_refs = sorted(set(line_refs))
        pooled_texts = [library_entries[ref] for ref in unique_line_refs if ref in library_entries]
        if not pooled_texts:
            continue

        grounded_norms: set[str] = set()
        for _, norm in _extract_metrics("\n".join(pooled_texts)):
            grounded_norms.add(norm)
            if norm.endswith("+"):
                grounded_norms.add(norm[:-1])

        for display_metric, norm_metric in _extract_metrics(line_without_refs, strip_leading_marker=True):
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
