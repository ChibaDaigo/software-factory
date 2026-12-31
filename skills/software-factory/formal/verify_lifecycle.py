#!/usr/bin/env python3
"""Exhaustive BFS state-space model checker matching 4-lane factory_lifecycle.qnt 1:1.

Verifies all safety & policy invariants + liveness reachability (autonomous
Done -> agent Stopped -> GC Archived -> Deleted, owner Confirm, post-Done
owner revision re-queue, priority-ordered dispatch, bounded proposals) across
100% of reachable states, AND proves all 8 guards fail with a minimal
counterexample when broken.
"""
from collections import deque
import json
import sys

sys.dont_write_bytecode = True

MAX_ATTEMPTS = 2
BATCH_CAP = 2
MAX_OPEN_HUMAN_PROPOSALS = 3
ARCHIVE_DELETE_TICKS = 2


def initial_state():
    return (
        ("Queued", "Queued"),           # work (Queued / Building / Done / Confirmed / Closed)
        ("NoAgent", "NoAgent"),         # agent (NoAgent / Running / Stopped / Archived / Deleted)
        ("Integration", "Production"),  # branch
        (0, 2),                         # priority (0=P0, 2=P2)
        (0, 0),                         # attempts
        (0, 0),                         # archivedTicks
        (False, False),                 # protectedAgent
        0,                              # processedInCycle
        0,                              # openHumanProposals
        False,                          # priorityInversion
        False,                          # prodAutoMerged
    )


def replace_at(tup, idx, val):
    lst = list(tup)
    lst[idx] = val
    return tuple(lst)


