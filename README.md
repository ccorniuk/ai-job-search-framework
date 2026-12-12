# AI Job Search Framework

A structured, cross-agent job search operating system built to work across **Antigravity**, **Claude Code**, **Claude Desktop (Cowork)**, **OpenAI Codex**, and **ChatGPT Projects**. It coordinates multi-source discovery, fit scorecards, tailored resume generation with fabrication safeguards, and pipeline tracking.

Three purpose-built agent skills, a scoring rubric, a single-source Experience Library, a mandatory changelog audit trail, and an optional zero-dependency Python companion CLI work together so invented claims never end up on your resume.

## What It Does

**Discovery** -- Scans Indeed, Google Jobs, and LinkedIn on every run, deduplicates across sources, applies light filtering against your scoring rubric, and populates a discovery queue with a 7-day TTL. Supports company watchlists for direct career-page scans.

**Evaluation** -- Takes a job posting (queue entry, URL, or pasted text) and builds a Fit Scorecard: skills match percentage tied to library entry numbers, gap surfacing, red-flag assessment, company research, track assignment, and positioning angle. Gaps become a conversation rather than a guess.

**Resume Tailoring** -- Selects and reorders achievements strictly from your Experience Library based on the scorecard's track assignment, mirrors JD terminology only where truthful, and outputs a `.docx` paired with a mandatory changelog documenting every selection, exclusion, and phrasing adjustment. That changelog is your fabrication firewall.

**Pipeline Tracking & Deterministic Checks** -- CSV pipeline tracker updated at every stage transition, backed by a zero-dependency `job-search` CLI for one-command workspace setup, overdue follow-up alerts, 7-day queue checks, and automated changelog entry verification.

## Architecture

The system supports parallel search tracks (e.g., "Marketing Ops" and "AI Operations") defined in `scoring-rubric.md`. Each track carries its own target titles, keywords, and positioning strategy, which `resume-tailor` uses to decide which experience leads.

```text
scoring-rubric.md          -- Search parameters, comp floor, red flags, deal-breakers
experience-library.md      -- Single source of truth for all resume content
discovery-queue.md         -- Active results (7-day TTL)
discovery-overflow.md      -- Adjacent roles outside core parameters
company-watchlist.md       -- Companies to scan directly every run
tracker.csv                -- Pipeline state
applications/
  [company-name]/
    scorecard.md            -- Fit evaluation
    resume-draft-v1.docx    -- Tailored resume
    cover-letter-v1.docx    -- Cover letter (on request)
    supplemental-questions.md
```

Three portable skills drive the workflow:

- `skills/job-discovery/SKILL.md` -- Automated multi-source scanning with deduplication and overflow routing
- `skills/job-evaluator/SKILL.md` -- Fit scorecard generation with gap surfacing and company research
- `skills/resume-tailor/SKILL.md` -- Achievement selection, truthful JD language mirroring, and changelog-audited `.docx` production

## Key Design Decisions

**No fabrication, ever.** Every bullet on a tailored resume traces back to a numbered entry in `experience-library.md`. If an achievement is absent from the library, it stays off the resume, and the mandatory changelog gives you a full paper trail for every adjustment.

**Education is immutable.** Credentials are copied verbatim from the Experience Library every time: no added years, no substituted institutions.

**Gap surfacing is a conversation.** When a JD asks for something outside the library, the evaluator stops and asks: "Real gap, or missing from the library?" If you have the experience, you add it to the library; otherwise it remains flagged.

**The rubric controls search behavior.** Target titles, comp floors, red-flag keywords, and location rules live in `scoring-rubric.md` rather than inside skill instructions.

**All three sources run every scan.** Indeed, Google Jobs, and LinkedIn each surface roles the others miss, so discovery runs all three unless a source hits a technical failure.

## Cross-Platform Setup

