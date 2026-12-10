module

public import Veil

set_option veil.smt.trust false

veil module Execution

enum phaseKind = {initial, validated, running, finalized, emitted}
enum count = {zero, one, many}
enum terminalKind = {absent, endTurn, incomplete, promptError}
enum exitKind = {pendingExit, clean, agentError, permissionDenied, timeout, interrupted, otherExit}
enum storageKind = {pendingStorage, saved, lost}
enum outcomeKind = {undecided, completed, failed, unknown}
enum accessKind = {restricted, expanded}

individual phase : phaseKind
individual attempts : count
individual receipts : count
individual terminal : terminalKind
individual processExit : exitKind
individual storage : storageKind
individual outcome : outcomeKind
individual sealed : outcomeKind
individual access : accessKind
individual permissionRequested : Bool
individual permissionRefused : Bool
individual streamValid : Bool
individual streamClosed : Bool
individual alive : Bool
individual outputWorks : Bool

#gen_state

after_init {
  phase := initial
  attempts := zero
  receipts := zero
  terminal := absent
  processExit := pendingExit
  storage := pendingStorage
  outcome := undecided
  sealed := undecided
  access := restricted
  permissionRequested := false
  permissionRefused := false
  streamValid := true
  streamClosed := false
  alive := true
  outputWorks := true
}

procedure recordOutcome (result : outcomeKind) {
  outcome := result
  sealed := result
  phase := finalized
}

action validate {
  require alive ∧ phase = initial
  phase := validated
}

action rejectValidation {
  require alive ∧ phase = initial
  recordOutcome failed
}

action start {
  require alive ∧ phase = validated
  phase := running
}

action startupFailure {
  require alive ∧ phase = validated
  recordOutcome failed
}

action submit {
  require alive ∧ phase = running ∧ processExit = pendingExit ∧ ¬ streamClosed
  require attempts = zero
  if attempts = zero then
    attempts := one
  else
    attempts := many
}

action terminalResponse (observed : terminalKind) {
  require alive ∧ phase = running ∧ attempts = one ∧ ¬ streamClosed ∧ observed ≠ absent
  if terminal = absent then
    terminal := observed
  else
    streamValid := false
}

action processExited (observed : exitKind) {
  require alive ∧ phase = running ∧ processExit = pendingExit ∧ observed ≠ pendingExit
  processExit := observed
}

action closeStream {
  require alive ∧ phase = running ∧ ¬ streamClosed
  streamClosed := true
}

-- A malformed frame or transport loss makes subsequent evidence insufficient.
action streamFailure {
  require alive ∧ phase = running ∧ ¬ streamClosed
  streamValid := false
}

action requestPermission {
  require alive ∧ phase = running ∧ attempts = one ∧ ¬ streamClosed
  permissionRequested := true
}

action denyPermission {
  require alive ∧ phase = running ∧ permissionRequested
  permissionRefused := true
}

action persistArtifact (observed : storageKind) {
  require alive ∧ phase = running ∧ streamClosed ∧ processExit ≠ pendingExit
  require storage = pendingStorage ∧ observed ≠ pendingStorage
  storage := observed
}

action finalize {
  require alive ∧ phase = running ∧ storage ≠ pendingStorage
  if storage = lost then
    recordOutcome unknown
  else if processExit = permissionDenied then
    recordOutcome failed
  else if ¬ streamValid then
    recordOutcome unknown
  else if processExit = clean ∧ terminal = endTurn then
    recordOutcome completed
  else if (processExit = clean ∧ terminal = incomplete) ∨
      (processExit = agentError ∧ terminal = promptError) then
    recordOutcome failed
  else
    recordOutcome unknown
}

action emit {
  require alive ∧ outputWorks ∧ phase = finalized
  if receipts = zero then
    receipts := one
  else
    receipts := many
  phase := emitted
}

action lateEvent {
  require alive ∧ (phase = finalized ∨ phase = emitted)
  pure ()
}

action loseOutput {
  require alive ∧ outputWorks
  outputWorks := false
}

action crash {
  require alive
  alive := false
}

-- INV-001 and INV-006
safety [singleTurn] attempts ≠ many
-- INV-002
safety [receiptUnique] receipts ≠ many ∧ (receipts = one ↔ phase = emitted)
-- INV-004
safety [noFalseCompletion] outcome = completed →
  attempts = one ∧ processExit = clean ∧ terminal = endTurn ∧ streamValid ∧ storage = saved
-- INV-005 and INV-007
safety [terminalStable] (phase = finalized ∨ phase = emitted) ↔ sealed ≠ undecided
safety [sealedOutcome] outcome = sealed
-- INV-008
safety [fixedPermission] access = restricted
safety [denialRequiresRequest] permissionRefused → permissionRequested

-- A correlated response can only be retained after a submitted attempt.
invariant [terminalRequiresAttempt] terminal ≠ absent → attempts = one

#gen_spec

#model_check interpreted {} {} (sequential := true)

sat trace [initialState] {}
sat trace [completedReceipt] {
  validate
  start
  submit
  processExited
  terminalResponse
  closeStream
  persistArtifact
  finalize
  emit
  assert (outcome = completed ∧ receipts = one)
}
sat trace [failedReceipt] {
  rejectValidation
  emit
  assert (outcome = failed ∧ receipts = one)
}
sat trace [unknownReceipt] {
  validate
  start
  submit
  streamFailure
  closeStream
  processExited
  persistArtifact
  finalize
  emit
  assert (outcome = unknown ∧ streamValid = false ∧ storage = saved ∧ receipts = one)
}
sat trace [lostOutput] {
  rejectValidation
  loseOutput
  assert (phase = finalized ∧ ¬ outputWorks ∧ receipts = zero)
}

#check_invariants
#gen_theorems

open Lean in
run_cmd do
  let manager ← Veil.Verifier.readVCManager
  let mut checked : Nat := 0
  for vc in manager.nodes.valuesArray do
    let .induction metadata := vc.metadata | continue
    unless metadata.kind == .primary do continue
    let name := `Execution ++ vc.name
    unless (← getEnv).contains name do
      throwError "Missing induction proof {name}"
    for dependency in ← collectAxioms name do
      unless [``propext, ``Classical.choice, ``Quot.sound].contains dependency do
        throwError "Unexpected proof dependency {dependency} in {name}"
    checked := checked + 1
  unless checked > 0 do
    throwError "No induction obligations were generated"
  logInfo m!"Audited {checked} Lean induction proofs"


end Execution
