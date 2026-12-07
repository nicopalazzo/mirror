# Band contract v1: Mirror ↔ Coanda

> Agreed on 22 Nov 2026, shipped in Mirror 0.6.0. Both sides build to this file. A change to it needs the owner's (Nicolas Palazzo's) yes.
> Mirror's side, with the test for each rule, is in [THREAT-MODEL.md](../THREAT-MODEL.md#band-contract-v1-060).

## Folder

All files live in Mirror's home: `$MIRROR_HOME`, else `~/.mirror`. **One writer per file.** Every write is atomic (write a temp file in the same folder, then rename).

## 1. `nudge-now.json`: Mirror writes, the band reads

```json
{
  "v": 1,
  "session_id": "<Claude Code session id from the hook input>",
  "at": "2026-11-22T12:00:00+01:00",
  "text": "3 messages without a question.",
  "ask": "Review Claude's last answer?",
  "shown_in": "band",
  "buttons": ["check", "send", "snooze", "dismiss", "off"]
}
```

- Written when a nudge fires and is shown (the prompt is held). A nudge silently held back by the `holdback` comparison writes nothing. Removed when that nudge closes: on that session's next message, or when an answer is applied.
- `text` and `ask` are the exact words, already localised. The band never rebuilds wording.
- `shown_in` is `"band"` when `band_present(session_id)` is true (heartbeat younger than `BAND_FRESH_SECONDS` = 60), in which case the chat gets only the pointer line. Otherwise it is `"chat"`, and the chat gets the full nudge.
- Missing file, wrong `v`, or a parse error mean the band shows nothing.

## 2. `band.json`: the band writes, Mirror reads

```json
{
  "v": 1,
  "sessions": { "<session_id>": "2026-11-22T12:00:05+01:00" },
  "answers":  { "<session_id>": { "at": "2026-11-22T12:00:12+01:00", "button": "dismiss" } }
}
```

- `sessions`: the heartbeat, rewritten every 30 s while the band is shown for that session. The band keeps other sessions' entries.
- `answers`: the last button pressed per session. `button` is one of `check`, `send`, `snooze`, `dismiss`, `off`.
- Mirror never writes this file. It applies an answer only when the session matches the pending nudge and `answer.at` is at or after `nudge-now.at`. It records the applied `at` in its own state, so an answer is never applied twice.
- Reading `v`: Mirror also accepts a file without `v` (0.4.1 bands write only `sessions`).

## 3. Pending nudge belongs to one session (M2)

- Mirror stores `session_id` with the pending nudge. Only that session's next message closes it. A message from another session neither closes it nor is labelled by it.

## 4. Buttons

| Key | Band label | Place | What the band does | What Mirror records |
|---|---|---|---|---|
| `check` | Check it | button 1 (primary) | sends `/mirror:check` (a Claude turn is wanted) | `check`, closes pending (as before) |
| `send` | Send anyway | button 2 | writes the answer, then submits the held prompt | `sent_anyway`, closes pending, **no cooldown doubling** |
| `snooze` | Snooze | button 3 | writes the answer, no Claude turn | as `/mirror:snooze` |
| `dismiss` | Dismiss | quiet link | writes the answer, no Claude turn | new `dismissed`, closes pending, no cooldown change |
| `off` | Turn off Mirror | in Details | writes the answer, no Claude turn | as `/mirror:off` |

This is 3 buttons and 1 link, inside Coanda's limit on how much one band may show. `/mirror:off`, `/mirror:snooze` and `/mirror:check` keep working as typed commands.

## 5. Unchanged

- Mirror falls back to the full nudge in the chat whenever the band is missing, stale, broken or belongs to another session.
- The welcome-back line stays in the chat (to be decided later).

## Work split

- **Mirror (M1–M4):** write and remove `nudge-now.json`; `session_id` on the pending nudge; read and apply `answers`, with `dismissed` and exact `sent_anyway`; accept `v`; a contract section in `THREAT-MODEL.md`; a test per field. Keep `plugins/mirror-claude` and `plugins/mirror-codex` copies in sync the way the repo already does.
- **Coanda (C1–C4):** write the heartbeat; a "mirror" moment in the band that reads `nudge-now.json` and shows only when `session_id` matches this session and `shown_in` is `"band"`; dispatch the buttons as above; tests for five cases: band on, band started late, band stopped, two sessions, corrupt file.

## Note on `forget`

`mirror.py forget` deletes the whole Mirror home folder, so it removes `band.json` too, even though Mirror never writes it.