This repository uses a three-layer cross-agent layout (validated in CI with [`skill-lint`](https://github.com/ccorniuk/skill-lint)):

| Host | Where to Install `skills/*` | Project Instructions |
| :--- | :--- | :--- |
| **Antigravity** | `~/.gemini/config/skills/` (or `.agents/skills/`) | Workspace root / `AGENTS.md` |
| **Claude Code** | `~/.claude/skills/` (or `.claude/skills/`) | `CLAUDE.md` |
| **Claude Desktop (Cowork)** | Claude Settings > Customize > Skills | Paste `PROJECT-INSTRUCTIONS.md` into Project instructions |
| **OpenAI Codex** | `~/.codex/skills/` (or `.agents/skills/`) | `AGENTS.md` |
| **ChatGPT Projects** | Upload `skills/*/SKILL.md` + templates to Project files | Paste `PROJECT-INSTRUCTIONS.md` into Project instructions |

### Fast Setup (Optional Zero-Dependency CLI)

Requires Python 3.10+ (zero third-party packages):

```bash
pip install git+https://github.com/ccorniuk/ai-job-search-framework.git

# 1. Scaffold templates + configured PROJECT-INSTRUCTIONS.md in one command
job-search init --name "Your Name" --dir ./my-job-search

# 2. Check pipeline counts, stale 7-day queue items, and overdue follow-ups
job-search status --dir ./my-job-search
job-search followups --dir ./my-job-search
job-search check --dir ./my-job-search

# 3. Fabrication-firewall check: verify every #N entry in a changelog exists in your library
job-search audit-changelog \
  --library ./my-job-search/experience-library.md \
  --changelog ./my-job-search/applications/acme/changelog.md
```

> **Prefer zero CLI?** You can still copy `templates/` manually and follow the step-by-step prompts inside [`SETUP-GUIDE.md`](SETUP-GUIDE.md).

## Usage

Once configured, drive the workflow in natural language:

| Command | What Happens |
| :--- | :--- |
| "Run discovery" / "Scan for jobs" | Executes full discovery protocol across all sources |
| "What's in the queue?" | Summarizes active discovery results |
| "Evaluate this" / [paste JD] | Produces a Fit Scorecard |
| "Go" / "Build the resume" | Generates tailored resume from Experience Library + changelog |
| "Cover letter" | Produces a cover letter for the current application |
| "Tracker status" | Summarizes pipeline state |
| "Any follow-ups due?" | Scans for overdue `next_follow_up_date` rows |
| "Prep me for [company]" | Runs interview preparation workflow |

## Customization

Personalize four core files as your search evolves:

- Define as many parallel **tracks** in `scoring-rubric.md` as your career spans (most people run one or two).
- Update **comp floors, red flags, and deal-breakers** in `scoring-rubric.md` as market feedback comes in.
- Expand `experience-library.md` whenever gap surfacing uncovers undocumented achievements.
- Maintain `company-watchlist.md` with target organizations from your network for direct career-page scans.

## File Reference

| File | Purpose |
| :--- | :--- |
| `SETUP-GUIDE.md` | Step-by-step onboarding guide with interactive setup prompts |
| `PROJECT-INSTRUCTIONS.md` | Master instructions for Claude/ChatGPT Projects or workspace setup |
| `src/job_search_framework/` | Optional zero-dependency companion CLI (`job-search`) |
| `skills/job-discovery/SKILL.md` | Multi-source discovery scan protocol |
| `skills/job-evaluator/SKILL.md` | Fit scorecard & gap surfacing protocol |
| `skills/resume-tailor/SKILL.md` | Resume, changelog, cover letter, and supplemental protocol |
| `templates/experience-library.md` | Template for documenting verified work history |
| `templates/scoring-rubric.md` | Template for search parameters and preferences |
| `templates/tracker.csv` | Pipeline tracker with column headers |
| `templates/discovery-queue.md` | Discovery results queue |
| `templates/discovery-overflow.md` | Overflow results for adjacent roles |
| `templates/company-watchlist.md` | Target companies to check every run |

## Contributing

Issues and PRs welcome. Extensions for interview prep, networking trackers, or salary negotiation fit naturally as additional skills under `skills/`.

## License

MIT. See [LICENSE](LICENSE).

## Author

Built by [Cameron Corniuk](https://www.linkedin.com/in/cameron-corniuk).
