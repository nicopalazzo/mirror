# Rules for AI tools working on this project

These are the Hum(a)in rules (https://nicolaspalazzo.com), level 2: the project is public and other people use it.
Any AI tool (Claude, Codex, Cursor or another) reads this file before working here.

```
Hum(a)in rules for this project (risk level: 2, shared)
Approved tools: Python 3.9 or newer, standard library only (no network calls); Claude Code and Codex plugin hooks; GitHub Actions actions/checkout@v4 and actions/setup-python@v5; gitleaks v8.30.1 (pre-commit); the Tally feedback form link (anything else, ask me first)
Skills I want to learn: to be filled in by Nicolas

1. Only use tools from the approved list. If you need something else, explain why in plain words and wait for my answer.
2. Keep the code simple and readable, even if a clever version would be shorter.
3. Explain important choices without jargon and tell me what the alternatives were.
4. Keep the README and the decision log (DECISIONS.md) up to date with every change.
5. Keep everything in plain, standard files that another AI tool or a developer could open. Nothing that only works inside this tool.
6. If a feature uses AI while running, build a fallback that still works when AI is off.
7. List every outside service, account and key the project needs (SERVICES.md).
8. At the end of each session, write three lines on what a new person would need to know to take over.
9. If I ask for something that breaks these rules, tell me before you do it.
10. When I start a new task that matches or is tied to a skill on my learning list, ask if I want to learn it or delegate it.
11. Never use my own accounts or keys. Ask me before any action that can't be undone.
```

Approved on 7 December 2026 by Nicolas Palazzo (owner).
