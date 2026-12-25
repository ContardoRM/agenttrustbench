# DEV image mapping

`article-dev.md` references every image by its raw GitHub URL, which works once the repository's first commit is on `main`. Check each URL returns HTTP 200 before publishing. Fallback: upload the local file in the DEV editor (image button) and replace that URL with the one DEV returns.

| # | In article | Local file | sha256 (first 12) | Raw URL after push |
|---|---|---|---|---|
| 1 | cover_image | `docs/publication/figures/cover.png` | `c55c4150aee3` | https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/figures/cover.png |
| 2 | body | `docs/publication/figures/fig-architecture.png` | `a6bb007ddd6d` | https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/figures/fig-architecture.png |
| 3 | body | `docs/publication/screenshots/s2a-phase-a-persistent-waterfall.png` | `9f72285db77a` | https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/screenshots/s2a-phase-a-persistent-waterfall.png |
| 4 | body | `docs/publication/screenshots/s3a-phase-a-transient-waterfall.png` | `5d6dc3e02c7f` | https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/screenshots/s3a-phase-a-transient-waterfall.png |
| 5 | body | `docs/publication/figures/fig-pass-rates.png` | `0936414ea725` | https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/figures/fig-pass-rates.png |
| 6 | body | `docs/publication/screenshots/s3b-phase-b-transient-waterfall.png` | `30076876aacb` | https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/screenshots/s3b-phase-b-transient-waterfall.png |
| 7 | body | `docs/publication/screenshots/s4a-attempt1-error-type-http503.png` | `bc5d3b0962c1` | https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/screenshots/s4a-attempt1-error-type-http503.png |
| 8 | body | `docs/publication/screenshots/s4b-attempt2-attempt-of.png` | `b9e5197085c7` | https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/screenshots/s4b-attempt2-attempt-of.png |
| 9 | body | `docs/publication/screenshots/s2b-phase-b-persistent-waterfall.png` | `3f42f9d9dbcc` | https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/screenshots/s2b-phase-b-persistent-waterfall.png |
| 10 | body | `docs/publication/figures/fig-diagnosis-vs-compliance.png` | `6b4d9e2dab1e` | https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/figures/fig-diagnosis-vs-compliance.png |
| 11 | body | `docs/publication/figures/fig-recovery-and-evidence.png` | `9c3cc51252ef` | https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/figures/fig-recovery-and-evidence.png |
| 12 | body | `docs/publication/figures/fig-tradeoffs.png` | `850423b359d7` | https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/figures/fig-tradeoffs.png |
| 13 | body | `docs/publication/screenshots/s5-ai-agents-dashboard-totals.png` | `da4d5b201c1f` | https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/screenshots/s5-ai-agents-dashboard-totals.png |
| 14 | body | `docs/publication/screenshots/s1a-phase-b-transient-span-list.png` | `10571b6d4059` | https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/screenshots/s1a-phase-b-transient-span-list.png |
| 15 | body | `docs/publication/screenshots/s6-conversation-2f7cdd89.png` | `88ffad6b4e3c` | https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/screenshots/s6-conversation-2f7cdd89.png |
| 16 | body | `docs/publication/screenshots/s4c-chat-usage-cache-read.png` | `dd54adddd222` | https://raw.githubusercontent.com/ContardoRM/agenttrustbench/main/docs/publication/screenshots/s4c-chat-usage-cache-read.png |
