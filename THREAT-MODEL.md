# Mirror threat model

Covers Mirror 0.6.0 (first written for 0.1, updated with each release since). It says who Mirror protects against, what each protection is, and what it does not cover. If a claim here is not backed by a test or a command you can run, treat it as a claim, not a guarantee.

## What is being protected

| Asset | How sensitive |
|---|---|
| **Your session logs** (Claude Code, Codex, Cursor) | High. They hold your messages, pasted secrets, client and colleague names, and other people's information. |
| **Numbers Mirror derives** (counts, percentages, active minutes) | Low. |
| **Your notes** (the optional answer to "does this match your day?") and **markers** (`mirror.py mark`) | Medium. They are your own words. |
| **The numbers-only ledger** (`~/.mirror/days.jsonl`) | Low to medium. Numbers only, but a longer history of your habits (hours of the day, active minutes) than the logs keep. |

## Who Mirror is designed against

| Actor | What could go wrong | Protection |
|---|---|---|
| **The author or a later contributor** | The code starts sending data, or reads more than it should | No networking libraries or command-running calls are allowed in the source. A test scans every file and fails if one appears. |
| **Someone tampering with the copy you receive** | A modified Mirror reads or sends more | The code is short and readable (start with `mirror_core/readers.py`). Compare against the GitHub repo. |
| **Your AI provider**, when you run Mirror through the `mirror` skill | It sees what Mirror prints in the chat | Mirror prints numbers and questions only, never your messages. The skill asks your permission first and offers a terminal alternative. |
| **Other apps or people on the computer** | They read what Mirror stored | Mirror stores numbers and your notes in `~/.mirror`, and report pages in `~/Mirror`. `forget` deletes both (only Mirror's own `mirror-*.html` files in `~/Mirror`). Malware that already has your user rights could read your logs directly, so Mirror adds little to that risk. |
| **Whoever you share numbers with** | Numbers identify you or reveal habits | The share card holds numbers only, notes are excluded unless you add `--include-note`, and Mirror sends nothing by itself. Sending is your decision. |
| **Your employer or a client** | Your logs contain their confidential information | Mirror reads logs locally and keeps no message text. Check your employer's rules before running it on a work computer. |
| **A facilitator collecting team cards** (team mirror) | Holds everyone's card in one folder, so could look at single cards or guess who sent which | A team card (`share-card --json`) carries five rounded numbers, a period length, an ISO week and the Mirror version: no name, user, host, tool, project hash, session id, day, note or message count. `team` refuses under 5 cards, hides any number with fewer than 5 values, shows only the median and middle half, and never the lowest or highest card, a rank or a list. File names are never printed or written. The script in `docs/TEAM-RETRO.md` asks the facilitator to share the summary, not the folder, and to delete the cards after the retro. Mirror cannot stop someone opening a card file by hand. |
| **A manager asking everyone for their card** (team mirror) | Cards used to judge or rank people, or people feeling they cannot say no | Each person makes and hands over their own card; Mirror sends nothing. `explain team`, the team page and the retro script all say the numbers are not for judging anyone. No per-person view exists: `--mine` shows your own placement only on your computer and writes nothing. Mirror cannot stop pressure to hand over a card; saying no is the protection, and the script says a card is optional. |

## The protections, and how to check each one

| Protection | How to verify |
|---|---|
| No networking or command-running code | `python3 -m unittest discover -s tests -v`, test `test_no_network_or_exec_code` |
| Opens only session files (`*.jsonl`), never credentials, settings, MCP configuration, canvases or Cursor subagent transcripts | Same suite, test `test_only_session_files_are_opened`, which plants decoy files |
| **Message text is dropped as soon as it is read.** Each message is labelled by simple rules, then only its type and length are kept. Project folders and paths become short hashes. | Test `test_readers_return_no_message_text_or_paths` |
| **Code the AI wrote is dropped as soon as it is counted.** For each file change (Claude Code `Write`, `Edit`, `MultiEdit`, `NotebookEdit`; Codex `apply_patch`), Mirror reads the change's text in memory, counts its lines, and keeps only that number (`Action.lines`). The report shows medians and shares per size group, never a single change. Cursor changes are not counted. | Test `test_code_text_is_not_kept` plants a marker in Claude and Codex changes and checks it is on no record |
| Reports and share cards contain no message text | Tests `test_report_is_offline_and_has_no_prompt_text`, `test_share_card_has_numbers_only` |
| The double-click launchers (`Mirror.command`, `Mirror.bat`) only run `mirror.py` and fetch nothing | Test `test_launchers_exist_and_do_not_fetch_anything`; CI also runs each launcher on Windows, macOS and Linux |
| The HTML report cannot load anything from the internet | The report carries a strict content policy; a test checks it and allows one external URL only: the feedback link in the footer, a plain link that opens only if the reader clicks it |
| Works with the network switched off | On macOS: `sandbox-exec -p '(version 1)(allow default)(deny network*)' python3 mirror.py day --yes` |
| First-run consent, and full removal | `mirror.py forget`; test `test_forget` |
| A team card holds numbers only, and a card with any extra field (a name, say) is refused | Tests `test_card_from_fixtures_and_consent`, `test_validation_rejects_unwanted_data` |
| `team` refuses under 5 cards and writes nothing; a number with fewer than 5 values is hidden | Tests `test_four_cards_write_nothing`, `test_missing_number_is_suppressed` |
| The team page, text and summary show medians and middle halves only: no lowest or highest card, no names, no file names, nothing loaded from the internet | Test `test_outputs_only_ranges_and_skips_names` |
| `team --mine` prints your placement in the terminal and writes no file | Test `test_mine_folder_and_summary_write_nothing` |
| `forget` also removes `mirror-team-*` files in `~/Mirror` | Test `test_forget_team_reports_only` |
| The ledger holds an allowlist of count fields only: no message text, no project hashes, no session ids, no model names | Test `test_ledger_holds_numbers_only` |
| Days still in the logs are recomputed; the ledger only fills days the logs lost, and says which rules counted them | Tests `test_days_still_in_the_logs_are_recomputed`, `test_ledger_keeps_days_the_logs_lost` |
| Markers are shown back in your report but never in the share card | Test `test_markers_never_in_share_card` |
| `forget` deletes the ledger and the markers | Test `test_forget_deletes_ledger_and_markers` |
| `ledger off` stops writing and reading the ledger (reports use log days only); `ledger forget` deletes that file only | Test `test_ledger_off_stops_reading_and_writing_and_forget_deletes_only_it` |

## The weekly guess (`mirror_core/guess.py`)

`report` asks one question in the terminal at the start of a new week, before it builds the page. It reads nothing new: the count comes from the same labelled numbers as the rest of the report.

| Protection | How to verify |
|---|---|
| `~/.mirror/guess.json` holds a setting and, per week, the week, your guess and the count: numbers only, never message text. A skip stores the week alone | Tests `test_state_holds_two_numbers_per_week_and_no_text`, `test_enter_skips_silently_and_is_not_asked_again_that_week` |
| Asked only in a terminal, at most once a week, never on the same open as the first-run quiz. Runs without a terminal (`/mirror:report`, launchers in test mode) ask nothing and store nothing | Tests `test_asks_once_a_week_and_the_page_shows_the_gap`, `test_never_on_the_same_open_as_the_first_run_quiz`, `test_not_asked_without_a_terminal_and_nothing_stored` |
| `mirror.py guess off` stops it; `forget` deletes the file with the rest of `~/.mirror` | Test `test_guess_off_stops_the_question_and_forget_deletes_it` |
| The report shows the gap and past gaps, with no score, streak or verdict | Test `test_no_score_streak_or_verdict_in_the_words` |

The report page now contains your past guesses next to the counts. Like your notes, they are yours: send the share card (which does not include them), not the report file.

## The nudge plugin (Claude Code)

| Protection | How to verify |
|---|---|
| The hook reads only the prompt Claude Code passes it and Mirror's own files in `~/.mirror`; it opens no log file | `mirror_core/nudge.py`, function `on_prompt` |
| The prompt is labelled and dropped; `~/.mirror/nudge.json` holds counts, times, session ids, settings and a 0/1 flag per recent message (question or pushback, or not) only | Test `test_state_holds_no_prompt_text` |
| Off until you type `/mirror:on`; `/mirror:off` stops it | Tests `test_off_by_default_intro_once`, `test_off_stops_everything` |
| Claude cannot turn nudges on or off, snooze or start a check by itself | Every Claude Code plugin skill that changes a setting or runs a check (`check`, `on`, `off`, `snooze`, `status`, `report`, `limit`, `stop`) sets `disable-model-invocation: true`; test `test_manifest_hook_and_skills`. The Codex skills do the same with `allow_implicit_invocation: false` in each `agents/openai.yaml`; the Codex plugin test checks it. The one exception is `echo` (below) |
| The `echo` skill (Claude Code plugin only) is the one skill Claude can load without you typing a command, on purpose: it is meant to load before Claude proposes a step that is hard to undo. It runs `mirror.py nudge status`, which only reads `~/.mirror/nudge.json` and prints counts and settings, and then asks Claude to end its proposal by asking you for a detail from the plan. It cannot change a setting, turn nudges on or off, or read a log | Read `plugins/mirror-claude/skills/echo/SKILL.md`; no test checks how often Claude loads it |
| The nudge line is shown to you as a `systemMessage`; the hook runs synchronously because an async hook's message goes to Claude instead | Same test checks the hook is not async |
| A broken hook never blocks your prompt | Test `test_hook_never_raises`; 5-second timeout in `hooks.json` |
| Backs off when ignored, and steps back for a day after 3 ignored nudges | Test `test_ignored_nudges_back_off_then_step_back` |
| The band handover (0.4.1) reads one more file, `~/.mirror/band.json`, and only when a nudge fires. Mirror never writes it: a band above the prompt does, with session ids and times only. With a heartbeat under 60 seconds old for this session, the nudge still holds the message, but the chat shows a short pointer to the band. A missing, stale, broken or other-session file gives the full nudge. No message text is read from or written to it | `mirror_core/nudge.py`, function `band_present`; test `test_band_present_shortens_the_reason_but_still_blocks` |

### Band contract v1 (0.6.0)

Mirror and a band above the prompt (Coanda) share two files in `~/.mirror` (or `$MIRROR_HOME`), one writer each, every write atomic (temp file, then rename). The contract is [docs/BAND-CONTRACT-v1.md](docs/BAND-CONTRACT-v1.md); this table is Mirror's side.

| Protection | How to verify |
|---|---|
| `nudge-now.json` is written only by Mirror, only when a nudge is shown to you (not when held back), and removed when that nudge closes. Fields: `v`, `session_id`, `at`, `text`, `ask`, `shown_in`, `buttons`. `text` and `ask` are the nudge's own fixed wording (counts included), already localised; no message text of yours goes in | Tests `test_nudge_now_carries_every_field`, `test_action_copy_wording_is_exact`, `test_ratio_rule_text`, `test_wording_is_localised_for_codex`, `test_held_back_nudge_writes_nothing`, `test_file_removed_when_the_nudge_closes`, `test_state_and_file_hold_no_prompt_text` |
| `shown_in` is `"band"` only when the band's heartbeat for this session is under 60 seconds old; then the chat gets only the pointer line. Any other case: `"chat"` and the full nudge | Tests `test_shown_in_follows_band_present`, `test_hook_pointer_matches_shown_in` |
| The pending nudge carries the `session_id` it was shown in. Only that session's next message closes or labels it; another session's message does neither | Test `test_pending_nudge_belongs_to_its_session` |
| `band.json` is read-only for Mirror. It reads `sessions` (heartbeat) and `answers` (the last button per session) at each hook call | Test `test_this_module_never_writes_band_json` |
| An answer is applied only when its session is the pending nudge's session, its `button` is one of `check`, `send`, `snooze`, `dismiss`, `off`, and its `at` is at or after the nudge's `at`. Mirror records the applied `at` in `nudge.json` (`answers_applied`), so one answer is applied once | Tests `test_an_answer_is_never_applied_twice`, `test_answer_for_another_session_or_before_the_nudge_is_ignored`, `test_bad_answers_are_ignored` |
| `send` is recorded exactly as `sent_anyway` and does not double the cooldown. `dismiss` is recorded as `dismissed` and changes no cooldown. `check`, `snooze` and `off` act as the typed commands. An answer can only close the nudge, snooze or turn Mirror off: it can never turn Mirror on or change a setting | Tests `test_sent_anyway_is_exact_with_no_cooldown_doubling`, `test_dismissed_closes_without_touching_the_cooldown`, `test_check_closes_pending`, `test_snooze_and_off_act_as_their_commands`, `test_hook_applies_the_answer_before_the_next_message` |
| `v` is accepted when missing (0.4.1 bands) or `1`. Any other `v`, a broken file or a file that is not an object counts as no band: the full nudge goes to the chat and no answer is applied | Tests `test_v_is_accepted_and_a_file_without_v_too`, `test_answers_in_a_file_with_an_unknown_version_are_ignored` |

What this does not cover: anything on the band's side, and anyone who can write to your `~/.mirror` folder can press a button for you. They could already edit `nudge.json` itself, so the folder is the trust boundary.

`mirror.py forget` deletes the whole `~/.mirror` folder (or `$MIRROR_HOME`), so it also deletes `band.json`, the file Coanda writes, and `nudge-now.json`. This is the one case where Mirror removes a file it does not write. Coanda rewrites its heartbeat every 30 seconds while its band is shown, so the file comes back if Coanda is still running. See `mirror_core/store.py`, function `forget`.

The welcome-back line (`mirror_core/welcome.py`, called from the same hook) adds these:

| Protection | How to verify |
|---|---|
| It reads only the clock and the prompt the hook receives; `~/.mirror/welcome.json` holds times, counts and settings, never message text | Test `test_state_holds_no_prompt_text` (welcome) |
| Off until you type `/mirror:on`; `/mirror:off` stops it, `/mirror:snooze` pauses it | Tests `test_off_by_default`, `test_snooze_and_off`, `test_nudge_on_and_off_drive_the_welcome` |
| It never opens the report for you and holds your message once; Enter sends it unchanged | Test `test_offers_first_prompt_of_a_new_week_once`; the line only names the `/mirror:report` command |
| At most one offer a week; 3 skipped offers pause it for 30 days | Tests `test_long_gap_inside_a_week_does_not_offer_twice`, `test_three_skips_in_a_row_pause_for_a_month` |
| A fault in it never stops the nudge or your prompt | `hook_main` catches errors around it; test `test_hook_never_raises` |

The evening limit (`mirror_core/limit.py`, 0.5.0, called from the same hook after the welcome-back line) adds these:

| Protection | How to verify |
|---|---|
| It reads only the clock and the prompt the hook receives; `~/.mirror/limit.json` holds the time you set, dates, clock times and one word per evening (carried on, stopped, no message after it), never message text | Test `test_state_holds_no_prompt_text` (EveningLimit) |
| Off until you set a time yourself (`mirror.py limit set 19:00` or `/mirror:limit`); `/mirror:off` turns it off, and `/mirror:on` brings it back only if you had set one | Tests `test_off_by_default_and_parse`, `test_mirror_off_and_on_drive_the_limit`; both skills set `disable-model-invocation: true` |
| It holds one message per evening and never stops you: Enter sends it unchanged, and `/mirror:stop` only records that you stopped | Tests `test_holds_once_past_the_limit_then_carried_on`, `test_stop_and_left_are_recorded` |
| A fault in it never stops the nudge or your prompt | `hook_main` catches errors around it; test `test_hook_blocks_with_the_limit_line` |
| `/mirror:limit` asks Claude to run `mirror.py limit set HH:MM` with the time you typed; Claude converts it, so check the line it runs | Read `plugins/mirror-claude/skills/limit/SKILL.md` |

Not verified yet: whether Claude also sees the `systemMessage` line (the docs say it is shown to the user and do not say it is added to context). Check in a live session before relying on it.

A hook runs with your user rights outside Claude Code's sandbox, on every prompt. Installing from a marketplace added as a **local folder** runs the files in that folder as they are; installing from the GitHub marketplace runs a cached, versioned copy that only changes when you update.

## Session drift (0.6.0)

How your messages change by minutes into a working stretch (a stretch is one session with no gap over 30 minutes) and by hour of day. It is shown in `week` and in the report. It reads no new file and no new field: it uses the time, label and length that Mirror already keeps for each message. What is new is that message length is now printed, as a median.

| Protection | How to verify |
|---|---|
| Only pooled counts are printed: messages, how many asked or pushed back, the median length in characters, and quick approvals, per part of a stretch and per hour. Never message text, project names or paths | Test `test_drift_week_and_report_have_no_message_text` |
| A part or hour with fewer than 5 messages shows no share and no median, so a single message's length is not shown on its own | Test `test_drift_hides_cells_with_fewer_than_5` |
| Nothing new is stored: the numbers are worked out from the logs each time and live only in the printed text and the report page | `mirror_core/drift.py` writes no file; `mirror.py` passes the result straight to `week_text` and `render_html.build` |
| No score, no threshold, no advice; the `explain drift` entry carries a "cannot tell" line and no practice | Test `test_explain_drift_reveals_only` |

## What Mirror does not protect

- **Your logs stay on disk as the AI tools wrote them.** Mirror does not redact, move or delete them. Claude Code removes old sessions on its own schedule.
- **Text exists briefly in memory** while one line of a log is parsed and labelled. Since the change-size count, this includes the code in each AI file change, which can hold secrets the AI wrote; only its line count is kept. Files are read one line at a time, never loaded whole. A crash dump or swap file could still capture that instant.
- **Malware or another user with your rights** can read the logs without Mirror.
- **Windows is covered by automated tests, not by an OS-level network block.** The macOS command above is the only enforcement check we have; on Windows and Linux you rely on the code and the tests.
- **Labels are rough.** On one person's 154 hand-labelled messages, the rules matched the exact label 58% of the time and got question-or-pushback against the rest right 86% of the time (an earlier, smaller check on 93 messages gave about 70%). Do not use Mirror's output to judge a person, and do not let anyone else use it to judge you.
- **Cloud sync.** `~/Mirror` is deliberately outside Documents and Desktop, which iCloud and OneDrive often sync. If you have set up sync for your whole home folder, the reports will sync too.
- **The report page contains your notes and markers** (it shows them back to you). Send the share card, not the report file.
- **The launchers are unsigned.** Your computer warns you the first time; that is expected and the only way to know they are unmodified is to compare with the GitHub repo.
- **The share card is your choice.** If you paste it into a chat or send it, whoever receives it sees those numbers.
- **A team range can still point at someone.** With 5 cards, the median and the edges of the middle half are each one person's (rounded) number. People who know each other's work may guess. Mirror cannot tell whether one person sent two cards or edited a card.
- **Team numbers rest on rough labels** (86% agreement for question-or-pushback against the rest, on one person's messages), and comparing people adds that error up. Do not use the team page to judge anyone.

## Consent changes when the reading changes

The first-run notice lists every folder Mirror reads. When Mirror started reading Cursor chats, the consent version went from 1 to 2, so everyone who had agreed before is asked again. Test `test_untimed_approval_is_not_counted_as_quick` and `test_no_text_kept` cover the Cursor reader.

## The ledger and markers (stored, not read)

The ledger (`~/.mirror/days.jsonl`) and markers (`~/.mirror/marks.jsonl`) add two stored files and no new reading. The consent version stays at 2, for three reasons: the consent rule is tied to what Mirror reads, and that is unchanged; both files sit in `~/.mirror`, the folder the notice already names; and the ledger holds the same per-day numbers every report page already stores in `~/Mirror`. The notice now names both, and Mirror prints one line the first time it creates the ledger, so people who agreed before are told too.

What it does not cover:
- **A longer history on disk.** Before, Claude Code's cleanup limited how far back anyone with access to your account could see your habits. The ledger keeps every day Mirror has counted until you run `forget` or `ledger forget`. `ledger off` stops it growing but keeps the file. Deleting a session from a tool's logs does not remove its day from the ledger.
- **Markers are free text.** Mirror cannot stop you from typing a name or a secret into one. They stay on this computer and out of the share card, but they appear in your report page.

## Rule for changing Mirror

Any change that adds a network library, reads a new file, stores message text, or prints something new to the chat must update this document and the tests in the same commit.
