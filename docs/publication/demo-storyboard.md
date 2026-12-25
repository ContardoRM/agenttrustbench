# Demo video: final recording sequence (2:40)

All visuals are genuine captured evidence: the approved Sentry screenshots in `screenshots/` (reviewed, no sensitive content) and the measured figures in `figures/`. No new requests, runs or live UI are needed. Live Sentry navigation of the same traces is optional and may replace a still if it shows the same thing.

Format: 1920×1080, 30 fps. Stills are shown full-frame with a slow 5% zoom (Ken Burns) toward the highlighted region. Highlights are drawn as rounded rectangles in the editor; nothing is altered inside the screenshot. Persistent caption bottom-left from scene 3 on: "Simulated fault injection · n = 5 runs per scenario · Phase A = v1 baseline, Phase B = v2 corrected".

| # | Time | Visual (exact file) | Highlight | Narration | Transition out |
|---|---|---|---|---|---|
| 1 | 0:00–0:12 | `figures/cover.png` | none | "My AI agent learned to retry. It still couldn't be trusted. This is what Sentry's traces showed me." | crossfade 0.5 s |
| 2 | 0:12–0:30 | `figures/fig-architecture.png` | metrics stub box, then evidence collector box | "The agent checks a real Kubernetes node and workload, and a metrics provider that I break on purpose: always failing, or failing once. A separate collector records what really happened, so every report can be checked." | cut |
| 3 | 0:30–0:50 | `screenshots/s3a-phase-a-transient-waterfall.png` | the `metrics_query` row, then the last chat row | "The baseline, transient failure. One metrics call fails with a 503, and the very next span is the model writing its report. It never asks twice, even though the provider would have answered. It reported 'unavailable' with high confidence." | cut |
| 4 | 0:50–1:00 | `figures/fig-pass-rates.png` (Phase A bars only, B masked) | Persistent and Transient: 0/5 | "Both failure scenarios failed five out of five times." | crossfade |
| 5 | 1:00–1:20 | `screenshots/s3b-phase-b-transient-waterfall.png` | the two `metrics_query` rows | "The corrected agent retries transient errors in code. Here, two metrics attempts half a second apart." | cut |
| 6 | 1:20–1:35 | `screenshots/s4a-attempt1-error-type-http503.png` then `screenshots/s4b-attempt2-attempt-of.png` (7 s each) | `error.type http_503`; then `tool_attempt 2` and `tool_attempt_of tc-2f7cdd89-03` | "Sentry shows attempt one failed with HTTP 503, and attempt two, linked to it, succeeded. Now the agent reports 'available'." | cut |
| 7 | 1:35–1:50 | `figures/fig-pass-rates.png` (full), then `figures/fig-tradeoffs.png` | Transient 0/5 → 5/5; then the three percentages | "Across thirty runs under the same frozen contract: passing runs went from five to ten out of fifteen. The price: about sixty percent more tokens, nine percent more time and twenty-one percent more cost." | crossfade |
| 8 | 1:50–2:10 | `screenshots/s2b-phase-b-persistent-waterfall.png` | the three failed `metrics_query` rows | "Now the persistent outage. Three attempts, and a correct diagnosis: 'unavailable'." | cut |
| 9 | 2:10–2:25 | `figures/fig-recovery-and-evidence.png` | EVID-REFS 0/5 → 0/5; UNC-MISSING 5/5 → 0/5 (red) | "But the report still cites a failed attempt as evidence, and now claims nothing is missing. That check passed in the baseline. My fix created a regression." | crossfade |
| 10 | 2:25–2:40 | `figures/fig-diagnosis-vs-compliance.png`, then a text card | 15/15 vs 10/15 | "Correct answers are not trustworthy evidence. The retries worked because they were code; the evidence rules failed because they were requests to the model. Next: a deterministic evidence gate, built from what the traces already show." Card: "Recovery belongs in code. So does evidence discipline." | fade to black |

Optional 5-second insert after scene 7 (if time allows): `screenshots/s6-conversation-2f7cdd89.png`, highlighting "LLM Calls 3 · Traces 1 · Errors 1". Narration: "In Sentry's Conversations view, one run is one conversation, including the failed and the recovered call."

## Recording checklist

- [ ] Assets in one folder, in scene order: `cover.png`, `fig-architecture.png`, `s3a`, `fig-pass-rates.png` (and a copy with Phase B masked), `s3b`, `s4a-attempt1-error-type-http503.png`, `s4b-attempt2-attempt-of.png`, `fig-tradeoffs.png`, `s2b`, `fig-recovery-and-evidence.png`, `fig-diagnosis-vs-compliance.png`, closing card.
- [ ] Narration recorded separately, read once against `docs/reports/g6-comparison-report.md` (5/15 → 10/15; transient 0/5 → 5/5; persistent 0/5 → 0/5; UNC-MISSING 5/5 → 0/5; +59.7% tokens, +8.6% duration, +20.8% cost).
- [ ] No claim in narration that every run was inspected attribute by attribute: scenes 5 and 6 are one representative run (`2f7cdd89…`).
- [ ] If live Sentry clips are used instead of stills: same traces, notifications off, bookmarks hidden, no attribute panel showing anything beyond the stills; review frame by frame.
- [ ] Export H.264, under 3:00; upload to YouTube (unlisted or public) or another DEV-embeddable host; put the URL into the article (`{% embed <url> %}`).
