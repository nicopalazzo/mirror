# Decisions

Why Mirror is built the way it is. Each entry says what was picked, why, and where that is written down. Dates come from the commit that made the change (`git log`). When no reason is written anywhere, the entry says "reason not recorded" instead of guessing.

## Standard library only, no network code (26 Sep 2026)

- **Picked:** Python standard library only, nothing to install, and no networking or command-running imports anywhere in the source.
- **Why:** Mirror reads logs that hold your messages, pasted secrets and other people's information. The threat model lists "the author or a later contributor" making the code send data as a risk; a rule in the code that a test enforces is the protection. Nothing to install also means nothing to download.
- **Enforced by:** test `test_no_network_or_exec_code`, which scans every file in `mirror_core/`, `scripts/` and `mirror.py` and fails if a forbidden import appears. It has been there since the first commit.
- **Source:** first commit (`ddc5489`, "Standard library only, no network code"); `THREAT-MODEL.md`, "Who Mirror is designed against".

## Message text is dropped the moment it is read (26 Sep 2026)

- **Picked:** each message is labelled by rules as it is read; only its type and length are kept. Project paths become short hashes.
- **Why:** the threat model rates session logs as highly sensitive. If no text is kept, no record, report or share card can contain it.
- **Enforced by:** test `test_readers_return_no_message_text_or_paths`.
- **Source:** commit `1afaba1`; `THREAT-MODEL.md`.

## Local data in `~/.mirror` and reports in `~/Mirror` (26 Sep 2026)

- **Picked:** settings, notes and numbers in `~/.mirror` (or `$MIRROR_HOME`); report pages in a visible `~/Mirror` folder in your home folder.
- **Why:** reports go in `~/Mirror`, not Documents or Desktop, because iCloud and OneDrive often sync those. A visible folder can be found in Finder or Explorer. `forget` removes only Mirror's own report files there, never other files you keep in it. Why the settings folder is hidden (`.mirror`): reason not recorded.
- **Source:** commit `f3af8d2`; `README.md`, "Your data never leaves your computer".

## Consent version, asked again when the reading changes (26 Sep 2026)

- **Picked:** the first-run notice lists every folder Mirror reads, and carries a version number. When Mirror started reading Cursor chats, the version went from 1 to 2, so everyone who agreed before was asked again.
- **Why:** consent is tied to what Mirror reads. A new folder means a new question.
- **Not bumped (22 Nov 2026)** for the ledger and markers: Mirror reads nothing new, both files sit in the folder the notice already names, and the ledger holds the same numbers the report pages already store. Mirror prints one line the first time it creates the ledger instead.
- **Source:** commit `d96552a`; `CONSENT_VERSION` in `mirror.py`; `THREAT-MODEL.md`, "Consent changes when the reading changes" and "The ledger and markers".

## Nudges off by default, and backing off when ignored (26 Sep 2026)

- **Picked:** the nudge does nothing until you type `/mirror:on`. Each ignored nudge doubles the wait before the next one (up to 8 times). After 3 ignored nudges in a row, Mirror steps back for a day and says so once. Claude cannot turn it on, snooze it or start a check: only you can, by typing the command.
- **Why:** the design follows the just-in-time adaptive intervention framework (Nahum-Shani et al. 2018), which includes "provide nothing" as an option, cited in `mirror_core/nudge.py`. Why off by default rather than on: reason not recorded beyond "off until the user opts in".
- **Enforced by:** tests `test_off_by_default_intro_once`, `test_ignored_nudges_back_off_then_step_back`, `test_manifest_hook_and_skills`.
- **Source:** commit `f08e165`; the docstring at the top of `mirror_core/nudge.py`.

## The nudge blocks one prompt instead of adding a note (26 Sep 2026)

- **Picked:** when a nudge fires, the hook holds that one message and shows one line; your message stays in the input box and Enter sends it.
- **Why:** Claude Code did not display a hook's `systemMessage` to the user (tested 26 Sep 2026), so blocking was the only direct way to reach the user.
- **Source:** `mirror_core/nudge.py`; `CHANGELOG.md`, 0.1.0.

## PolyForm Noncommercial licence (9 Oct 2026)

- **Picked:** PolyForm Noncommercial 1.0.0, replacing MIT.
- **Why:** "Keeps commercial rights with the author while allowing personal, educational and other noncommercial use" (commit message).
- **Source:** commit `81b6028`; `LICENSE`.

## Band contract with Coanda: one writer per file, atomic writes (22 Nov 2026)

- **Picked:** Mirror and the Coanda band share two files in `~/.mirror`. Mirror writes only `nudge-now.json`; Coanda writes only `band.json`. Every write goes to a temp file first, then a rename. Mirror falls back to the full nudge in the chat whenever the band is missing, stale, broken or from another session.
- **Why:** so the band can show the nudge with its exact wording and buttons, without rebuilding it. Why one writer per file and atomic writes in particular: reason not recorded. The threat model notes that the `~/.mirror` folder is the trust boundary.
- **Enforced by:** test `test_this_module_never_writes_band_json` and the tests listed in `THREAT-MODEL.md`, "Band contract v1".
- **Source:** commits `5d3d5e4` (0.4.1 heartbeat) and `34d5770` (0.6.0 contract); [docs/BAND-CONTRACT-v1.md](docs/BAND-CONTRACT-v1.md).

## Python 3.9 or newer (19 Nov 2026)

- **Picked:** Mirror needs Python 3.9 or newer. CI tests 3.9, 3.11 and 3.13 on macOS and Windows, and 3.11 and 3.13 on Linux.
- **Why:** the CI image for Linux (Ubuntu 26.04) has no Python 3.8 or 3.9 builds, so 3.8 was dropped and the minimum set to match the tested versions.
- **Source:** commit `c73c703`; `.github/workflows/test.yml`.

## `research/` is kept out of Git (date not recorded)

- **Picked:** the `research/` folder (design drafts, test sheets, labelling scripts) is listed in the local Git exclude file and has never been committed.
- **Why:** it holds private design notes, and nothing in it is needed to run Mirror or to understand what it does. This reason comes from the owner and is recorded here for the first time. Note: the 0.4.0 changelog entry names `research/MIRROR-WELCOME-BACK-DRAFT.md`, which is therefore not in the public repository.
- **Source:** `git log -- research` is empty.
