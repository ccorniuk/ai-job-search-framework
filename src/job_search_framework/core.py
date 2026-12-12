"""Core deterministic operations for ai-job-search-framework (zero third-party dependencies)."""

from __future__ import annotations

import csv
import re
import shutil
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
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

TEMPLATE_FILES: tuple[str, ...] = (
    "experience-library.md",
    "scoring-rubric.md",
    "discovery-queue.md",
    "discovery-overflow.md",
    "company-watchlist.md",
    "tracker.csv",
)

_PLACEHOLDER_RE = re.compile(r"\{\{[A-Z0-9_]+\}\}")
_QUEUE_ENTRY_HEAD_RE = re.compile(r"^###\s+(.+?)\s*$")
_DATE_FOUND_RE = re.compile(r"^\s*-\s*\*\*Date Found:\*\*\s*(\d{4}-\d{2}-\d{2})", re.IGNORECASE)
_URL_LINE_RE = re.compile(r"^\s*-\s*\*\*URL:\*\*\s*(.+)$", re.IGNORECASE)
_LIB_ENTRY_ID_RE = re.compile(
    r"(?:^|\n)\s*(?:#{2,4}\s*(?:Entry\s*)?|-\s*\*\*|(?:\*\*))?#(\d+)\b|(?:^|\n)\s*(\d+)\.\s+",
    re.IGNORECASE,
)
_CHANGELOG_REF_RE = re.compile(r"(?:Entry|Entries)?\s*#(\d+)\b", re.IGNORECASE)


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
class ChangelogAuditResult:
    library_ids: set[int]
    cited_ids: set[int]
    missing_ids: list[int]

    @property
    def passed(self) -> bool:
        return len(self.missing_ids) == 0 and len(self.cited_ids) > 0


def _parse_iso_date(raw: str) -> date | None:
    s = raw.strip()
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        return None


def _default_repo_root() -> Path:
    return Path(__file__).resolve().parent.parent.parent


def init_workspace(
    target_dir: Path,
    *,
    user_name: str,
    tracks: int = 2,
    repo_root: Path | None = None,
    force: bool = False,
) -> list[Path]:
    """Copy templates into `target_dir`, create `applications/`, and configure placeholders."""
    src_root = repo_root or _default_repo_root()
    templates_dir = src_root / "templates"
    if not templates_dir.is_dir():
        raise FileNotFoundError(f"Templates directory not found at {templates_dir}")

    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / "applications").mkdir(parents=True, exist_ok=True)

    written: list[Path] = []
    for fname in TEMPLATE_FILES:
        src = templates_dir / fname
        dest = target_dir / fname
        if src.is_file() and (force or not dest.exists()):
            shutil.copy2(src, dest)
            written.append(dest)

    # Generate configured PROJECT-INSTRUCTIONS.md in workspace root
    proj_src = src_root / "PROJECT-INSTRUCTIONS.md"
    proj_dest = target_dir / "PROJECT-INSTRUCTIONS.md"
    if proj_src.is_file() and (force or not proj_dest.exists()):
        text = proj_src.read_text(encoding="utf-8")
        text = text.replace("{{USER_NAME}}", user_name.strip())
        text = text.replace("{{NUMBER_OF_TRACKS}}", str(tracks))
        text = text.replace("{{WORKING_DIR}}", str(target_dir.resolve()))
        text = text.replace("{{SKILLS_DIR}}", str((src_root / "skills").resolve()))
        proj_dest.write_text(text, encoding="utf-8")
        written.append(proj_dest)

    return written


