# Catch-up: changes made in this session that no worklog recorded

**2026-12-22.** Written at the owner's request, relayed by the Homelab session: every change gets
a worklog entry. This covers what this session (it began 2026-10-02) changed without one. The
work that already has a worklog is listed at the end. Reconstructed from the session's own tool
history, not from memory.

## 1. The web ground station exposed on the home LAN — 2026-10-06, then removed

**What and why.** The owner asked to reach the web ground station from their home network.
The development container cannot receive inbound connections, so the stack's own `WEB_BIND`
setting cannot do it alone.

**How.** A relay in two hops, each host-side command approved by the owner first (escaping the
container needs that, per CLAUDE.md): socat relays in the container to local Unix sockets, and
transient user-level socat services on the host, bound to the workstation's LAN address only.
The page used a different port from the stack's default, because that port on the host belongs
to an unrelated service, which was not touched. The exact route is in the operator's local notes,
not in this public repository.

**Outcome.** Verified end to end from the LAN: page, video and rosbridge all answered. There was
no login, so anyone on that network could command the *simulated* aircraft while it was up.

**Failures on the way.** The container's usual host-exec helper failed when run
non-interactively. I proposed installing a tool on the host; the owner pointed to an earlier
worklog where another documented route already worked. That is now a standing note: check the
worklogs before claiming a gap. One of the host listeners could not bind, because its port was
taken, and was cleaned up automatically.

**Removed after about forty minutes, at the owner's request.** The host services were stopped,
and a read-only check found none left. The container-side cleanup command killed its own shell
(the known `pkill -f` self-match trap); checked again on 2026-12-22, no relays or sockets remain in
the container. The stack was torn down with `./scripts/sim_up.sh --down`.

**Backups / rollback.** Nothing persistent was created: transient services only, no unit files,
no firewall change. If one were ever found running, stopping its user service removes it.

**Shared infrastructure:** yes, host-level listeners on the LAN for about forty minutes. The
Homelab session was sent a summary for the cluster worklog.

## 2. Reports and decks published as artifacts — 2026-10-02 to 2026-12-22

Six private artifacts on the owner's account; nothing in the repo changed for them, and the links
are kept by the owner. A whole-repo report with architecture diagrams (2026-10-02); an 11-slide
deck on what exists, the architecture and the goal; a survey of USV simulators and CARLA-Air; the
PR 68 flight report (2026-12-21); the SIM-62 and SIM-63 test reports (2026-12-22). **Rollback:** an
artifact is deleted from its own page; nothing depends on one.

## 3. Repo rules and tooling changed on 2026-12-21/22 that no worklog describes

All landed through PR 71 (rebase-merged, commits `90faaad`..`9c5bd91`) unless noted.

- **Every simulator test gets an HTML report** (owner, 2026-12-21), shared in the conversation as
  an artifact or file every time (owner, 2026-12-22). Files: `CLAUDE.md`, `.ai/CLAUDE.md`,
  `.ai/AGENTS.md` (new section), `.ai/GEMINI.md`, `.ai/copilot-instructions.md`,
  `.ai/.cursorrules`; the generator `scripts/flight_report.py` + `scripts/flight_report.sh`, and
  `tests/test_flight_report.py`. **Rollback:** revert `43d7dbd` (generator) and the rule hunks of
  `b545961`.
- **The weekday commit window is removed** (owner, 2026-12-22: *"lets remove the no commit window
  policy"*). It was Mon–Fri 08:00–18:00 Pacific, in `CLAUDE.md` hard stop 3, `.ai/CLAUDE.md`,
  `.ai/AGENTS.md` → Committing, and the three mirrors. Kept: never back-date or `--amend` a
  commit's timestamp. **Rollback:** revert those hunks of `b545961`.
- **PR 71 review fixes** (`9c5bd91`), ten findings and two smaller ones. The report now finds each
  run's own evidence, rejecting a later flight's files, and scores with `run_gate.check_run`.
  Missing records are VOID, not FAIL. `run_scenario.py` validates `world_cvars` at load and reads
  a reused stack's console variables back from its container, refusing a mismatch. **Rollback:**
  revert `9c5bd91`.
- **The SIM-60 worklog was edited after it reached `main`**, against the frozen-worklog rule. The
  review caught it; the original was restored byte-identical, and the moved text became
  `2026-12-22-sim60-lockstep-ab-and-default.md`.
- **Memory notes** (outside the repo, in `~/.claude/projects/…/memory/`): added
  `html-report-every-test` (the report rule) and `check-worklogs-before-claiming-a-gap`;
  `lan-exposure-via-host-socat` records section 1's route.

## Already logged elsewhere

SIM-50–57 (`2026-12-20-sim50-to-57-the-ground-station-in-use.md`), SIM-59
(`2026-12-21-sim59-cosys-airsim-4-0-0.md`), SIM-60/61 (`2026-12-21-sim60-lockstep.md`,
`2026-12-22-sim60-lockstep-ab-and-default.md`), SIM-62 (`2026-12-21-sim62-citysample-traffic.md`),
SIM-63 diagnosis (`2026-12-22-sim63-seed2-lands-against-a-parked-truck.md`). SIM-58 is recorded in
its backlog entry and PR 69.

## Open follow-ups

- **SIM-63 parked vehicles off:** branch `sim63-parked-vehicles-off`; seeds 1–3 then flew 2/2
  each. Its own worklog is `2026-12-22-sim63-parked-vehicles-off.md`.
- `--down` called from inside a wrapper script flags the wrapper itself as a running bring-up and
  exits 1 (three times on 2026-12-21, three more on 2026-12-22). Now `SIM-64`.
- The simulated GPS altitude does not follow AirSim's ground truth when the physics sinks
  (SIM-63 worklog). Now `SIM-65`.
