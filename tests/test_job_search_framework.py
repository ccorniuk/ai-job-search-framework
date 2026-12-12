"""Unit tests for ai-job-search-framework companion CLI and fabrication-firewall checks."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path

from job_search_framework.cli import main
from job_search_framework.core import (
    audit_resume_changelog,
    check_workspace,
    find_due_followups,
    summarize_pipeline,
)


class TestJobSearchFramework(unittest.TestCase):
    def test_init_status_followups_check_and_changelog_audit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "my-search"

            # 1. init configures templates & replaces {{USER_NAME}}
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(["init", "--name", "Alex Rivera", "--dir", str(work), "--tracks", "2"])
            self.assertEqual(rc, 0)
            self.assertTrue((work / "tracker.csv").is_file())
            self.assertTrue((work / "applications").is_dir())
            proj_txt = (work / "PROJECT-INSTRUCTIONS.md").read_text(encoding="utf-8")
            self.assertIn("Alex Rivera", proj_txt)
            self.assertNotIn("{{USER_NAME}}", proj_txt)

            # 2. Populate realistic tracker.csv + discovery-queue.md
            (work / "tracker.csv").write_text(
                "company,title,track,status,fit_verdict,date_discovered,date_evaluated,date_applied,date_interview_scheduled,next_follow_up_date,url,notes\n"
                "Acme,AI Ops Lead,Track A,applied,Strong Fit,2026-12-01,2026-12-02,2026-12-03,,2026-12-08,https://acme.example/jobs/1,Great fit\n"
                "Beta,RevOps Mgr,Track B,rejected,Pass,2026-12-01,2026-12-02,2026-12-02,,2026-12-05,https://beta.example/jobs/2,Closed\n",
                encoding="utf-8",
            )
            (work / "discovery-queue.md").write_text(
                "### Staff Ops Architect -- Gamma Corp\n"
                "- **Track:** Track A\n"
                "- **URL:** https://gamma.example/careers/42\n"
                "- **Date Found:** 2026-12-01\n"
                "- **Light Fit:** [WATCHLIST] Strong match.\n",
                encoding="utf-8",
            )

            today = date(2026, 12, 11)
            due = find_due_followups(work / "tracker.csv", today=today)
            # Only Acme (applied) is due; Beta (rejected) must be excluded!
            self.assertEqual(len(due), 1)
            self.assertEqual(due[0].company, "Acme")
            self.assertEqual(due[0].days_overdue, 3)

            summary = summarize_pipeline(work, today=today)
            self.assertEqual(summary["tracker_total"], 2)
            self.assertEqual(summary["queue_total"], 1)
            self.assertEqual(summary["queue_watchlist"], 1)
            self.assertEqual(summary["queue_stale"], 1)  # 10 days old > 7d TTL
            self.assertEqual(summary["followups_due"], 1)

            chk = check_workspace(work, today=today, ttl_days=7)
            self.assertEqual(chk.errors, [])
            self.assertTrue(any("Stale discovery queue" in w for w in chk.warnings))

            # CLI status --json smoke test
            buf_st = io.StringIO()
            with redirect_stdout(buf_st):
                rc_st = main(["status", "--dir", str(work), "--json"])
            self.assertEqual(rc_st, 0)
            self.assertEqual(json.loads(buf_st.getvalue())["tracker_total"], 2)

            # 3. Fabrication-firewall changelog verifier
            lib = work / "experience-library.md"
            lib.write_text(
                "# Experience Library\n\n"
                "### Entry #1\nBuilt multi-agent pipeline.\n\n"
                "2. Reduced reporting cycle from 6 hours to 45 minutes.\n"
                "- **#10**: Migrated CRM workflows cleanly.\n",
                encoding="utf-8",
            )
            good_cl = work / "good_changelog.md"
            good_cl.write_text("| #1 | Pipeline | Matched |\n| #2 | Reporting | Matched |\n| #10 | CRM | Matched |\n", encoding="utf-8")
            bad_cl = work / "bad_changelog.md"
            bad_cl.write_text("| #1 | Pipeline | Matched |\n| #99 | Invented claim | Hallucinated |\n", encoding="utf-8")

            good_res = audit_resume_changelog(lib, good_cl)
            self.assertTrue(good_res.passed)
            self.assertEqual(good_res.missing_ids, [])

            bad_res = audit_resume_changelog(lib, bad_cl)
            self.assertFalse(bad_res.passed)
            self.assertEqual(bad_res.missing_ids, [99])

            buf_aud = io.StringIO()
            with redirect_stdout(buf_aud):
                rc_bad = main(["audit-changelog", "--library", str(lib), "--changelog", str(bad_cl)])
            self.assertEqual(rc_bad, 1)
            self.assertIn("#99", buf_aud.getvalue())


if __name__ == "__main__":
    unittest.main()
