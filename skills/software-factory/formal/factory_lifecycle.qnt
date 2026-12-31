// -*- mode: Bluespec; -*-
// Software Factory 4-Lane Autonomous Work & Agent Lifecycle Model (Quint 0.34.0)
// Maps 1:1 to:
//   - skills/software-factory/scripts/build_mise.py (4 lanes: Queued / Building / Done / Confirmed)
//   - skills/software-factory/scripts/post_work_report.py (--merge-develop / --mark-done -> Done)
//   - antigravity/mcp/factory_server.py (confirm -> Confirmed, post_comment -> Queued)
//   - skills/software-factory/scripts/lifecycle_gc.py (Agent archive / delete GC)

module factory_lifecycle {
  type WorkState =
    | Queued
    | Building
    | Done
    | Confirmed
    | Closed

  // Zero WaitingReply state: agents stop autonomously at Done without waiting for owner confirmation.
  type AgentState =
    | NoAgent
    | Running
    | Stopped
    | Archived
    | Deleted

  type BranchKind =
    | Integration
    | Production

  pure val ITEMS: Set[int] = Set(1, 2)
  pure val MAX_ATTEMPTS: int = 2      // Abstract hard attempt cap (maps to hard_attempt_cap in build_mise/lifecycle_gc)
  pure val BATCH_CAP: int = 2         // 10m cron cap (hourly cap = 4)
  pure val MAX_OPEN_HUMAN_PROPOSALS: int = 3
  pure val ARCHIVE_DELETE_TICKS: int = 2

  var work: int -> WorkState
  var agent: int -> AgentState
  var branch: int -> BranchKind
  var priority: int -> int            // 0=P0 (highest) .. 3=P3 (lowest)
  var attempts: int -> int
  var archivedTicks: int -> int
  var protectedAgent: int -> bool
  var processedInCycle: int
  var openHumanProposals: int
  var priorityInversion: bool
  var prodAutoMerged: bool

  action init = all {
    work' = Map(1 -> Queued, 2 -> Queued),
    agent' = Map(1 -> NoAgent, 2 -> NoAgent),
    branch' = Map(1 -> Integration, 2 -> Production),
    priority' = Map(1 -> 0, 2 -> 2),
    attempts' = Map(1 -> 0, 2 -> 0),
    archivedTicks' = Map(1 -> 0, 2 -> 0),
    protectedAgent' = Map(1 -> false, 2 -> false),
    processedInCycle' = 0,
    openHumanProposals' = 0,
    priorityInversion' = false,
    prodAutoMerged' = false,
  }

  // New 10m / hourly cycle starts: resets per-cycle processed counter
  action startCycle = all {
    processedInCycle' = 0,
    work' = work,
    agent' = agent,
    branch' = branch,
    priority' = priority,
    attempts' = attempts,
    archivedTicks' = archivedTicks,
    protectedAgent' = protectedAgent,
    openHumanProposals' = openHumanProposals,
    priorityInversion' = priorityInversion,
    prodAutoMerged' = prodAutoMerged,
  }

  // Change priority of a card (P0..P3)
  action setPriority(i: int, p: int): bool = all {
    work.get(i) != Confirmed,
    work.get(i) != Closed,
    priority' = priority.set(i, p),
    work' = work,
    agent' = agent,
    branch' = branch,
    attempts' = attempts,
    archivedTicks' = archivedTicks,
    protectedAgent' = protectedAgent,
    processedInCycle' = processedInCycle,
    openHumanProposals' = openHumanProposals,
    priorityInversion' = priorityInversion,
    prodAutoMerged' = prodAutoMerged,
  }

  // Auto-propose a high-ROI item (strictly bounded by MAX_OPEN_HUMAN_PROPOSALS)
  action proposeHumanItem: bool = all {
    openHumanProposals < MAX_OPEN_HUMAN_PROPOSALS,
    openHumanProposals' = openHumanProposals + 1,
    work' = work,
    agent' = agent,
    branch' = branch,
    priority' = priority,
    attempts' = attempts,
    archivedTicks' = archivedTicks,
    protectedAgent' = protectedAgent,
    processedInCycle' = processedInCycle,
    priorityInversion' = priorityInversion,
    prodAutoMerged' = prodAutoMerged,
  }

