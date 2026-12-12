module

public import Veil

set_option veil.smt.trust false
set_option veil.solver "grind+smt"

veil module Execution

enum phaseKind = {initial, validated, running, finalized, emitted}
enum protocolKind = {awaitingInitialize, initialized, sessionReady}
enum count = {zero, one, many}
enum terminalKind = {absent, endTurn, incomplete, promptError, cancelled}
enum exitKind = {pendingExit, clean, exitOne, exitFive, otherExit}
enum storageKind = {pendingStorage, saved, lost}
enum outcomeKind = {undecided, completed, failed, unknown}
enum accessKind = {restricted, expanded}

individual phase : phaseKind
individual protocol : protocolKind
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
individual cancelSent : Bool
individual streamValid : Bool
individual inputClosed : Bool
individual streamClosed : Bool
individual alive : Bool
individual outputWorks : Bool

#gen_state

after_init {
  phase := initial
  protocol := awaitingInitialize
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
  cancelSent := false
  streamValid := true
  inputClosed := false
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

-- The arguments abstract the Rust parser's correlation and payload checks.
action acceptInitialize (matchedV1 : Bool) {
  require alive ∧ phase = running ∧ protocol = awaitingInitialize
  require streamValid ∧ ¬ inputClosed
  if matchedV1 then
    protocol := initialized
  else
    streamValid := false
}

action acceptSession (validSession : Bool) {
  require alive ∧ phase = running ∧ protocol = initialized
  require streamValid ∧ ¬ inputClosed
  if validSession then
    protocol := sessionReady
  else
    streamValid := false
}

action submit {
  require alive ∧ phase = running ∧ processExit = pendingExit ∧ ¬ inputClosed
  require protocol = sessionReady
  require streamValid ∧ attempts = zero
  if attempts = zero then
    attempts := one
  else
    attempts := many
}

action terminalResponse (matching : Bool) (observed : terminalKind) {
  require alive ∧ phase = running ∧ attempts = one ∧ ¬ streamClosed
  require streamValid ∧ observed ≠ absent ∧ (¬ permissionRequested ∨ cancelSent)
  if matching ∧ terminal = absent then
    terminal := observed
  else
    streamValid := false
}

action requestPermission (sameSession : Bool) {
  require alive ∧ phase = running ∧ attempts = one ∧ ¬ inputClosed
  require streamValid ∧ terminal = absent
  if sameSession then
    permissionRequested := true
  else
    streamValid := false
}

-- A denial is evidence only after its complete response was written.
action denyPermission {
  require alive ∧ phase = running ∧ permissionRequested ∧ ¬ permissionRefused
  require streamValid ∧ ¬ inputClosed ∧ terminal = absent
  permissionRefused := true
}

action cancelPrompt {
  require alive ∧ phase = running ∧ permissionRefused ∧ ¬ cancelSent
  require streamValid ∧ ¬ inputClosed ∧ terminal = absent
  cancelSent := true
}

action processExited (observed : exitKind) {
  require alive ∧ phase = running ∧ processExit = pendingExit ∧ observed ≠ pendingExit
  processExit := observed
}

action closeInput {
  require alive ∧ phase = running ∧ ¬ inputClosed ∧ terminal ≠ absent
  inputClosed := true
}

action closeStream {
  require alive ∧ phase = running ∧ ¬ streamClosed
  if ¬ inputClosed then
    streamValid := false
  inputClosed := true
  streamClosed := true
}

-- Malformed frames, transport loss and expired deadlines invalidate the evidence.
action streamFailure {
  require alive ∧ phase = running ∧ storage = pendingStorage
  streamValid := false
}

action persistArtifact (observed : storageKind) {
  require alive ∧ phase = running ∧ inputClosed ∧ streamClosed ∧ processExit ≠ pendingExit
  require storage = pendingStorage ∧ observed ≠ pendingStorage
  storage := observed
}

action finalize {
  require alive ∧ phase = running ∧ storage ≠ pendingStorage
  if storage = lost then
    recordOutcome unknown
  else if permissionRefused then
    recordOutcome failed
  else if ¬ streamValid then
    recordOutcome unknown
  else if processExit = clean ∧ terminal = endTurn then
    recordOutcome completed
  else if (processExit = clean ∧ terminal = incomplete) ∨
      ((processExit = clean ∨ processExit = exitOne) ∧ terminal = promptError) then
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
safety [promptRequiresSession] attempts ≠ zero → protocol = sessionReady
-- INV-002
safety [receiptUnique] receipts ≠ many ∧ (receipts = one ↔ phase = emitted)
-- INV-004
safety [noFalseCompletion] outcome = completed →
  attempts = one ∧ processExit = clean ∧ terminal = endTurn ∧ streamValid ∧
    storage = saved ∧ streamClosed ∧ inputClosed ∧ ¬ permissionRefused
-- INV-005 and INV-007
safety [postLaunchFailureHasEvidence] outcome = failed ∧ storage = saved →
  permissionRefused ∨
    (streamValid ∧ ((processExit = clean ∧ terminal = incomplete) ∨
      ((processExit = clean ∨ processExit = exitOne) ∧ terminal = promptError)))
safety [lostArtifactIsUnknown] sealed ≠ undecided ∧ storage = lost → outcome = unknown
safety [terminalStable] (phase = finalized ∨ phase = emitted) ↔ sealed ≠ undecided
safety [sealedOutcome] outcome = sealed
-- INV-008
safety [fixedPermission] access = restricted
safety [denialRequiresRequest] permissionRefused → permissionRequested
safety [cancelRequiresDenial] cancelSent → permissionRefused
safety [savedDenialWins] sealed ≠ undecided ∧ storage = saved ∧ permissionRefused →
  outcome = failed

-- Validation and startup rejection can only finalize before the report is written.
invariant [preflightHasNoStoredReport]
  phase = initial ∨ phase = validated → storage = pendingStorage
invariant [terminalRequiresAttempt] terminal ≠ absent → attempts = one
invariant [recordedStorageRequiresShutdown] storage ≠ pendingStorage → streamClosed ∧ inputClosed

#gen_spec

#eval show IO Unit from do IO.println s!"Delegist timing model_start {← IO.monoMsNow}"

#model_check interpreted {} {} (sequential := true)

#eval show IO Unit from do IO.println s!"Delegist timing model_end {← IO.monoMsNow}"

sat trace [initialState] {}
sat trace [completedReceipt] {
  validate
  start
  acceptInitialize
  acceptSession
  submit
  processExited
  terminalResponse
  closeInput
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
  acceptInitialize
  acceptSession
  submit
  streamFailure
  closeStream
  processExited
  persistArtifact
  finalize
  emit
  assert (outcome = unknown ∧ streamValid = false ∧ storage = saved ∧ receipts = one)
}
sat trace [unsupportedProtocol] {
  validate
  start
  acceptInitialize
  closeStream
  processExited
  persistArtifact
  finalize
  emit
  assert (outcome = unknown ∧ protocol = awaitingInitialize ∧ attempts = zero)
}
sat trace [wrongPermissionSession] {
  validate
  start
  acceptInitialize
  acceptSession
  submit
  requestPermission
  closeStream
  processExited
  persistArtifact
  finalize
  emit
  assert (outcome = unknown ∧ ¬ streamValid ∧ ¬ permissionRequested ∧ ¬ permissionRefused)
}
sat trace [denialSurvivesTransportLoss] {
  validate
  start
  acceptInitialize
  acceptSession
  submit
  requestPermission
  denyPermission
  cancelPrompt
  streamFailure
  closeStream
  processExited
  persistArtifact
  finalize
  emit
  assert (outcome = failed ∧ cancelSent ∧ ¬ streamValid ∧ storage = saved)
}
sat trace [exitFiveWithEndTurn] {
  validate
  start
  acceptInitialize
  acceptSession
  submit
  terminalResponse
  closeInput
  closeStream
  processExited
  persistArtifact
  finalize
  emit
  assert (outcome = unknown ∧ processExit = exitFive ∧ terminal = endTurn ∧ streamValid)
}
sat trace [promptErrorWithCleanExit] {
  validate
  start
  acceptInitialize
  acceptSession
  submit
  terminalResponse
  closeInput
  closeStream
  processExited
  persistArtifact
  finalize
  emit
  assert (outcome = failed ∧ processExit = clean ∧ terminal = promptError ∧ streamValid)
}
sat trace [exitWaitTimeout] {
  validate
  start
  acceptInitialize
  acceptSession
  submit
  terminalResponse
  closeInput
  closeStream
  streamFailure
  processExited
  persistArtifact
  finalize
  emit
  assert (outcome = unknown ∧ processExit = clean ∧ terminal = endTurn ∧ ¬ streamValid ∧
    storage = saved)
}
sat trace [lostArtifact] {
  validate
  start
  acceptInitialize
  acceptSession
  submit
  terminalResponse
  closeInput
  closeStream
  processExited
  persistArtifact
  finalize
  emit
  assert (outcome = unknown ∧ processExit = clean ∧ terminal = endTurn ∧ streamValid ∧
    storage = lost)
}
sat trace [lostOutput] {
  rejectValidation
  loseOutput
  assert (phase = finalized ∧ ¬ outputWorks ∧ receipts = zero)
}

#eval show IO Unit from do IO.println s!"Delegist timing induction_start {← IO.monoMsNow}"

#check_invariants
#gen_theorems

open Lean in
run_cmd do
  logInfo m!"Delegist timing audit_start {← IO.monoMsNow}"
  let manager ← Veil.Verifier.readVCManager
  let compare := (← IO.getEnv "DELEGIST_REPLAY_COMPARISON") == some "1"
  let mut checked : Nat := 0
  let mut inventory := #[]
  for vc in manager.nodes.valuesArray do
    let .induction metadata := vc.metadata | continue
    unless metadata.kind == .primary do continue
    let name := `Execution ++ vc.name
    unless (← getEnv).contains name do
      throwError "Missing induction proof {name}"
    let dependencies ← collectAxioms name
    for dependency in dependencies do
      unless [``propext, ``Classical.choice, ``Quot.sound].contains dependency do
        throwError "Unexpected proof dependency {dependency} in {name}"
    if compare then
      inventory := inventory.push (name, dependencies)
    checked := checked + 1
  unless checked > 0 do
    throwError "No induction obligations were generated"
  logInfo m!"Audited {checked} Lean induction proofs"
  if compare then
    logInfo m!"Delegist replay inventory {(toJson inventory).compress}"
  logInfo m!"Delegist timing audit_end {← IO.monoMsNow}"

end Execution
