"""Command-line interface for ai-job-search-framework (`job-search`)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from job_search_framework import __version__
from job_search_framework.core import (
    audit_resume_changelog,
    check_workspace,
    find_due_followups,
    init_workspace,
    summarize_pipeline,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="job-search",
        description=(
            "Deterministic companion CLI for ai-job-search-framework: "
            "workspace scaffolding, tracker status, overdue follow-up alerts, and resume changelog verification."
        ),
    )
    parser.add_argument("-V", "--version", action="version", version=f"ai-job-search-framework {__version__}")

    sub = parser.add_subparsers(dest="command", required=True)

    # init
    p_init = sub.add_parser("init", help="Initialize a job-search workspace from templates with placeholders configured.")
    p_init.add_argument("--dir", type=Path, default=Path("./job-search"), help="Target workspace folder.")
    p_init.add_argument("--name", required=True, help="Your name (replaces {{USER_NAME}}).")
    p_init.add_argument("--tracks", type=int, default=2, help="Number of parallel search tracks (default: 2).")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing files.")

    # status
    p_st = sub.add_parser("status", help="Show pipeline counts from tracker.csv and discovery-queue.md.")
    p_st.add_argument("--dir", type=Path, default=Path.cwd(), help="Job-search workspace folder.")
    p_st.add_argument("--json", dest="as_json", action="store_true", help="Output JSON.")

    # followups
    p_fu = sub.add_parser("followups", help="List tracker entries with overdue or due-today follow-up dates.")
    p_fu.add_argument("--dir", type=Path, default=Path.cwd(), help="Job-search workspace folder.")

    # check
    p_chk = sub.add_parser("check", help="Validate workspace files, tracker schema, stale 7-day queue entries, and placeholders.")
    p_chk.add_argument("--dir", type=Path, default=Path.cwd(), help="Job-search workspace folder.")
    p_chk.add_argument("--ttl-days", type=int, default=7, help="Discovery queue TTL in days (default: 7).")
    p_chk.add_argument("--strict", action="store_true", help="Exit non-zero on warnings as well as errors.")

    # audit-changelog
    p_aud = sub.add_parser(
        "audit-changelog",
        help="Fabrication-firewall check: verify every #N entry in a resume changelog/scorecard exists in experience-library.md.",
    )
    p_aud.add_argument("--library", type=Path, required=True, help="Path to experience-library.md.")
    p_aud.add_argument("--changelog", type=Path, required=True, help="Path to resume changelog or scorecard Markdown.")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "init":
            written = init_workspace(
                args.dir.expanduser(),
                user_name=args.name,
                tracks=args.tracks,
                force=args.force,
            )
            print(f"Initialized {len(written)} file(s) in {args.dir.expanduser()}:")
            for p in written:
                print(f"  - {p.name}")
            return 0

        if args.command == "status":
            work_dir = args.dir.expanduser()
            if not work_dir.is_dir():
                raise FileNotFoundError(f"Workspace directory not found: {work_dir}")
            summary = summarize_pipeline(work_dir)
            if args.as_json:
                print(json.dumps(summary, indent=2))
                return 0
            print(f"job-search status: {summary['work_dir']}")
            print("=" * 64)
            print(f"Tracker roles   : {summary['tracker_total']} ({summary['by_status'] or 'empty'})")
            print(
                f"Discovery queue : {summary['queue_total']} active "
                f"({summary['queue_watchlist']} watchlist, {summary['queue_stale']} stale >7d)"
            )
            print(f"Overflow queue  : {summary['overflow_total']}")
            print(f"Follow-ups due  : {summary['followups_due']}")
            return 0

        if args.command == "followups":
            work_dir = args.dir.expanduser()
            if not work_dir.is_dir():
                raise FileNotFoundError(f"Workspace directory not found: {work_dir}")
            tracker_path = work_dir / "tracker.csv"
            if not tracker_path.is_file():
                raise FileNotFoundError(f"tracker.csv not found in workspace: {work_dir}")
            due = find_due_followups(tracker_path)
            if not due:
                print("No follow-ups due today.")
                return 0
            for item in due:
                age = "DUE TODAY" if item.days_overdue == 0 else f"{item.days_overdue}d OVERDUE"
                print(f"[{age}] {item.company} -- {item.title} (status: {item.status}, due: {item.due_date})")
                if item.url:
                    print(f"            {item.url}")
            return 0

        if args.command == "check":
            res = check_workspace(args.dir.expanduser(), ttl_days=args.ttl_days)
            for err in res.errors:
                print(f"[ERR ] {err}")
            for warn in res.warnings:
                print(f"[WARN] {warn}")
            if not res.errors and not res.warnings:
                print("[PASS] Job search workspace verified (0 errors, 0 warnings).")
                return 0
            print(f"Summary: {len(res.errors)} error(s), {len(res.warnings)} warning(s)")
            if res.errors or (args.strict and res.warnings):
                return 1
            return 0

        if args.command == "audit-changelog":
            audit = audit_resume_changelog(args.library.expanduser(), args.changelog.expanduser())
            if not audit.cited_ids:
                print("[FAIL] No `#N` library entry references found in changelog (fabrication firewall requires entry citations).")
                return 1
            failed = False
            if audit.missing_ids:
                missing_str = ", ".join(f"#{n}" for n in audit.missing_ids)
                print(f"[FAIL] Hallucinated/missing library entry reference(s) in changelog: {missing_str}")
                failed = True
            if audit.ungrounded_claims:
                print(
                    f"[FAIL] Ungrounded numeric metric(s) in changelog ({len(audit.ungrounded_claims)} claim(s)):"
                )
                for claim in audit.ungrounded_claims:
                    refs = ", ".join(f"#{n}" for n in claim.cited_ids)
                    print(
                        f"  - line {claim.line_number} (cites {refs}): "
                        f"{claim.metric!r} not found in cited entry text"
                    )
                failed = True
            if failed:
                return 1
            print(
                f"[PASS] Fabrication firewall verified (entry IDs & numeric metrics grounded; "
                f"review qualitative wording manually): {len(audit.cited_ids)} cited entry ID(s) "
                f"checked against {len(audit.library_ids)} library entries."
            )
            return 0

    except (OSError, ValueError) as exc:
        print(f"job-search: error: {exc}", file=sys.stderr)
        return 1

    return 0