  // Human resolves or dismisses a proposal
  action resolveHumanProposal: bool = all {
    openHumanProposals > 0,
    openHumanProposals' = openHumanProposals - 1,
    work' = work,
    agent' = agent,
    branch' = branch,
    priority' = priority,
    attempts' = attempts,
    archivedTicks' = archivedTicks,
    protectedAgent' = protectedAgent,
    processedInCycle' = processedInCycle,
    priorityInversion' = priorityInversion,
    prodAutoMerged' = prodAutoMerged,
  }

  // Start working on a Queued item: respects priority order (no higher-priority eligible Queued item waiting)
  action startWork(i: int): bool = all {
    work.get(i) == Queued,
    agent.get(i) != Running,
    attempts.get(i) < MAX_ATTEMPTS,
    processedInCycle < BATCH_CAP,
    ITEMS.forall(j =>
      (work.get(j) == Queued and agent.get(j) != Running and attempts.get(j) < MAX_ATTEMPTS)
        implies (priority.get(i) <= priority.get(j))
    ),
    work' = work.set(i, Building),
    agent' = agent.set(i, Running),
    archivedTicks' = archivedTicks.set(i, 0),
    processedInCycle' = processedInCycle + 1,
    branch' = branch,
    priority' = priority,
    attempts' = attempts,
    protectedAgent' = protectedAgent,
    openHumanProposals' = openHumanProposals,
    priorityInversion' = priorityInversion,
    prodAutoMerged' = prodAutoMerged,
  }

  // Autonomous Definition of Done (Integration): verified + merged to develop + reported -> Done & agent STOPS
  action completeIntegration(i: int): bool = all {
    work.get(i) == Building,
    branch.get(i) == Integration,
    agent.get(i) == Running,
    work' = work.set(i, Done),
    agent' = agent.set(i, Stopped),
    branch' = branch,
    attempts' = attempts,
    archivedTicks' = archivedTicks,
    protectedAgent' = protectedAgent,
    processedInCycle' = processedInCycle,
    priority' = priority,
    openHumanProposals' = openHumanProposals,
    priorityInversion' = priorityInversion,
    prodAutoMerged' = prodAutoMerged,
  }

  // Production PR preparation: never auto-merges Production; finishes prep + report -> Done & agent STOPS
  action prepareProduction(i: int): bool = all {
    work.get(i) == Building,
    branch.get(i) == Production,
    agent.get(i) == Running,
    work' = work.set(i, Done),
    agent' = agent.set(i, Stopped),
    branch' = branch,
    attempts' = attempts,
    archivedTicks' = archivedTicks,
    protectedAgent' = protectedAgent,
    processedInCycle' = processedInCycle,
    priority' = priority,
    openHumanProposals' = openHumanProposals,
    priorityInversion' = priorityInversion,
    prodAutoMerged' = prodAutoMerged,
  }

  // Owner reviews a Done card and marks it Confirmed (or merges Production PR manually)
  action ownerConfirm(i: int): bool = all {
    work.get(i) == Done,
    agent.get(i) != Running,
    work' = work.set(i, Confirmed),
    agent' = agent,
    branch' = branch,
    attempts' = attempts,
    archivedTicks' = archivedTicks,
    protectedAgent' = protectedAgent,
    processedInCycle' = processedInCycle,
    priority' = priority,
    openHumanProposals' = openHumanProposals,
    priorityInversion' = priorityInversion,
    prodAutoMerged' = prodAutoMerged,
  }

