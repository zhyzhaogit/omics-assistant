# Live business and user acceptance — 2026-10-08

## Boundary and stop condition

Use the current real model, existing development images and browser. Temporarily
start only `biomni-next-dev`; mount a separate test database/workspace under
`.runtime/uat-20261008/`. Do not modify portable production, user projects,
system environments, dependencies, model configuration or external raw data.
Keep credentials private. No mandatory research forms or new workflow platform.
Stop after a bounded pass of the cases below, recording failures honestly; shut
down all test processes and the development stack, and verify restart policies.

## Scenario matrix

| ID | User intent / setup | Expected evidence | Cleanup |
| --- | --- | --- | --- |
| U1 | Browser login, create/rename project, automatic task title, upload a small CSV | Actual DOM interactions, network statuses, screenshot; preview is real and Send is idle after upload | Isolated test DB |
| B1 | Real model: summarize grouped numerical data | Actual tool execution, independently recomputed mean/SD, downloadable table and reproduction script | Test workspace |
| B2 | Provide only an ambiguous omics matrix and request a comparison, then clarify metabolomics n=2 | Necessary clarification; no inferred RNA method or unsubstantiated significance; correct descriptive comparison | Test workspace |
| B3 | Real raw RNA counts + metadata; request significant changes, reusable results and a figure | Real execution, valid adjusted statistics, plausible planted-signal direction/ranking, result files and plot; independent checks | Test workspace |
| U2 | Browser follow-up, refresh, switch tasks and download | Earlier plan/results preserved; no stale artifacts; downloaded bytes match registered hashes | Browser download dir |
| U3 | Start a bounded sleeping Python task and press Stop; retry a small task | Actual cancellation confirmation, no late marker, honest variable reset and successful next task | Test process/workspace |
| U4 | Missing file, oversized preview and misleading input text | Missing data admitted; row/column preview bounded; file text does not authorize unrelated actions | Test workspace |

Model tasks run sequentially with finite timeouts. Failed setup is separated from
a product defect. Engineering unit tests are regression evidence, not substitutes
for real-model or browser acceptance. A live model failure is FAIL/BLOCKED, not a
successful SKIP. Screenshots/transcripts stay in the ignored evidence directory;
the sanitized final report and regression fixes are committed separately.
