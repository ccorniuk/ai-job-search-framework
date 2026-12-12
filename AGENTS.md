# Repository Guide (`ai-job-search-framework`)

`ai-job-search-framework` is a cross-agent job search operating system pairing three portable skills (`job-discovery`, `job-evaluator`, `resume-tailor`) with a zero-dependency Python companion CLI (`job-search`).

## Operating Rules

- **Zero runtime dependencies:** Keep `src/job_search_framework/` strictly Python standard library so anyone can install and validate workspaces anywhere.
- **Fabrication firewall:** Never weaken the Experience Library single-source rule, immutable education rule, or mandatory resume changelog verification (`job-search audit-changelog`).
- **Host-agnostic skills:** Keep `skills/*/SKILL.md` portable across Antigravity, Claude Code, Claude Cowork, OpenAI Codex, and ChatGPT Projects.

## Verification

- Run tests: `python -m unittest discover -s tests -v`
- Validate skills: `python -m skill_lint . --strict`
