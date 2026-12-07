# What Mirror depends on

Mirror runs on your computer with Python's standard library and has no network code. It still depends on a few things it does not control. This page lists each one and what happens if it fails or changes.

## Outside services

| What | Used for | If it fails or goes away |
|---|---|---|
| **GitHub: the repository and releases** (github.com/nicopalazzo/mirror) | Downloading the zip, `git clone`, and the skill installs (`git clone … ~/.claude/skills/mirror`) | New installs and updates are not possible. A copy already on your computer keeps working: Mirror never checks for updates. |
| **GitHub as a plugin marketplace** (`claude plugin marketplace add nicopalazzo/mirror`) | Installing and updating the Claude Code plugin | Installs and updates fail. An installed plugin runs from Claude Code's cached copy and keeps working. The Codex plugin is installed from a local folder (`codex plugin marketplace add .`), so it does not use GitHub after download. |
| **GitHub Actions** (`.github/workflows/test.yml`) | Running the tests on macOS, Windows and Linux for each push and pull request | Changes are not tested on Windows or Linux before they are merged. You can still run the tests yourself: `python3 -m unittest discover -s tests -v`. Nothing changes for people using Mirror. |
| **Tally feedback form** (the "Tried Mirror? Tell me what happened" link in the report footer, `mirror_core/report_template.html`) | Optional feedback | The link opens only if you click it, and Mirror sends nothing to it. If Tally is down, the link shows an error page; the report itself is not affected. It is the one external URL the report's content policy allows. |
| **python.org** (named in `mirror.py` and the four launchers) | A download hint shown only when Python is missing or too old | Text only; Mirror never contacts it. If the address changes, the hint points to a dead page and you need to find Python another way. |

## Log formats of the AI tools

Mirror reads log files that Claude Code, Codex and Cursor write for themselves. None of them promises a stable format. If one changes, Mirror does not crash: each reader skips any line it cannot parse. The failure is quiet, so this is how it shows:

| Tool and files | Reader | If the format changes |
|---|---|---|
| Claude Code: `~/.claude/projects/*/*.jsonl` | `read_claude` in `mirror_core/readers.py` | Fewer or no Claude Code messages are counted. `day` may say "No AI activity found". Quick approvals and change sizes can drop if only the reply or tool fields change. |
| Codex: `~/.codex/sessions/**/rollout-*.jsonl` and `~/.codex/archived_sessions` | `read_codex` | Same: fewer or no Codex messages or actions. |
| Cursor: `~/.cursor/projects/*/agent-transcripts/*/*.jsonl` | `read_cursor` | Same: fewer or no Cursor messages. Cursor already has no reply times, so only message counts are at stake. |
| Hook input from Claude Code and Codex (the prompt passed to the nudge hook) | `hook_main` in `mirror_core/nudge.py` | The nudge, welcome-back line and evening limit stop firing. The hook never blocks your prompt when it fails (`test_hook_never_raises`). |
| A tool moves its log folder | `claude_files`, `codex_files`, `cursor_files` | That tool shows 0 session files. Use `--claude-dir`, `--codex-dir` or `--cursor-dir` to point Mirror at the new folder. |

**How to tell:** run `python3 mirror.py doctor`. It prints, per tool, how many session files it found and how many of your messages it parsed (numbers only, no text). Session files with 0 parsed messages mean the format has probably changed. Days already counted stay in the numbers-only ledger (`~/.mirror/days.jsonl`), so past weeks in the report are not lost while a reader is broken.

## Local, not outside

The **Coanda band** is another plugin on your computer, not a service. It shares two files with Mirror in `~/.mirror` ([docs/BAND-CONTRACT-v1.md](docs/BAND-CONTRACT-v1.md)). If it stops writing its heartbeat, or its file is broken, Mirror shows the full nudge in the chat, as without a band.
