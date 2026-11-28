# AI_LOG

How AI was used, and where it went wrong. Entries are what actually happened in this build.

## Process and key prompts

1. Gave Claude the build plan and asked it to build in parallel with multiple agents.
2. Claude first wrote `CONTRACT.md` (module signatures, shared vocabulary) so five agents could work concurrently: config/data, safety modules, retrieval/LLM/policy, store/tickets/API/dashboard, pipeline/eval.
3. Follow-up prompt: "write unit tests to ensure everything runs as designed" -> three agents wrote pytest suites per module group (287 tests).
4. Last prompt: docs and commits.

## Moments where the AI was wrong, over-confident or unsafe

1. **Untested code delivered as done.** Python was not installed (only the Windows Store shim), so every agent wrote its modules blind. Several reports said "written but never run". Nothing was claimed working until Python was installed and `eval.py` and the tests ran.
2. **Retrieval threshold calibrated on a stand-in.** The retrieval agent could not run Python, so it calibrated the BM25 threshold (3.2) using a PowerShell re-implementation of BM25 and then reported it as the suggested value. Margins are thin (Teams-is-slow 3.05 vs Hinglish 3.27). It was kept only because the 11-scenario eval later passed against the real Python code; it is still listed as a limitation.
3. **Contract bug: damage tickets carried no KB advice.** My `CONTRACT.md` said damage returns no KB article, and `policy.py` followed it. Scenario 6 expects the reply to say the laptop should stay powered off, so eval failed 2 of 50 checks (both modes). Fix: `policy.py` now keeps the retrieved KB-08 article, and the ticket template appends only the approved steps. The scenario file's expectation was also corrected (KB-08 cited; dropped a "hairdryer" must-not-contain that matched KB-08's own warning).
4. **AI-written test had a bug of its own.** The ticket-state-machine test the AI wrote left a SQLite connection open after a negative check, producing `database is locked`. The failure pointed at the app but the fault was in the test, so a green or red result from AI-written tests could not be trusted without reading why it failed. Fix: close the connection in the test. The app's one-ticket-after-timeout behaviour had already passed.

## Calibration scores (BM25, from the retrieval agent's probe queries)

| Query | Top score |
| --- | --- |
| VPN keeps dropping on my MacBook | KB-01 6.56 |
| laptop is very slow high CPU | KB-05 10.36 |
| Teams microphone not working | KB-07 8.09 |
| Teams is slow | KB-05 3.05 (gate fails; below 3.2 and category mismatch) |
| printer FL3-PRN-01 | KB-06 14.26 |
| I forgot my password | KB-02 4.52 |
| Outlook not syncing | KB-03 5.72 |
| coffee spilled on my laptop | KB-08 6.29 |
| laptop dheema hai (Hinglish) | KB-05 3.27 |
| what is the weather | <= 1.94 |

Threshold: 3.2.
