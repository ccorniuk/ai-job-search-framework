"""Unit and regression tests for ai-job-search-framework companion CLI and fabrication firewall."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path

from job_search_framework.cli import main
from job_search_framework.core import (
    TEMPLATE_FILES,
    _extract_metrics,
    audit_resume_changelog,
    check_workspace,
    extract_library_entries,
    find_due_followups,
    init_workspace,
    parse_discovery_queue,
    summarize_pipeline,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
PKG_ROOT = REPO_ROOT / "src" / "job_search_framework"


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
            lib_txt = (work / "experience-library.md").read_text(encoding="utf-8")
            self.assertIn("Alex Rivera", lib_txt)
            self.assertNotIn("{{USER_NAME}}", lib_txt)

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
            self.assertEqual(good_res.ungrounded_claims, [])

            buf_pass = io.StringIO()
            with redirect_stdout(buf_pass):
                rc_pass = main(["audit-changelog", "--library", str(lib), "--changelog", str(good_cl)])
            self.assertEqual(rc_pass, 0)
            self.assertIn(
                "Fabrication firewall verified (entry IDs & numeric metrics grounded; review qualitative wording manually)",
                buf_pass.getvalue(),
            )

            bad_res = audit_resume_changelog(lib, bad_cl)
            self.assertFalse(bad_res.passed)
            self.assertEqual(bad_res.missing_ids, [99])

            buf_aud = io.StringIO()
            with redirect_stdout(buf_aud):
                rc_bad = main(["audit-changelog", "--library", str(lib), "--changelog", str(bad_cl)])
            self.assertEqual(rc_bad, 1)
            self.assertIn("#99", buf_aud.getvalue())

    def test_bundled_templates_match_top_level_byte_for_byte(self) -> None:
        """Fault #22 guard: bundled package assets must stay byte-for-byte identical to repo root copies."""
        for fname in TEMPLATE_FILES:
            top = REPO_ROOT / "templates" / fname
            bundled = PKG_ROOT / "templates" / fname
            self.assertTrue(bundled.is_file(), f"Missing bundled template: {bundled}")
            self.assertEqual(
                top.read_bytes(),
                bundled.read_bytes(),
                f"Template drift detected between {top} and {bundled}",
            )

        top_proj = REPO_ROOT / "PROJECT-INSTRUCTIONS.md"
        bundled_proj = PKG_ROOT / "PROJECT-INSTRUCTIONS.md"
        self.assertTrue(bundled_proj.is_file(), f"Missing bundled {bundled_proj}")
        self.assertEqual(top_proj.read_bytes(), bundled_proj.read_bytes())

    def test_init_workspace_uses_bundled_resources_and_explicit_repo_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws_bundled = Path(tmp) / "bundled-ws"
            written = init_workspace(ws_bundled, user_name="Jordan Lee", tracks=3)
            self.assertTrue(written)
            for fname in TEMPLATE_FILES:
                self.assertTrue((ws_bundled / fname).is_file())
            self.assertIn("Jordan Lee", (ws_bundled / "experience-library.md").read_text(encoding="utf-8"))
            self.assertIn("Jordan Lee", (ws_bundled / "PROJECT-INSTRUCTIONS.md").read_text(encoding="utf-8"))
            self.assertIn("3", (ws_bundled / "PROJECT-INSTRUCTIONS.md").read_text(encoding="utf-8"))

            ws_explicit = Path(tmp) / "explicit-ws"
            init_workspace(ws_explicit, user_name="Sam Chen", repo_root=REPO_ROOT)
            self.assertIn("Sam Chen", (ws_explicit / "experience-library.md").read_text(encoding="utf-8"))

    def test_init_workspace_rejects_empty_user_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            buf_err = io.StringIO()
            with redirect_stderr(buf_err):
                rc = main(["init", "--name", "   ", "--dir", str(Path(tmp) / "ws")])
            self.assertEqual(rc, 1)
            self.assertIn("user_name", buf_err.getvalue())

    def test_fault23_extract_library_entries_scopes_and_ignores_role_containers(self) -> None:
        lib_text = (
            "# Experience Library\n\n"
            "## Contact Information\n\n"
            "1. Not an achievement.\n\n"
            "## Work Experience\n\n"
            "### Entry #1\n"
            "**Company:** ExampleCo\n"
            "**Title:** Ops Lead\n"
            "**Dates:** 2022 -- 2025\n"
            "**Location:** Remote\n\n"
            "**Achievements:**\n\n"
            "**#1** Managed 4 systems across the team.\n"
            "- Tags: [ops, automation]\n\n"
            "- #2 Saved $1.5M annually across 10,000 accounts.\n\n"
            "### Entry #2\n"
            "**Company:** OtherCo\n"
            "**Title:** Architect\n"
            "**Dates:** 2020 -- 2022\n\n"
            "**Achievements:**\n\n"
            "- **#3**: Cut latency by 40% with 3x throughput and 15+ playbooks.\n\n"
            "**Entry #4** Consolidated $500K in vendor spend.\n\n"
            "## Validation Rules\n\n"
            "1. Education credentials are never altered.\n"
            "2. Achievement text comes from this library only. No fabrication.\n"
            "3. Verify dates.\n\n"
            "## Notes\n\n"
            "5. Should never be parsed.\n"
        )
        entries = extract_library_entries(lib_text)
        self.assertEqual(set(entries.keys()), {1, 2, 3, 4})
        self.assertIn("Managed 4 systems", entries[1])
        self.assertNotIn("ExampleCo", entries[1])
        self.assertIn("Saved $1.5M", entries[2])
        self.assertNotIn("Validation Rules", entries[2])
        self.assertIn("40%", entries[3])
        self.assertIn("$500K", entries[4])

    def test_fault23_extract_library_entries_without_work_experience_heading(self) -> None:
        lib_text = (
            "# Experience Library\n\n"
            "### Entry #1\n"
            "Built 4 internal tools.\n\n"
            "## Validation Rules\n\n"
            "1. No fabrication.\n"
            "2. Education is immutable.\n\n"
            "## Instructions\n\n"
            "3. Keep it crisp.\n"
        )
        entries = extract_library_entries(lib_text)
        self.assertEqual(set(entries.keys()), {1})
        self.assertEqual(entries[1], "Built 4 internal tools.")

    def test_fault23_fabrication_firewall_catches_inflated_metrics_and_validation_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "experience-library.md"
            cl = Path(tmp) / "changelog.md"
            lib.write_text(
                "# Experience Library\n\n"
                "## Work Experience\n\n"
                "### Entry #1\n"
                "**Company:** ExampleCo\n"
                "**Title:** Ops Lead\n"
                "**Dates:** 2022 -- 2025\n\n"
                "**Achievements:**\n\n"
                "**#1** Managed 4 systems across the team.\n"
                "- Tags: [ops]\n\n"
                "## Validation Rules\n\n"
                "1. Education credentials are never altered.\n"
                "2. Achievement text comes from this library only.\n",
                encoding="utf-8",
            )
            cl.write_text(
                "## Resume Changelog\n\n"
                "| Library Entry # | Achievement | Why Selected |\n"
                "|----------------|-------------|-------------|\n"
                "| #1 | Built 40 systems, saving $10M annually | Required |\n"
                "| #2 | Cited rule mistakenly parsed before | Required |\n",
                encoding="utf-8",
            )
            res = audit_resume_changelog(lib, cl)
            self.assertFalse(res.passed)
            self.assertEqual(res.library_ids, {1})
            self.assertEqual(res.missing_ids, [2])
            flagged_metrics = {c.metric for c in res.ungrounded_claims}
            self.assertIn("40", flagged_metrics)
            self.assertIn("$10M", flagged_metrics)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(["audit-changelog", "--library", str(lib), "--changelog", str(cl)])
            self.assertEqual(rc, 1)
            out = buf.getvalue()
            self.assertIn("#2", out)
            self.assertIn("line 5", out)
            self.assertIn("40", out)
            self.assertIn("$10M", out)

    def test_fault23_metric_normalization_and_multi_entry_pooling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "experience-library.md"
            cl = Path(tmp) / "changelog.md"
            lib.write_text(
                "## Work Experience\n\n"
                "**#1** Scaled platform to 10,000 users and saved $1.5M in 2024.\n"
                "**#2** Cut runtime 40% with 3x throughput and 15+ playbooks.\n",
                encoding="utf-8",
            )
            cl.write_text(
                "## Resume Changelog\n\n"
                "1. | #1 | Scaled to 10000 users, saving $1.5m (in 2025) | Matched |\n"
                "- | Entries #1, #2 | 10000 users, $1.5 million saved, 40 % faster, 3X throughput, 15 playbooks | Pooled |\n",
                encoding="utf-8",
            )
            res = audit_resume_changelog(lib, cl)
            self.assertTrue(res.passed, f"Unexpected failures: missing={res.missing_ids}, claims={res.ungrounded_claims}")
            self.assertEqual(res.cited_ids, {1, 2})

            # Inflating 15 -> 15+ must fail!
            lib_no_plus = Path(tmp) / "lib2.md"
            cl_plus = Path(tmp) / "cl2.md"
            lib_no_plus.write_text("## Work Experience\n\n**#1** Built 15 automations.\n", encoding="utf-8")
            cl_plus.write_text("| #1 | Built 15+ automations | Required |\n", encoding="utf-8")
            self.assertFalse(audit_resume_changelog(lib_no_plus, cl_plus).passed)

            # 4 vs 40 and 4% vs 40% must fail!
            lib_small = Path(tmp) / "lib3.md"
            cl_big = Path(tmp) / "cl3.md"
            lib_small.write_text("## Work Experience\n\n**#1** Reduced errors by 4% across 4 teams.\n", encoding="utf-8")
            cl_big.write_text("| #1 | Reduced errors by 40% across 40 teams | Required |\n", encoding="utf-8")
            bad = audit_resume_changelog(lib_small, cl_big)
            self.assertFalse(bad.passed)
            self.assertEqual({c.metric for c in bad.ungrounded_claims}, {"40%", "40"})

    def test_fault23_ignores_non_citation_tokens_urls_and_code_spans(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "experience-library.md"
            cl = Path(tmp) / "changelog.md"
            lib.write_text("## Work Experience\n\n**#1** Shipped automation pipeline.\n", encoding="utf-8")
            cl.write_text(
                "| #1 | Shipped pipeline | PR #42, Issue #77, Ranked #1, color: #333, hex #121318, `#99` |\n"
                "See [docs](https://example.com/guide#88) and https://example.com/jobs/999#55.\n"
                "```markdown\n"
                "| #777 | Example only |\n"
                "```\n",
                encoding="utf-8",
            )
            res = audit_resume_changelog(lib, cl)
            self.assertTrue(res.passed, f"Unexpected failure: missing={res.missing_ids}, claims={res.ungrounded_claims}")
            self.assertEqual(res.cited_ids, {1})

    def test_written_numbers_and_canonical_metric_equivalence(self) -> None:
        # Direct canonicalization checks (typed keys, exact Decimal scaling, no double extraction)
        self.assertEqual(_extract_metrics("1.5 million dollars"), [("1.5 million dollars", "currency:1500000")])
        self.assertEqual(_extract_metrics("Saved $500K and 10M USD"), [("$500K", "currency:500000"), ("10M USD", "currency:10000000")])
        self.assertEqual(_extract_metrics("$0.5 million"), [("$0.5 million", "currency:500000")])
        self.assertEqual(_extract_metrics("500k dollars"), [("500k dollars", "currency:500000")])
        self.assertEqual(_extract_metrics("500,000 dollars"), [("500,000 dollars", "currency:500000")])
        self.assertEqual(_extract_metrics("five hundred thousand dollars"), [("five hundred thousand dollars", "currency:500000")])
        self.assertEqual(_extract_metrics("half a million dollars"), [("half a million dollars", "currency:500000")])
        self.assertEqual(_extract_metrics("a quarter million"), [("a quarter million", "number:250000")])
        self.assertEqual(_extract_metrics("a million"), [("a million", "number:1000000")])
        self.assertEqual(_extract_metrics("a billion"), [("a billion", "number:1000000000")])
        self.assertEqual(_extract_metrics("a thousand"), [("a thousand", "number:1000")])
        self.assertEqual(_extract_metrics("one point five million dollars"), [("one point five million dollars", "currency:1500000")])
        self.assertEqual(_extract_metrics("40%"), [("40%", "percent:40")])
        self.assertEqual(_extract_metrics("40 percent"), [("40 percent", "percent:40")])
        self.assertEqual(_extract_metrics("forty percent"), [("forty percent", "percent:40")])
        self.assertEqual(_extract_metrics("3x"), [("3x", "multiplier:3")])
        self.assertEqual(_extract_metrics("3-fold"), [("3-fold", "multiplier:3")])
        self.assertEqual(_extract_metrics("threefold"), [("threefold", "multiplier:3")])
        self.assertEqual(_extract_metrics("3 times"), [("3 times", "multiplier:3")])
        self.assertEqual(_extract_metrics("three times"), [("three times", "multiplier:3")])
        self.assertEqual(_extract_metrics("forty systems"), [("forty", "number:40")])
        self.assertEqual(_extract_metrics("10k"), [("10k", "number:10000")])
        self.assertEqual(_extract_metrics("15+"), [("15+", "number:15+")])
        self.assertEqual(_extract_metrics("2000+ users"), [("2000+", "number:2000+")])
        self.assertEqual(_extract_metrics("in 2024"), [])
        self.assertEqual(_extract_metrics("one of the teams on a new system, first, second, third, once, zero-dependency"), [])
        self.assertEqual(_extract_metrics("Built twenty-five workflows"), [("twenty-five", "number:25")])
        self.assertEqual(
            _extract_metrics("Saved ten million dollars and $1.5M"),
            [("ten million dollars", "currency:10000000"), ("$1.5M", "currency:1500000")],
        )
        self.assertEqual(_extract_metrics("ten million+ dollars"), [("ten million+ dollars", "currency:10000000+")])

        with tempfile.TemporaryDirectory() as tmp:
            def _run(lib_body: str, cl_body: str):
                lp = Path(tmp) / "lib.md"
                cp = Path(tmp) / "cl.md"
                lp.write_text(f"## Work Experience\n\n{lib_body}\n", encoding="utf-8")
                cp.write_text(f"{cl_body}\n", encoding="utf-8")
                return audit_resume_changelog(lp, cp)

            # Equivalent currency forms: $500K vs $500,000 / five hundred thousand dollars / $0.5M / 500k dollars / half a million dollars
            for equiv in ("$500,000", "five hundred thousand dollars", "$0.5M", "$0.5 million", "500k dollars", "500,000 dollars", "half a million dollars"):
                res = _run("**#1** Saved $500K.", f"| #1 | Saved {equiv} | Matched |")
                self.assertTrue(res.passed, f"Expected $500K to ground {equiv!r}: {res.ungrounded_claims}")

            # Equivalent currency forms: $1.5M vs $1,500,000 / 1.5 million dollars / one point five million dollars
            for equiv in ("$1,500,000", "1.5 million dollars", "one point five million dollars"):
                res = _run("**#1** Saved $1.5M.", f"| #1 | Saved {equiv} | Matched |")
                self.assertTrue(res.passed, f"Expected $1.5M to ground {equiv!r}: {res.ungrounded_claims}")

            # Fabrication firewall MUST catch written-out numbers
            res_10m = _run("**#1** Managed 4 systems.", "| #1 | Saved ten million dollars | Bad |")
            self.assertFalse(res_10m.passed)
            self.assertEqual([c.metric for c in res_10m.ungrounded_claims], ["ten million dollars"])

            res_40 = _run("**#1** Managed 4 systems.", "| #1 | Led forty systems | Bad |")
            self.assertFalse(res_40.passed)
            self.assertEqual([c.metric for c in res_40.ungrounded_claims], ["forty"])

            # Non-quantitative prose must NOT false-positive
            res_prose = _run("**#1** Managed 4 systems.", "| #1 | Worked with one of the teams on a new system | Ok |")
            self.assertTrue(res_prose.passed, f"Unexpected false positive: {res_prose.ungrounded_claims}")

            res_prose2 = _run("**#1** Managed 4 systems.", "| #1 | First zero-dependency rollout completed once across the org | Ok |")
            self.assertTrue(res_prose2.passed, f"Unexpected false positive: {res_prose2.ungrounded_claims}")

            # Percent equivalence and mismatch
            res_pct_ok = _run("**#1** Cut latency 40%.", "| #1 | Cut latency forty percent | Matched |")
            self.assertTrue(res_pct_ok.passed, f"Unexpected failure: {res_pct_ok.ungrounded_claims}")
            res_pct_bad = _run("**#1** Cut latency 40%.", "| #1 | Cut latency fifty percent | Bad |")
            self.assertFalse(res_pct_bad.passed)
            self.assertEqual([c.metric for c in res_pct_bad.ungrounded_claims], ["fifty percent"])

            # Multiplier equivalence
            for equiv in ("three times", "3 times", "3-fold", "threefold"):
                res_mult = _run("**#1** Improved throughput 3x.", f"| #1 | Improved throughput {equiv} | Matched |")
                self.assertTrue(res_mult.passed, f"Expected 3x to ground {equiv!r}: {res_mult.ungrounded_claims}")

            # Cross-kind mismatch (percent vs number vs currency) must fail
            self.assertFalse(_run("**#1** Cut latency 40%.", "| #1 | Led 40 systems | Bad |").passed)
            self.assertFalse(_run("**#1** Saved $10M.", "| #1 | Reached 10M users | Bad |").passed)

            # Directional + on currency and numbers
            self.assertTrue(_run("**#1** Saved $500K+.", "| #1 | Saved $500,000 | Matched |").passed)
            self.assertFalse(_run("**#1** Saved $500K.", "| #1 | Saved $500,000+ | Bad |").passed)

    def test_parse_discovery_queue_fixes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            q = Path(tmp) / "discovery-queue.md"
            q.write_text(
                "### [Job Title] -- [Company Name]\n"
                "- **URL:** https://template.example/job\n"
                "- **Date Found:** 2026-12-01\n"
                "- **Light Fit:** [WATCHLIST] Placeholder should not leak.\n\n"
                "### Senior Builder -- NoLeakCorp\n"
                "- **URL:** [Apply Here](https://noleak.example/jobs/1)\n"
                "- **Date Found:** 2026-12-10\n\n"
                "### [WATCHLIST] AI Architect -- WatchCo\n"
                "- **URL:** <https://watchco.example/careers/9>\n"
                "- **Date Found:** 2026-12-09\n\n"
                "## Notes\n"
                "- **URL:** https://should-not-overwrite.example/bad\n"
                "- **Light Fit:** [WATCHLIST] Should not bleed into previous item.\n",
                encoding="utf-8",
            )
            items = parse_discovery_queue(q, today=date(2026, 12, 11), ttl_days=7)
            self.assertEqual(len(items), 2)

            # First real item must NOT inherit date, url, or watchlist from skipped [Job Title] placeholder!
            self.assertEqual(items[0].heading, "Senior Builder -- NoLeakCorp")
            self.assertEqual(items[0].url, "https://noleak.example/jobs/1")
            self.assertEqual(items[0].date_found, date(2026, 12, 10))
            self.assertFalse(items[0].is_watchlist)
            self.assertFalse(items[0].is_stale)

            # Second real item detects [WATCHLIST] in heading, parses <url>, and stops at ## Notes boundary!
            self.assertEqual(items[1].heading, "[WATCHLIST] AI Architect -- WatchCo")
            self.assertEqual(items[1].url, "https://watchco.example/careers/9")
            self.assertTrue(items[1].is_watchlist)

    def test_tracker_encoding_and_check_workspace_validations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "ws"
            init_workspace(work, user_name="Taylor", repo_root=REPO_ROOT)

            # UTF-8 BOM (Excel export) with valid row, malformed date, unquoted comma shift, non-HTTP URL, empty company
            tracker_bom = (
                "company,title,track,status,fit_verdict,date_discovered,date_evaluated,date_applied,date_interview_scheduled,next_follow_up_date,url,notes\n"
                "Acme,Lead,A,applied,Strong Fit,2026-12-01,2026-12-02,2026-12-03,,2026-12-10,https://acme.example/1,ok\n"
                ",Ops Mgr,A,   ,Worth a Shot,12/01/2026,,,2026-1-5,,ftp://bad.example/2,bad row\n"
                "CommaCo,Role, Inc,A,applied,Pass,2026-12-01,,, ,2026-12-10,https://comma.example/3,shifted\n"
            )
            (work / "tracker.csv").write_bytes(tracker_bom.encode("utf-8-sig"))

            summary = summarize_pipeline(work, today=date(2026, 12, 11))
            # Whitespace-only status must bucket under "unknown", never ""
            self.assertIn("unknown", summary["by_status"])
            self.assertNotIn("", summary["by_status"])

            chk = check_workspace(work, today=date(2026, 12, 11))
            joined_errs = "\n".join(chk.errors)
            self.assertIn("malformed date_discovered date '12/01/2026'", joined_errs)
            self.assertIn("malformed date_interview_scheduled date '2026-1-5'", joined_errs)
            self.assertIn("non-HTTP(S) listing URL: ftp://bad.example/2", joined_errs)
            self.assertIn("row 3 (?)", joined_errs)
            self.assertIn("extra column(s) from unquoted comma(s)", joined_errs)

            # {{CITY, STATE}} placeholder in experience-library.md must be flagged
            joined_warns = "\n".join(chk.warnings)
            self.assertIn("{{CITY, STATE}}", joined_warns)

            # cp1252 fallback (Excel legacy CSV)
            tracker_cp1252 = (
                "company,title,track,status,fit_verdict,date_discovered,date_evaluated,date_applied,date_interview_scheduled,next_follow_up_date,url,notes\n"
                "CaféCorp,Ops Lead,A,applied,Strong Fit,2026-12-01,,, ,2026-12-10,https://cafe.example/1,naïve note — test\n"
            )
            (work / "tracker.csv").write_bytes(tracker_cp1252.encode("cp1252"))
            s2 = summarize_pipeline(work, today=date(2026, 12, 11))
            self.assertEqual(s2["tracker_total"], 1)

    def test_cli_status_and_followups_fail_cleanly_on_missing_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing_dir = Path(tmp) / "does-not-exist"

            for cmd in (["status", "--dir", str(missing_dir)], ["followups", "--dir", str(missing_dir)]):
                err = io.StringIO()
                with redirect_stderr(err):
                    rc = main(cmd)
                self.assertEqual(rc, 1)
                self.assertIn("not found", err.getvalue().lower())

            # Existing dir without tracker.csv -> followups exits 1
            empty_dir = Path(tmp) / "empty"
            empty_dir.mkdir()
            err = io.StringIO()
            with redirect_stderr(err):
                rc = main(["followups", "--dir", str(empty_dir)])
            self.assertEqual(rc, 1)
            self.assertIn("tracker.csv not found", err.getvalue().lower())

    def test_review_fixes_regex_ascii_boundaries_and_separators(self) -> None:
        # 1. re.ASCII prevents Unicode casefold crash on Turkish dotless ı
        self.assertEqual(_extract_metrics("$5 m\u0131llion"), [("$5", "currency:5")])

        # 2a. Currency boundary rejects "$100Mbps" instead of extracting currency:100
        self.assertEqual(_extract_metrics("$100Mbps"), [])
        self.assertEqual(_extract_metrics("100Mbps"), [])
        self.assertEqual(_extract_metrics("$100.5.6"), [])
        # Legitimate trailing punctuation still parses
        self.assertEqual(_extract_metrics("$100, saved $500K."), [("$100", "currency:100"), ("$500K", "currency:500000")])

        # 2b. Malformed thousands separators must not truncate "$1,2345" -> "$1,234"
        self.assertEqual(_extract_metrics("$1,2345"), [])
        self.assertEqual(_extract_metrics("$1,234,56"), [])
        self.assertEqual(_extract_metrics("1,2345%"), [])
        self.assertEqual(_extract_metrics("1,2345x"), [])
        self.assertEqual(_extract_metrics("1,2345k"), [])
        self.assertEqual(_extract_metrics("$1,234, then saved"), [("$1,234", "currency:1234")])
        self.assertEqual(_extract_metrics("$1,234.56"), [("$1,234.56", "currency:1234.56")])

        # 2c. Leading dot parses as 0.x (not percent:5 or multiplier:5, and not dropped)
        self.assertEqual(_extract_metrics(".5%"), [(".5%", "percent:0.5")])
        self.assertEqual(_extract_metrics(".5x"), [(".5x", "multiplier:0.5")])
        self.assertEqual(_extract_metrics("0.5%"), [("0.5%", "percent:0.5")])
        self.assertEqual(_extract_metrics("0.5x"), [("0.5x", "multiplier:0.5")])

        # 2d. Numeric multipliers preserve trailing '+'
        self.assertEqual(_extract_metrics("3x+"), [("3x+", "multiplier:3+")])
        self.assertEqual(_extract_metrics("3X+"), [("3X+", "multiplier:3+")])
        self.assertEqual(_extract_metrics("3 times+"), [("3 times+", "multiplier:3+")])
        self.assertEqual(_extract_metrics("3-fold+"), [("3-fold+", "multiplier:3+")])

    def test_review_fixes_scales_and_t_sql_regression(self) -> None:
        # 3a. Single-letter scale must not bridge whitespace or allow trailing hyphen
        self.assertEqual(_extract_metrics("5 T-SQL"), [("5", "number:5")])
        self.assertEqual(_extract_metrics("3 T-shirts"), [("3", "number:3")])
        self.assertEqual(_extract_metrics("5T-SQL"), [])
        self.assertEqual(_extract_metrics("3T-shirts"), [])
        self.assertEqual(_extract_metrics("10 m"), [("10", "number:10")])

        # 3b. MM, mn, bn scales (attached or space-separated for word-like scales)
        self.assertEqual(_extract_metrics("$10MM"), [("$10MM", "currency:10000000")])
        self.assertEqual(_extract_metrics("$10 mn"), [("$10 mn", "currency:10000000")])
        self.assertEqual(_extract_metrics("$10bn"), [("$10bn", "currency:10000000000")])
        self.assertEqual(_extract_metrics("10MM users"), [("10MM", "number:10000000")])
        self.assertEqual(_extract_metrics("2.5 bn"), [("2.5 bn", "number:2500000000")])
        self.assertEqual(_extract_metrics("10 mn USD"), [("10 mn USD", "currency:10000000")])

        # 3c. "5 hundred" and chained "5 hundred thousand"
        self.assertEqual(_extract_metrics("5 hundred employees"), [("5 hundred", "number:500")])
        self.assertEqual(_extract_metrics("5 hundred thousand"), [("5 hundred thousand", "number:500000")])
        self.assertEqual(_extract_metrics("$5 hundred thousand"), [("$5 hundred thousand", "currency:500000")])
        self.assertEqual(_extract_metrics("5 hundred thousand dollars"), [("5 hundred thousand dollars", "currency:500000")])
        self.assertEqual(_extract_metrics("5 hundred million"), [("5 hundred million", "number:500000000")])

    def test_review_fixes_article_compounds_and_fractional_phrases(self) -> None:
        # 4a. Article-prefixed compound numbers
        self.assertEqual(_extract_metrics("a hundred and fifty"), [("a hundred and fifty", "number:150")])
        self.assertEqual(_extract_metrics("a thousand five hundred dollars"), [("a thousand five hundred dollars", "currency:1500")])
        self.assertEqual(
            _extract_metrics("a million two hundred thousand dollars"),
            [("a million two hundred thousand dollars", "currency:1200000")],
        )
        self.assertEqual(_extract_metrics("a hundred and fifty percent"), [("a hundred and fifty percent", "percent:150")])
        self.assertEqual(_extract_metrics("a new system"), [])

        # 4b. "and a half" fractional word phrases
        self.assertEqual(
            _extract_metrics("three and a half million dollars"),
            [("three and a half million dollars", "currency:3500000")],
        )
        self.assertEqual(_extract_metrics("two and a half thousand"), [("two and a half thousand", "number:2500")])
        self.assertEqual(_extract_metrics("one and a half million"), [("one and a half million", "number:1500000")])
        self.assertEqual(_extract_metrics("five and a half percent"), [("five and a half percent", "percent:5.5")])

    def test_review_fixes_sentinel_masking_scientific_and_multiplier_verbs(self) -> None:
        # 5. Sentinel masking prevents word numbers merging across removed numeric/date/ref spans
        self.assertEqual(_extract_metrics("twenty 2024 five-star"), [("twenty", "number:20"), ("five", "number:5")])
        self.assertEqual(
            _extract_metrics("twenty 2026-01-01 five"),
            [("twenty", "number:20"), ("five", "number:5")],
        )
        self.assertEqual(
            _extract_metrics("ten PR #42 million dollars"),
            [("ten", "number:10"), ("million dollars", "currency:1000000")],
        )

        # 8a. Scientific notation (skip hex/IDs)
        self.assertEqual(_extract_metrics("1.5e6"), [("1.5e6", "number:1500000")])
        self.assertEqual(_extract_metrics("2e5"), [("2e5", "number:200000")])
        self.assertEqual(_extract_metrics("1.5E+6"), [("1.5E+6", "number:1500000")])
        self.assertEqual(_extract_metrics("1.5e-2"), [("1.5e-2", "number:0.015")])
        self.assertEqual(_extract_metrics("2e5+"), [("2e5+", "number:200000+")])
        self.assertEqual(_extract_metrics("a1e6"), [])
        self.assertEqual(_extract_metrics("0x1e6"), [])
        self.assertEqual(_extract_metrics("commit 3e5f8"), [])
        self.assertEqual(_extract_metrics("1e1000"), [("1e1000", "number:1e1000")])

        # 8b. Unambiguous standalone multiplier verbs
        self.assertEqual(_extract_metrics("Doubled throughput"), [("Doubled", "multiplier:2")])
        self.assertEqual(_extract_metrics("tripled output"), [("tripled", "multiplier:3")])
        self.assertEqual(_extract_metrics("quadrupled ARR"), [("quadrupled", "multiplier:4")])
        self.assertEqual(_extract_metrics("redoubled efforts"), [])
        self.assertEqual(_extract_metrics("doubled-down on quality"), [])
        self.assertEqual(_extract_metrics("double-checked logs"), [])

    def test_review_fixes_backtick_bypass_and_year_unit_nouns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            def _run(lib_body: str, cl_body: str):
                lp = Path(tmp) / "lib.md"
                cp = Path(tmp) / "cl.md"
                lp.write_text(f"## Work Experience\n\n{lib_body}\n", encoding="utf-8")
                cp.write_text(f"{cl_body}\n", encoding="utf-8")
                return audit_resume_changelog(lp, cp)

            # 6. Inline backtick code spans must NOT hide ungrounded metrics
            res_bt = _run("**#1** Saved $50k annually.", "Saved `$500k` annually (#1)")
            self.assertFalse(res_bt.passed)
            self.assertEqual([c.metric for c in res_bt.ungrounded_claims], ["$500k"])

            # Backticked `#42` must still NOT be parsed as a citation ID
            res_bt_id = _run("**#1** Fixed bug.", "| #1 | Fixed `#42` bug |")
            self.assertTrue(res_bt_id.passed, f"Unexpected failure: {res_bt_id.missing_ids}, {res_bt_id.ungrounded_claims}")
            self.assertEqual(res_bt_id.cited_ids, {1})

            # 7. Years immediately preceding countable unit nouns must be audited
            self.assertFalse(_run("**#1** Served 100 users.", "| #1 | Served 2026 users |").passed)
            self.assertFalse(_run("**#1** Processed 50 records.", "| #1 | Processed 1999 records |").passed)
            self.assertTrue(_run("**#1** Served 2,026 users.", "| #1 | Served 2026 users |").passed)

            # Bare years without countable unit nouns stay skipped
            res_yr = _run("**#1** Shipped tool.", "| #1 | Shipped in 2026 (2024) across 2022-2024 |")
            self.assertTrue(res_yr.passed, f"Unexpected failure: {res_yr.ungrounded_claims}")

            # 3x+ inflation must be caught against 3x
            self.assertFalse(_run("**#1** Improved speed 3x.", "| #1 | Improved speed 3x+ |").passed)
            self.assertTrue(_run("**#1** Improved speed 3x+.", "| #1 | Improved speed 3x |").passed)

            # Multiplier verb equivalence with numeric multipliers
            self.assertTrue(_run("**#1** Improved speed 2x.", "| #1 | Doubled speed |").passed)
            self.assertTrue(_run("**#1** Improved speed 3x.", "| #1 | Tripled speed |").passed)
            self.assertTrue(_run("**#1** Improved speed 4x.", "| #1 | Quadrupled speed |").passed)
            self.assertFalse(_run("**#1** Improved speed 2x.", "| #1 | Tripled speed |").passed)

            # Scientific notation equivalence
            self.assertTrue(_run("**#1** Processed 1.5M rows.", "| #1 | Processed 1.5e6 rows |").passed)

            # Fractional phrase equivalence
            self.assertTrue(_run("**#1** Saved $3.5M.", "| #1 | Saved three and a half million dollars |").passed)
            self.assertTrue(_run("**#1** Built 2,500 workflows.", "| #1 | Built two and a half thousand workflows |").passed)

    def test_round2_fixes_unicode_ws_currency_hyphens_mm_sci_dot_and_doubled(self) -> None:
        # 2. Unicode whitespace normalization (preserves offsets and line breaks)
        self.assertEqual(_extract_metrics("25\u00a0%"), [("25 %", "percent:25")])
        self.assertEqual(_extract_metrics("$5\u00a0million"), [("$5 million", "currency:5000000")])
        self.assertEqual(_extract_metrics("25\u202f%\n$5\u00a0M"), [("25 %", "percent:25"), ("$5 M", "currency:5000000")])

        # 3a. Currency spaced scales and hyphenated financial metrics/ranges
        self.assertEqual(_extract_metrics("$5 M"), [("$5 M", "currency:5000000")])
        self.assertEqual(_extract_metrics("$5 m"), [("$5 m", "currency:5000000")])
        self.assertEqual(_extract_metrics("5 M dollars"), [("5 M dollars", "currency:5000000")])
        self.assertEqual(_extract_metrics("$5k-$10k"), [("$5k", "currency:5000"), ("$10k", "currency:10000")])
        self.assertEqual(_extract_metrics("$10M-ARR"), [("$10M", "currency:10000000")])
        self.assertEqual(_extract_metrics("$2M-dollar"), [("$2M-dollar", "currency:2000000")])
        self.assertEqual(_extract_metrics("$5M-plus"), [("$5M", "currency:5000000")])
        self.assertEqual(_extract_metrics("$5m-yr"), [("$5m", "currency:5000000")])
        self.assertEqual(_extract_metrics("$5b-scale"), [("$5b", "currency:5000000000")])
        self.assertEqual(_extract_metrics("**$5M**"), [("$5M", "currency:5000000")])
        self.assertEqual(_extract_metrics("`$5M`"), [("$5M", "currency:5000000")])

        # 3b. Non-currency hyphenated ranges & T-* false-positive guards
        self.assertEqual(_extract_metrics("5 T-SQL"), [("5", "number:5")])
        self.assertEqual(_extract_metrics("3 T-shirts"), [("3", "number:3")])
        self.assertEqual(_extract_metrics("5T-bars"), [])
        self.assertEqual(_extract_metrics("10T-cells"), [])
        self.assertEqual(_extract_metrics("5T-lymphocytes"), [])
        self.assertEqual(_extract_metrics("2T-rex"), [])
        self.assertEqual(_extract_metrics("10k-plus"), [("10k", "number:10000")])
        self.assertEqual(_extract_metrics("10k-20k"), [("10k", "number:10000"), ("20k", "number:20000")])
        self.assertEqual(_extract_metrics("10M-user"), [("10M", "number:10000000")])
        self.assertEqual(_extract_metrics("50k-line"), [("50k", "number:50000")])
        self.assertEqual(_extract_metrics("10k-row"), [("10k", "number:10000")])

        # 4. Millimeters vs millions: case-insensitive mm only in currency contexts
        self.assertEqual(_extract_metrics("5 mm"), [("5", "number:5")])
        self.assertEqual(_extract_metrics("5mm"), [])
        self.assertEqual(_extract_metrics("5 Mm"), [("5", "number:5")])
        self.assertEqual(_extract_metrics("10 MM users"), [("10 MM", "number:10000000")])
        self.assertEqual(_extract_metrics("$10mm"), [("$10mm", "currency:10000000")])
        self.assertEqual(_extract_metrics("$10MM"), [("$10MM", "currency:10000000")])
        self.assertEqual(_extract_metrics("10mm USD"), [("10mm USD", "currency:10000000")])

        # 5. Scientific notation: huge exponent guard + canonical sentinel + $-prefixed
        huge_exp = "9" * 4301
        self.assertEqual(_extract_metrics(f"1e{huge_exp}"), [(f"1e{huge_exp}", f"number:1e{huge_exp}")])
        self.assertEqual(_extract_metrics("1e101"), [("1e101", "number:1e101")])
        self.assertEqual(_extract_metrics("1.5e-200"), [("1.5e-200", "number:1.5e-200")])
        self.assertEqual(_extract_metrics("1.50E+200"), [("1.50E+200", "number:1.5e200")])
        self.assertEqual(_extract_metrics("$1e6"), [("$1e6", "currency:1000000")])
        self.assertEqual(_extract_metrics("$1.5e6+"), [("$1.5e6+", "currency:1500000+")])
        self.assertEqual(_extract_metrics("USD 1e6"), [("USD 1e6", "currency:1000000")])
        self.assertEqual(_extract_metrics("$1e101"), [("$1e101", "currency:1e101")])
        self.assertEqual(_extract_metrics("1e00000000000000000005"), [("1e00000000000000000005", "number:100000")])

        # 6. Leading-dot decimals in pct and mult (reject double/chained dots)
        self.assertEqual(_extract_metrics(".5% lift and .5X+ boost"), [(".5%", "percent:0.5"), (".5X+", "multiplier:0.5+")])
        self.assertEqual(_extract_metrics(".5 times and .5-fold"), [(".5 times", "multiplier:0.5"), (".5-fold", "multiplier:0.5")])
        self.assertEqual(_extract_metrics("..5%"), [])
        self.assertEqual(_extract_metrics("1.2.5%"), [])
        self.assertEqual(_extract_metrics("foo.5x"), [])

        # 7. Idiom guard for "doubled"
        self.assertEqual(_extract_metrics("Doubled down on test coverage"), [])
        self.assertEqual(_extract_metrics("Doubled as team lead"), [])
        self.assertEqual(_extract_metrics("Doubled back to fix regression"), [])
        self.assertEqual(_extract_metrics("Doubled over laughing"), [])
        self.assertEqual(_extract_metrics("Doubled up on reviews"), [])
        self.assertEqual(_extract_metrics("Doubled\u00a0down on QA"), [])
        self.assertEqual(_extract_metrics("Doubled, then tripled"), [("Doubled", "multiplier:2"), ("tripled", "multiplier:3")])
        self.assertEqual(_extract_metrics("Doubled down 2x"), [("2x", "multiplier:2")])

        # 8. "served a thousand users" + leading-marker stripping & firewall check
        self.assertEqual(_extract_metrics("served a thousand users"), [("a thousand", "number:1000")])
        self.assertEqual(
            _extract_metrics("1. | \x00\x00 | served a thousand users |", strip_leading_marker=True),
            [("a thousand", "number:1000")],
        )
        with tempfile.TemporaryDirectory() as tmp:
            lp = Path(tmp) / "lib.md"
            cp = Path(tmp) / "cl.md"
            lp.write_text("## Work Experience\n\n**#1** Served 1,000 users and improved coverage.\n", encoding="utf-8")
            cp.write_text(
                "1. | #1 | Served a thousand users and doubled down on test coverage |\n"
                "2. | #1 | Processed 1e101 records |\n",
                encoding="utf-8",
            )
            res = audit_resume_changelog(lp, cp)
            self.assertFalse(res.passed)
            self.assertEqual([c.metric for c in res.ungrounded_claims], ["1e101"])

    def test_round4_codex_and_claude_fixes(self) -> None:
        # 1. Currency scale denylist allows typographic punctuation and blocks $15 t-shirts / $5 b/c
        self.assertEqual(_extract_metrics("Raised \u201c$5M\u201d seed"), [("$5M", "currency:5000000")])
        self.assertEqual(_extract_metrics("$5M\u2026"), [("$5M", "currency:5000000")])
        self.assertEqual(_extract_metrics("$5M(ARR)"), [("$5M", "currency:5000000")])
        self.assertEqual(_extract_metrics("$5M&A"), [("$5M", "currency:5000000")])
        self.assertEqual(_extract_metrics("$5M/yr"), [("$5M", "currency:5000000")])
        self.assertEqual(_extract_metrics("$15 t-shirts"), [("$15", "currency:15")])
        self.assertEqual(_extract_metrics("saved $5 b/c of X"), [("$5", "currency:5")])

        # 2. Hyphenated technical/dimension compounds must not become magnitudes
        self.assertEqual(_extract_metrics("Delivered 4K-resolution video"), [])
        self.assertEqual(_extract_metrics("ran the 100m-dash"), [])
        self.assertEqual(_extract_metrics("a 5m-long cable"), [])

        # 3. Scientific notation percentages keep percent kind
        self.assertEqual(_extract_metrics("Reduced errors by 1e-3%"), [("1e-3%", "percent:0.001")])
        self.assertEqual(_extract_metrics("Boosted 1.5e1 percent+"), [("1.5e1 percent+", "percent:15+")])

        # 4. Canonical scientific keys for equivalent mantissa/exponent, zero, precision, and huge exponents
        self.assertEqual(_extract_metrics("1e101")[0][1], _extract_metrics("10e100")[0][1])
        self.assertEqual(_extract_metrics("1e201")[0][1], _extract_metrics("10e200")[0][1])
        self.assertEqual(_extract_metrics("0e999"), [("0e999", "number:0")])
        self.assertEqual(_extract_metrics("0e500"), [("0e500", "number:0")])
        self.assertEqual(_extract_metrics("0e5"), [("0e5", "number:0")])
        self.assertEqual(_extract_metrics("10e" + "9" * 4301), [("10e" + "9" * 4301, "number:1e1" + "0" * 4301)])
        self.assertEqual(_extract_metrics("1" + "0" * 1001 + "e-1000")[0][1], "number:10")
        self.assertEqual(_extract_metrics("1" + "0" * 1000 + "e-1000")[0][1], "number:1")
        self.assertEqual(_extract_metrics("0." + "0" * 1999 + "1e1000")[0][1], "number:1e-1000")
        self.assertEqual(_extract_metrics("0." + "0" * 1999 + "1e-1000")[0][1], "number:1e-3000")
        self.assertEqual(_extract_metrics("0." + "0" * 949 + "1e1000")[0][1], _extract_metrics("1e50")[0][1])
        self.assertNotEqual(
            _extract_metrics("1234567890123456789012345678901e200")[0][1],
            _extract_metrics("1234567890123456789012345678900e200")[0][1],
        )
        # Newline must not bridge currency scale letter; Unicode horizontal spaces still work
        self.assertEqual(_extract_metrics("Budget $5\nM&A team formed"), [("$5", "currency:5")])
        self.assertEqual(_extract_metrics("Annual revenue was $5 M/yr"), [("$5 M", "currency:5000000")])
        self.assertEqual(_extract_metrics("Salary $120 k/yr"), [("$120 k", "currency:120000")])
        self.assertEqual(_extract_metrics("Paid $5 M&A filing fees"), [("$5", "currency:5")])
        self.assertEqual(_extract_metrics("$5\u202fM and $5\u2009M"), [("$5 M", "currency:5000000"), ("$5 M", "currency:5000000")])
        # Huge exponent (> default Emax=999999) must not raise decimal.Overflow
        huge_1m = "1e" + "9" * 1_000_001
        self.assertEqual(_extract_metrics(huge_1m), [(huge_1m, f"number:{huge_1m}")])

        # 5. Real doubling claims with "over" and "as" stay extracted while idioms stay suppressed
        self.assertEqual(_extract_metrics("Revenue doubled over three years"), [("doubled", "multiplier:2"), ("three", "number:3")])
        self.assertEqual(_extract_metrics("Revenue doubled over two quarters"), [("doubled", "multiplier:2"), ("two", "number:2")])
        self.assertEqual(_extract_metrics("Revenue doubled as demand increased"), [("doubled", "multiplier:2")])
        self.assertEqual(_extract_metrics("Revenue doubled as the company expanded"), [("doubled", "multiplier:2")])
        self.assertEqual(_extract_metrics("Revenue doubled as team productivity improved"), [("doubled", "multiplier:2")])
        self.assertEqual(_extract_metrics("Sales doubled as a result of the campaign"), [("doubled", "multiplier:2")])
        self.assertEqual(_extract_metrics("Revenue doubled as the market grew"), [("doubled", "multiplier:2")])
        self.assertEqual(_extract_metrics("Throughput doubled as cache hit rate improved"), [("doubled", "multiplier:2")])
        self.assertEqual(_extract_metrics("Revenue doubled as engineer headcount grew"), [("doubled", "multiplier:2")])
        self.assertEqual(_extract_metrics("Revenue doubled as team member count grew"), [("doubled", "multiplier:2")])
        self.assertEqual(_extract_metrics("Revenue doubled as the sales manager expanded distribution."), [("doubled", "multiplier:2")])
        self.assertEqual(_extract_metrics("Revenue doubled as the software engineer improved performance."), [("doubled", "multiplier:2")])
        self.assertEqual(_extract_metrics("Revenue doubled as the customer support specialist reduced churn."), [("doubled", "multiplier:2")])
        self.assertEqual(_extract_metrics("Throughput doubled as the cache hit rate improved."), [("doubled", "multiplier:2")])
        self.assertEqual(_extract_metrics("Revenue doubled as the engineer headcount grew."), [("doubled", "multiplier:2")])
        self.assertEqual(_extract_metrics("Output doubled as the team member count grew."), [("doubled", "multiplier:2")])
        self.assertEqual(_extract_metrics("Deploys doubled as the lead time fell."), [("doubled", "multiplier:2")])
        self.assertEqual(_extract_metrics("ARR doubled as the CTO rebuilt the stack."), [("doubled", "multiplier:2")])
        self.assertEqual(_extract_metrics("Doubled over laughing"), [])
        self.assertEqual(_extract_metrics("Doubled as team lead"), [])
        self.assertEqual(_extract_metrics("Doubled as a team lead"), [])
        self.assertEqual(_extract_metrics("Doubled as a project manager"), [])
        self.assertEqual(_extract_metrics("Doubled as product owner"), [])
        self.assertEqual(_extract_metrics("Doubled as a software engineer."), [])
        self.assertEqual(_extract_metrics("Doubled as a UX designer."), [])
        self.assertEqual(_extract_metrics("Doubled as a scrum master."), [])
        self.assertEqual(_extract_metrics("Doubled as a business analyst."), [])
        self.assertEqual(_extract_metrics("Doubled as a customer support specialist."), [])
        self.assertEqual(_extract_metrics("Doubled as a designer."), [])
        self.assertEqual(_extract_metrics("Doubled as a developer."), [])
        self.assertEqual(_extract_metrics("Doubled as a researcher."), [])
        self.assertEqual(_extract_metrics("Doubled as a writer."), [])
        self.assertEqual(_extract_metrics("Doubled as the director"), [])
        self.assertEqual(_extract_metrics("He doubled as a software engineer and PM"), [])
        self.assertEqual(_extract_metrics("Doubled as lead engineer"), [])
        self.assertEqual(_extract_metrics("I doubled as a project manager across three teams"), [("three", "number:3")])
        self.assertEqual(_extract_metrics("I doubled as a mentor throughout the internship"), [])
        self.assertEqual(_extract_metrics("Doubled as interim senior product manager"), [])
        self.assertEqual(_extract_metrics("Doubled as tech lead when the manager left"), [])


if __name__ == "__main__":
    unittest.main()