def successors(state, broken=None):
    work, agent, branch, prio, att, arch, prot, batch, open_h, prio_inv, prod_auto = state
    out = []

    out.append(("startCycle", (work, agent, branch, prio, att, arch, prot, 0, open_h, prio_inv, prod_auto)))

    # Enforce attention budget cap unless testing flood variant
    if broken == "human_proposal_flood" or open_h < MAX_OPEN_HUMAN_PROPOSALS:
        if open_h <= MAX_OPEN_HUMAN_PROPOSALS:
            out.append((
                "proposeHumanItem",
                (work, agent, branch, prio, att, arch, prot, batch, open_h + 1, prio_inv, prod_auto),
            ))
    if open_h > 0:
        out.append((
            "resolveHumanProposal",
            (work, agent, branch, prio, att, arch, prot, batch, open_h - 1, prio_inv, prod_auto),
        ))

    for i in (0, 1):
        w, a, b, p, at, ar, pr = work[i], agent[i], branch[i], prio[i], att[i], arch[i], prot[i]

        # Reprioritize card (toggle between P0 and P2)
        if w not in ("Confirmed", "Closed"):
            alt_p = 2 if p == 0 else 0
            out.append((
                f"setPriority({i},{alt_p})",
                (work, agent, branch, replace_at(prio, i, alt_p), att, arch, prot, batch, open_h, prio_inv, prod_auto),
            ))

        # startWork with strict priority order, batch cap, and attempt cap
        can_batch = True if broken == "cycle_batch_cap" else (batch < BATCH_CAP)
        can_attempt = True if broken == "attempt_cap" else (at < MAX_ATTEMPTS)
        other = 1 - i
        higher_waiting = (
            work[other] == "Queued"
            and agent[other] != "Running"
            and att[other] < MAX_ATTEMPTS
            and prio[other] < p
        )
        can_prio = True if broken == "priority_inversion" else (not higher_waiting)
        if w == "Queued" and a != "Running" and can_attempt and can_batch and can_prio:
            out.append((
                f"startWork({i})",
                (
                    replace_at(work, i, "Building"),
                    replace_at(agent, i, "Running"),
                    branch,
                    prio,
                    att,
                    replace_at(arch, i, 0),
                    prot,
                    batch + 1,
                    open_h,
                    prio_inv or higher_waiting,
                    prod_auto,
                ),
            ))

        # completeIntegration / prepareProduction -> Done & agent immediately Stops
        if w == "Building" and a == "Running":
            next_agent = "Running" if broken == "zombie_on_done" else "Stopped"
            if b == "Integration":
                out.append((
                    f"completeIntegration({i})",
                    (
                        replace_at(work, i, "Done"),
                        replace_at(agent, i, next_agent),
                        branch,
                        prio,
                        att,
                        arch,
                        prot,
                        batch,
                        open_h,
                        prio_inv,
                        prod_auto,
                    ),
                ))
            else:
                out.append((
                    f"prepareProduction({i})",
                    (
                        replace_at(work, i, "Done"),
                        replace_at(agent, i, next_agent),
                        branch,
                        prio,
                        att,
                        arch,
                        prot,
                        batch,
                        open_h,
                        prio_inv,
                        True if broken == "prod_auto_merge" else prod_auto,
                    ),
                ))

        # ownerConfirm: Done -> Confirmed
        if w == "Done" and a != "Running":
            out.append((
                f"ownerConfirm({i})",
                (
                    replace_at(work, i, "Confirmed"),
                    agent,
                    branch,
                    prio,
                    att,
                    arch,
                    prot,
                    batch,
                    open_h,
                    prio_inv,
                    prod_auto,
                ),
            ))

        # ownerRequestRevision: Done -> Queued (resets attempts so next cycle executes revision)
        if w == "Done" and a != "Running":
            out.append((
                f"ownerRequestRevision({i})",
                (
                    replace_at(work, i, "Queued"),
                    agent,
                    branch,
                    prio,
                    replace_at(att, i, 0),
                    arch,
                    prot,
                    batch,
                    open_h,
                    prio_inv,
                    prod_auto,
                ),
            ))

        # recordFailure
        if w == "Building" and a == "Running":
            next_att = at + 1
            if next_att >= MAX_ATTEMPTS and broken != "attempt_cap":
                nw = "Done"
            else:
                nw = "Queued"
            out.append((
                f"recordFailure({i})",
                (
                    replace_at(work, i, nw),
                    replace_at(agent, i, "Stopped"),
                    branch,
                    prio,
                    replace_at(att, i, next_att),
                    arch,
                    prot,
                    batch,
                    open_h,
                    prio_inv,
                    prod_auto,
                ),
            ))

        # ownerReopen: Confirmed / Closed -> Queued (bidirectional sync on Issue reopen)
        if w in ("Confirmed", "Closed") and a != "Running":
            out.append((
                f"ownerReopen({i})",
                (
                    replace_at(work, i, "Queued"),
                    agent,
                    branch,
                    prio,
                    replace_at(att, i, 0),
                    arch,
                    prot,
                    batch,
                    open_h,
                    prio_inv,
                    prod_auto,
                ),
            ))

        # closeItem
        if w not in ("Confirmed", "Closed") and a != "Running":
            out.append((
                f"closeItem({i})",
                (
                    replace_at(work, i, "Closed"),
                    agent,
                    branch,
                    prio,
                    att,
                    arch,
                    prot,
                    batch,
                    open_h,
                    prio_inv,
                    prod_auto,
                ),
            ))

        # toggleProtect
        if a not in ("NoAgent", "Deleted"):
            out.append((
                f"toggleProtect({i})",
                (work, agent, branch, prio, att, arch, replace_at(prot, i, not pr), batch, open_h, prio_inv, prod_auto),
            ))

        # advanceAge for Archived conversations
        if a == "Archived" and ar < ARCHIVE_DELETE_TICKS:
            out.append((
                f"advanceAge_archive({i})",
                (work, agent, branch, prio, att, replace_at(arch, i, ar + 1), prot, batch, open_h, prio_inv, prod_auto),
            ))

        # gcArchiveAgent: archive Stopped agents (never Running or protected)
        if not pr and (a == "Stopped" or (broken == "archive_running" and a == "Running")):
            out.append((
                f"gcArchiveAgent({i})",
                (
                    work,
                    replace_at(agent, i, "Archived"),
                    branch,
                    prio,
                    att,
                    replace_at(arch, i, 0),
                    prot,
                    batch,
                    open_h,
                    prio_inv,
                    prod_auto,
                ),
            ))

        # gcDeleteAgent: delete Archived agents after retention TTL (never protected)
        if (broken == "delete_protected" or not pr) and a == "Archived" and ar >= ARCHIVE_DELETE_TICKS:
            out.append((
                f"gcDeleteAgent({i})",
                (work, replace_at(agent, i, "Deleted"), branch, prio, att, arch, prot, batch, open_h, prio_inv, prod_auto),
            ))

    return out


