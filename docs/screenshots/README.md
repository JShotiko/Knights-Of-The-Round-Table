# Screenshots

Images referenced by the project README, captured from a live run on the local
Ollama-backed council (`http://127.0.0.1:7777/`).

| File | Screen |
|---|---|
| `home.png` | New Council form — model/role/temperature table, devil's advocate toggle, file options. (README hero.) |
| `debate-round.png` | A debate round with peers anonymized as Member A/B/C, plus structured positions, votes, dissent, and citations. |
| `synthesis.png` | The chair's synthesis after the council stagnated without consensus. |
| `session-detail.png` | Finished session: verdict banner, per-member final positions, export to Markdown. |
| `settings.png` | Settings → Models: provider/enabled/vision table and the "Add model" form. |

## Optional follow-up: a demo GIF

A short animation of a council streaming live is the most compelling capture but
isn't included yet. To add one (`demo.gif`):

- **Record:** `Cmd + Shift + 5` on macOS → record the council mid-debate (members
  streaming round-1 critiques side by side) → save the `.mov`.
- **Convert** (needs `brew install ffmpeg`):
  ```bash
  ffmpeg -i recording.mov -vf "fps=12,scale=1000:-1:flags=lanczos" -loop 0 demo.gif
  ```
  Aim for < 8 MB so it loads fast on GitHub.
- **Wire it in:** add it as a second image in the README's hero block (top of `README.md`).