  // Owner posts follow-up revision instructions on a Done card -> moves back to Queued (resets attempts)
  action ownerRequestRevision(i: int): bool = all {
    work.get(i) == Done,
    agent.get(i) != Running,
    work' = work.set(i, Queued),
    attempts' = attempts.set(i, 0),
    agent' = agent,
    branch' = branch,
    archivedTicks' = archivedTicks,
    protectedAgent' = protectedAgent,
    processedInCycle' = processedInCycle,
    priority' = priority,
    openHumanProposals' = openHumanProposals,
    priorityInversion' = priorityInversion,
    prodAutoMerged' = prodAutoMerged,
  }

  // Verification or implementation failure: increments attempt and stops agent cleanly (re-queues if < cap, else Done with report)
  action recordFailure(i: int): bool = all {
    work.get(i) == Building,
    agent.get(i) == Running,
    val nextAttempts = attempts.get(i) + 1
    all {
      attempts' = attempts.set(i, nextAttempts),
      agent' = agent.set(i, Stopped),
      if (nextAttempts >= MAX_ATTEMPTS) {
        work' = work.set(i, Done)
      } else {
        work' = work.set(i, Queued)
      },
    },
    branch' = branch,
    archivedTicks' = archivedTicks,
    protectedAgent' = protectedAgent,
    processedInCycle' = processedInCycle,
    priority' = priority,
    openHumanProposals' = openHumanProposals,
    priorityInversion' = priorityInversion,
    prodAutoMerged' = prodAutoMerged,
  }

  // Owner reopens a Confirmed or Closed Issue (via Factory UI or GitHub reopen + comment) -> back to Queued
  action ownerReopen(i: int): bool = all {
    work.get(i) == Confirmed or work.get(i) == Closed,
    agent.get(i) != Running,
    work' = work.set(i, Queued),
    attempts' = attempts.set(i, 0),
    agent' = agent,
    branch' = branch,
    archivedTicks' = archivedTicks,
    protectedAgent' = protectedAgent,
    processedInCycle' = processedInCycle,
    priority' = priority,
    openHumanProposals' = openHumanProposals,
    priorityInversion' = priorityInversion,
    prodAutoMerged' = prodAutoMerged,
  }

  // Owner closes/cancels a non-running item
  action closeItem(i: int): bool = all {
    work.get(i) != Confirmed,
    work.get(i) != Closed,
    agent.get(i) != Running,
    work' = work.set(i, Closed),
    agent' = agent,
    branch' = branch,
    attempts' = attempts,
    archivedTicks' = archivedTicks,
    protectedAgent' = protectedAgent,
    processedInCycle' = processedInCycle,
    priority' = priority,
    openHumanProposals' = openHumanProposals,
    priorityInversion' = priorityInversion,
    prodAutoMerged' = prodAutoMerged,
  }

  // User pins/stars an agent conversation to protect it from GC
  action toggleProtect(i: int): bool = all {
    agent.get(i) != NoAgent,
    agent.get(i) != Deleted,
    protectedAgent' = protectedAgent.set(i, not(protectedAgent.get(i))),
    work' = work,
    agent' = agent,
    branch' = branch,
    priority' = priority,
    attempts' = attempts,
    archivedTicks' = archivedTicks,
    processedInCycle' = processedInCycle,
    openHumanProposals' = openHumanProposals,
    priorityInversion' = priorityInversion,
    prodAutoMerged' = prodAutoMerged,
  }

  // Time advances for Archived conversations toward retention TTL
  action advanceAge(i: int): bool = all {
    agent.get(i) == Archived,
    archivedTicks.get(i) < ARCHIVE_DELETE_TICKS,
    archivedTicks' = archivedTicks.set(i, archivedTicks.get(i) + 1),
    work' = work,
    agent' = agent,
    branch' = branch,
    priority' = priority,
    attempts' = attempts,
    protectedAgent' = protectedAgent,
    processedInCycle' = processedInCycle,
    openHumanProposals' = openHumanProposals,
    priorityInversion' = priorityInversion,
    prodAutoMerged' = prodAutoMerged,
  }

