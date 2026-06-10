# Council-vs-solo accuracy eval

Multi-agent debate costs more tokens and wall-clock time than a single prompt.
This harness measures whether it buys anything: **is the council more accurate
than its individual members on questions with verifiable answers?**

## Method

- `questions.json` holds objective questions with known answers, weighted toward
  the failure modes of single LLM passes: reasoning traps (bat-and-ball, lily
  pad), arithmetic traps (1000+40+…), wording tricks ("all but 9 die"), and
  tokenization traps (letter counting).
- For each question, the harness runs — through the **real HTTP API** of a live
  Knights server, exercising the production orchestration path:
  - one **solo** session per member (`max_rounds=0`, so the answer is the
    member's unassisted first opinion), and
  - one **council** session with all members debating (default cap: 3 rounds).
- Every answer must end with a `FINAL ANSWER: …` line; grading applies the
  question's `accept` regexes (case-insensitive) to that line, falling back to
  the full text if the model ignored the format.
- The council's answer is the chair synthesis when one was produced, otherwise
  the final round's majority position (and the majority members' full texts).

## Running it

```bash
# 1. Start the server (and Ollama, if using local models)
.venv/bin/python -m knights.main

# 2. Run the eval — fully local, zero API cost with Ollama members:
.venv/bin/python evals/run_eval.py \
    --members "qwen3:8b,llama3.1:8b,deepseek-r1:8b" \
    --chair "qwen3:8b"
```

Useful flags: `--limit N` (first N questions), `--max-rounds`, `--out` (results
path), `--base-url`. Members and chair must be enabled in Settings → Models.

Results are appended to `results.jsonl` as each run finishes; re-running the
same command **resumes** from the checkpoint instead of re-spending tokens.
The final summary prints per-condition accuracy:

```
condition                    correct   of  accuracy
----------------------------------------------------
solo:deepseek-r1:8b               12   20       60%
solo:llama3.1:8b                  11   20       55%
solo:qwen3:8b                     14   20       70%
council                           17   20       85%
```

(Illustrative numbers — run it against your own members; results depend
heavily on the models seated.)

## Caveats — read before quoting numbers

- **Small N.** 20 questions is a smoke-scale eval, not a benchmark. It detects
  large effects, not 3-point differences.
- **Question style bias.** The set leans on known single-pass failure modes —
  exactly where debate should help most. Council advantage here is an upper
  bound, not a general claim.
- **Regex grading is imperfect.** A model can be right in prose but fail the
  pattern (or vice versa). Spot-check `results.jsonl` excerpts before drawing
  conclusions.
- **Non-determinism.** Sampling temperature means run-to-run variance; treat
  single-digit accuracy gaps as noise.
- Sessions created by the eval are ordinary Knights sessions — they appear in
  the sidebar and can be inspected round by round, which is the best way to
  understand *why* the council got something right that a member got wrong.
