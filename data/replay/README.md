# Replay fixtures

Recorded LLM responses (`<provider>/<sha256 of provider+model+system+prompt+schema>.json`) used by
`ReplayProvider`.

- These fixtures come from the public Tonbo RHP only. Nothing confidential is recorded here.
- Failed calls (transport errors, non-JSON output) are not recorded, so replaying a run can be partial:
  a call that failed during recording raises `ReplayMiss` in replay mode.
- Calls that involve a non-public document are recorded to `data/replay_private/` (gitignored) instead.
- Any change to a prompt, schema, model or the pages sent changes the key; re-record after such changes.