def read_tracker_rows(tracker_path: Path) -> list[dict[str, str]]:
    if not tracker_path.is_file():
        return []
    with tracker_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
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
        if cur_heading is None:
            return
        # Skip template placeholder headings like `[Job Title] -- [Company Name]`
        if "[job title]" in cur_heading.lower():
            cur_heading = None
            return
        stale = bool(cur_date is not None and (ref_day - cur_date).days > ttl_days)
        items.append(
            QueueItem(
                heading=cur_heading,
                date_found=cur_date,
                url=cur_url,
                is_watchlist=cur_watchlist,
                is_stale=stale,
            )
        )
        cur_heading = None
        cur_date = None
        cur_url = ""
        cur_watchlist = False

    for line in queue_path.read_text(encoding="utf-8", errors="replace").splitlines():
        hm = _QUEUE_ENTRY_HEAD_RE.match(line)
        if hm:
            _flush()
            cur_heading = hm.group(1).strip()
            continue
        if cur_heading is None:
            continue
        dm = _DATE_FOUND_RE.match(line)
        if dm:
            cur_date = _parse_iso_date(dm.group(1))
        um = _URL_LINE_RE.match(line)
        if um:
            cur_url = um.group(1).strip()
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
    by_status = Counter((r.get("status") or "unknown").strip().lower() for r in rows)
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
    """Validate workspace files, tracker CSV schema, stale queue items, and unfilled placeholders."""
    res = CheckResult()

    for fname in TEMPLATE_FILES:
        if not (work_dir / fname).is_file():
            res.errors.append(f"Missing required workspace file: {fname}")

    # Validate tracker.csv headers & URLs
    tracker_path = work_dir / "tracker.csv"
    if tracker_path.is_file():
        with tracker_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.reader(handle)
            header = next(reader, [])
        missing_cols = [c for c in REQUIRED_TRACKER_COLUMNS if c not in header]
        if missing_cols:
            res.errors.append(f"tracker.csv is missing required column(s): {', '.join(missing_cols)}")
        else:
            for idx, row in enumerate(read_tracker_rows(tracker_path), start=2):
                if not (row.get("url") or "").strip():
                    res.warnings.append(
                        f"tracker.csv row {idx} ({row.get('company', '?')}) is missing a listing URL."
                    )

    # Check discovery queue for stale entries & missing URLs
    queue_items = parse_discovery_queue(work_dir / "discovery-queue.md", today=today, ttl_days=ttl_days)
    for item in queue_items:
        if item.is_stale:
            res.warnings.append(f"Stale discovery queue entry (> {ttl_days}d TTL): {item.heading} (found {item.date_found})")
        if not item.url or not item.url.lower().startswith(("http://", "https://")):
            res.errors.append(f"Discovery queue entry missing clickable URL: {item.heading}")

    # Check for unfilled {{PLACEHOLDER}} tokens in configured workspace markdown
    for fname in ("PROJECT-INSTRUCTIONS.md", "experience-library.md", "scoring-rubric.md"):
        fpath = work_dir / fname
        if fpath.is_file():
            hits = sorted(set(_PLACEHOLDER_RE.findall(fpath.read_text(encoding="utf-8", errors="replace"))))
            if hits:
                res.warnings.append(f"{fname} still contains unfilled placeholder(s): {', '.join(hits[:5])}")

    return res


def extract_library_entry_ids(library_text: str) -> set[int]:
    """Extract all numbered achievement IDs (`#1`, `Entry #12`, or `1. ...`) from experience-library.md."""
    ids: set[int] = set()
    for m in _LIB_ENTRY_ID_RE.finditer(library_text):
        num_str = m.group(1) or m.group(2)
        if num_str:
            ids.add(int(num_str))
    return ids


def audit_resume_changelog(library_path: Path, changelog_path: Path) -> ChangelogAuditResult:
    """Verify every `#N` achievement reference in a resume changelog exists in experience-library.md."""
    if not library_path.is_file():
        raise FileNotFoundError(f"Experience library not found: {library_path}")
    if not changelog_path.is_file():
        raise FileNotFoundError(f"Changelog/scorecard file not found: {changelog_path}")

    lib_ids = extract_library_entry_ids(library_path.read_text(encoding="utf-8", errors="replace"))
    changelog_text = changelog_path.read_text(encoding="utf-8", errors="replace")
    cited_ids = {int(m.group(1)) for m in _CHANGELOG_REF_RE.finditer(changelog_text)}
    missing = sorted(cited_ids - lib_ids)
    return ChangelogAuditResult(library_ids=lib_ids, cited_ids=cited_ids, missing_ids=missing)