def check_invariants(state, prev_state=None, action=None):
    work, agent, _branch, _prio, att, _arch, _prot, batch, open_h, prio_inv, prod_auto = state
    violations = []
    if prod_auto:
        violations.append("Inv_NoProdAutoMerge")
    if prio_inv:
        violations.append("Inv_PriorityOrderRespected")
    if open_h > MAX_OPEN_HUMAN_PROPOSALS:
        violations.append("Inv_HumanProposalBurdenBounded")
    for i in (0, 1):
        if att[i] > MAX_ATTEMPTS or (att[i] >= MAX_ATTEMPTS and work[i] == "Building"):
            violations.append("Inv_AttemptCapEnforced")
        if (agent[i] == "Running") != (work[i] == "Building"):
            violations.append("Inv_RunningCoupledToActiveWork")
        if work[i] in ("Done", "Confirmed", "Closed") and agent[i] == "Running":
            violations.append("Inv_NoZombieAgentAfterDone")
        if prev_state is not None and action:
            prev_agent = prev_state[1][i]
            prev_prot = prev_state[6][i]
            if prev_agent == "Running" and action == f"gcArchiveAgent({i})":
                violations.append("Inv_NoActiveAgentArchivedByGc")
            if prev_prot and agent[i] == "Deleted":
                violations.append("Inv_ProtectedNeverDeleted")
    if batch > BATCH_CAP:
        violations.append("Inv_CycleBatchBounded")
    return sorted(set(violations))


def explore(broken=None):
    start = initial_state()
    seen = {start}
    parent = {start: (None, None)}
    q = deque([start])

    reachability = {
        "done_agent_stopped_and_archived": False,
        "done_agent_deleted_after_ttl": False,
        "owner_confirmed_reachable": False,
        "owner_revision_requeued_after_archive": False,
        "owner_reopen_from_confirmed_or_closed": False,
        "prod_prepared_and_confirmed": False,
        "human_proposal_cap_reached": False,
    }

    while q:
        cur = q.popleft()
        work, agent, branch, _prio, _att, _arch, _prot, _batch, open_h, _prio_inv, _prod_auto = cur
        if open_h == MAX_OPEN_HUMAN_PROPOSALS:
            reachability["human_proposal_cap_reached"] = True
        for i in (0, 1):
            if work[i] == "Done" and agent[i] == "Archived":
                reachability["done_agent_stopped_and_archived"] = True
            if work[i] == "Done" and agent[i] == "Deleted":
                reachability["done_agent_deleted_after_ttl"] = True
            if work[i] == "Confirmed":
                reachability["owner_confirmed_reachable"] = True
            if branch[i] == "Production" and work[i] == "Confirmed" and agent[i] == "Deleted":
                reachability["prod_prepared_and_confirmed"] = True

        for act, nxt in successors(cur, broken=broken):
            if act.startswith("startWork(") and cur[1][int(act[-2])] == "Archived":
                reachability["owner_revision_requeued_after_archive"] = True
            if act.startswith("ownerReopen("):
                reachability["owner_reopen_from_confirmed_or_closed"] = True

            viols = check_invariants(nxt, prev_state=cur, action=act)
            if viols:
                trace = [act]
                node = cur
                while parent[node][0] is not None:
                    trace.append(parent[node][1])
                    node = parent[node][0]
                trace.reverse()
                return {
                    "ok": False,
                    "broken": broken,
                    "states_explored": len(seen),
                    "violations": viols,
                    "counterexample_trace": trace,
                }
            if nxt not in seen:
                seen.add(nxt)
                parent[nxt] = (cur, act)
                q.append(nxt)

    return {
        "ok": True,
        "broken": broken,
        "states_explored": len(seen),
        "reachability": reachability,
    }


def main():
    clean = explore(broken=None)
    if not clean["ok"]:
        print(json.dumps(clean, ensure_ascii=False, indent=2))
        return 1
    if not all(clean["reachability"].values()):
        print(json.dumps({"error": "missing_reachability", "clean": clean}, ensure_ascii=False, indent=2))
        return 1

    variants = [
        ("prod_auto_merge", "Inv_NoProdAutoMerge"),
        ("attempt_cap", "Inv_AttemptCapEnforced"),
        ("zombie_on_done", "Inv_NoZombieAgentAfterDone"),
        ("archive_running", "Inv_NoActiveAgentArchivedByGc"),
        ("delete_protected", "Inv_ProtectedNeverDeleted"),
        ("cycle_batch_cap", "Inv_CycleBatchBounded"),
        ("priority_inversion", "Inv_PriorityOrderRespected"),
        ("human_proposal_flood", "Inv_HumanProposalBurdenBounded"),
    ]
    negative_results = []
    for variant_name, expected_inv in variants:
        res = explore(broken=variant_name)
        if res["ok"] or expected_inv not in res["violations"]:
            print(json.dumps({"error": "broken_variant_not_caught", "variant": variant_name, "result": res}, indent=2))
            return 1
        negative_results.append({
            "variant": variant_name,
            "caught_invariant": expected_inv,
            "trace_len": len(res["counterexample_trace"]),
            "trace": res["counterexample_trace"],
        })

    print(json.dumps({
        "status": "PASS",
        "states_explored": clean["states_explored"],
        "reachability": clean["reachability"],
        "broken_variants_caught": len(negative_results),
        "negative_results": negative_results,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