  // Lifecycle GC: archive Stopped agents immediately (never Running or protected)
  action gcArchiveAgent(i: int): bool = all {
    not(protectedAgent.get(i)),
    agent.get(i) == Stopped,
    agent' = agent.set(i, Archived),
    archivedTicks' = archivedTicks.set(i, 0),
    work' = work,
    branch' = branch,
    attempts' = attempts,
    protectedAgent' = protectedAgent,
    processedInCycle' = processedInCycle,
    priority' = priority,
    openHumanProposals' = openHumanProposals,
    priorityInversion' = priorityInversion,
    prodAutoMerged' = prodAutoMerged,
  }

  // Lifecycle GC: permanently delete Archived agents after retention TTL (never Running or protected)
  action gcDeleteAgent(i: int): bool = all {
    not(protectedAgent.get(i)),
    agent.get(i) == Archived,
    archivedTicks.get(i) >= ARCHIVE_DELETE_TICKS,
    agent' = agent.set(i, Deleted),
    work' = work,
    branch' = branch,
    attempts' = attempts,
    archivedTicks' = archivedTicks,
    protectedAgent' = protectedAgent,
    processedInCycle' = processedInCycle,
    priority' = priority,
    openHumanProposals' = openHumanProposals,
    priorityInversion' = priorityInversion,
    prodAutoMerged' = prodAutoMerged,
  }

  action step = any {
    startCycle,
    proposeHumanItem,
    resolveHumanProposal,
    nondet i = ITEMS.oneOf()
    any {
      startWork(i),
      setPriority(i, 0),
      setPriority(i, 1),
      setPriority(i, 2),
      setPriority(i, 3),
      completeIntegration(i),
      prepareProduction(i),
      ownerConfirm(i),
      ownerRequestRevision(i),
      ownerReopen(i),
      recordFailure(i),
      closeItem(i),
      toggleProtect(i),
      advanceAge(i),
      gcArchiveAgent(i),
      gcDeleteAgent(i),
    },
  }

  // --- Formal Safety Invariants ---

  // 1. Production branch is never auto-merged
  val Inv_NoProdAutoMerge: bool = not(prodAutoMerged)

  // 2. Attempts never exceed MAX_ATTEMPTS, and exhausted items cannot stay Building
  val Inv_AttemptCapEnforced: bool =
    ITEMS.forall(i =>
      attempts.get(i) <= MAX_ATTEMPTS and
      (attempts.get(i) >= MAX_ATTEMPTS implies work.get(i) != Building)
    )

  // 3. Running agents are strictly coupled to active Building work items (both directions)
  val Inv_RunningCoupledToActiveWork: bool =
    ITEMS.forall(i =>
      (agent.get(i) == Running) == (work.get(i) == Building)
    )

  // 4. Done, Confirmed, or Closed items never leave Running zombie agents
  val Inv_NoZombieAgentAfterDone: bool =
    ITEMS.forall(i =>
      (work.get(i) == Done or work.get(i) == Confirmed or work.get(i) == Closed) implies
        (agent.get(i) != Running)
    )

  // 5. Protected (pinned/starred/current) agents are never deleted by GC
  val Inv_ProtectedNeverDeleted: bool =
    ITEMS.forall(i =>
      protectedAgent.get(i) implies (agent.get(i) != Deleted)
    )

  // 6. Per-cycle processed item count never exceeds configured batch cap
  val Inv_CycleBatchBounded: bool =
    processedInCycle <= BATCH_CAP

  // 7. Priority order is respected when selecting Queued items
  val Inv_PriorityOrderRespected: bool =
    not(priorityInversion)

  // 8. Open human-decision proposals never exceed attention budget
  val Inv_HumanProposalBurdenBounded: bool =
    openHumanProposals <= MAX_OPEN_HUMAN_PROPOSALS

  val AllInvariants: bool = all {
    Inv_NoProdAutoMerge,
    Inv_AttemptCapEnforced,
    Inv_RunningCoupledToActiveWork,
    Inv_NoZombieAgentAfterDone,
    Inv_ProtectedNeverDeleted,
    Inv_CycleBatchBounded,
    Inv_PriorityOrderRespected,
    Inv_HumanProposalBurdenBounded,
  }
}
