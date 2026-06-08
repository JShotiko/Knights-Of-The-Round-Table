# Screenshots

Images referenced by the project README. Capture these from a live run
(`http://127.0.0.1:7777/`) and drop them in this folder.

| File | What to capture |
|---|---|
| `demo.gif` | **Hero shot.** A live council mid-debate — all members streaming round-1 critiques side by side. This is the most compelling capture; a short GIF beats a still. |
| `home.png` | The "New Council" form: question box, model selection, roles/temperatures, file upload. |
| `session-detail.png` | A finished session: per-round tabs, votes/confidence, and the "show real names" toggle revealing which model was which label. |
| `synthesis.png` | The chair's synthesis with the minority-view section (run a question models will disagree on). |
| `settings.png` | Settings → models or pricing, showing the per-model config table. |

## Capturing on macOS

- **Stills:** `Cmd + Shift + 4`, then space to capture a window.
- **GIF:** `Cmd + Shift + 5` → record a region → save the `.mov`, then convert:
  ```bash
  # via ffmpeg (brew install ffmpeg)
  ffmpeg -i recording.mov -vf "fps=12,scale=1000:-1:flags=lanczos" -loop 0 demo.gif
  ```
  Aim for < 8 MB so it loads fast on GitHub.

Once captured, uncomment the image line in the root `README.md` demo block.
