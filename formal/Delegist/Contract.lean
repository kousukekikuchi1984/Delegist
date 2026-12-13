import Lean

set_option warningAsError true

namespace Delegist

inductive Outcome where
  | completed | failed | unknown
  deriving DecidableEq, Repr

inductive Verdict where
  | completed | permissionDenied | agentError | incompleteTurn
  | artifactUnavailable | executionStateUnavailable
  deriving DecidableEq, Repr

def Verdict.outcome : Verdict → Outcome
  | .completed => .completed
  | .permissionDenied | .agentError | .incompleteTurn => .failed
  | .artifactUnavailable | .executionStateUnavailable => .unknown

inductive ExitClass where
  | zero | one | other
  deriving DecidableEq

def observedExit : Option Int → ExitClass
  | some 0 => .zero
  | some 1 => .one
  | _ => .other

inductive Terminal where
  | absent | endTurn | incomplete | promptError | cancelled
  deriving DecidableEq, Repr

structure Evidence where
  exitCode : Option Int
  terminal : Terminal
  streamValid : Bool
  denialSent : Bool
  artifactSaved : Bool

/-- Terminal evidence comes from the matching ACP prompt response. -/
def completionEvidence (e : Evidence) : Prop :=
  observedExit e.exitCode = .zero ∧ e.terminal = .endTurn ∧
    e.streamValid = true ∧ e.denialSent = false ∧ e.artifactSaved = true

def failureEvidence (e : Evidence) : Prop :=
  e.artifactSaved = true ∧
    (e.denialSent = true ∨
      (e.streamValid = true ∧
        ((observedExit e.exitCode = .zero ∧ e.terminal = .incomplete) ∨
          ((observedExit e.exitCode = .zero ∨ observedExit e.exitCode = .one) ∧
            e.terminal = .promptError))))

def classify (e : Evidence) : Verdict :=
  if !e.artifactSaved then .artifactUnavailable
  else if e.denialSent then .permissionDenied
  else if !e.streamValid then .executionStateUnavailable
  else
    match observedExit e.exitCode, e.terminal with
    | .zero, .endTurn => .completed
    | .zero, .incomplete => .incompleteTurn
    | .zero, .promptError | .one, .promptError => .agentError
    | _, _ => .executionStateUnavailable

theorem completed_iff (e : Evidence) :
    (classify e).outcome = .completed ↔ completionEvidence e := by
  obtain ⟨exit, terminal, valid, denied, saved⟩ := e
  cases h : observedExit exit <;> cases terminal <;> cases valid <;> cases denied <;>
    cases saved <;> simp [classify, Verdict.outcome, completionEvidence, h]

theorem failed_iff (e : Evidence) :
    (classify e).outcome = .failed ↔ failureEvidence e := by
  obtain ⟨exit, terminal, valid, denied, saved⟩ := e
  cases h : observedExit exit <;> cases terminal <;> cases valid <;> cases denied <;>
    cases saved <;> simp [classify, Verdict.outcome, failureEvidence, h]

theorem unknown_iff (e : Evidence) :
    (classify e).outcome = .unknown ↔ ¬ completionEvidence e ∧ ¬ failureEvidence e := by
  rw [← completed_iff, ← failed_iff]
  cases (classify e).outcome <;> simp

theorem lost_artifact_unknown (e : Evidence) (lost : e.artifactSaved = false) :
    classify e = .artifactUnavailable := by
  simp [classify, lost]

theorem denial_requires_local_write (e : Evidence) :
    classify e = .permissionDenied ↔ e.denialSent = true ∧ e.artifactSaved = true := by
  obtain ⟨exit, terminal, valid, denied, saved⟩ := e
  cases h : observedExit exit <;> cases terminal <;> cases valid <;> cases denied <;>
    cases saved <;> simp [classify, h]

theorem raw_exit_five_unknown (e : Evidence) (exit : e.exitCode = some 5)
    (denied : e.denialSent = false) (saved : e.artifactSaved = true) :
    classify e = .executionStateUnavailable := by
  cases e.terminal <;> simp [classify, observedExit, *]

/-- JSON punctuation and the final newline consume at most 59 bytes.
    Each other budget counts the encoded field value without surrounding quotes. -/
theorem receipt_budget (syntaxBytes status id error exitCode report : Nat)
    (hs : syntaxBytes ≤ 59) (ht : status ≤ 9) (hi : id ≤ 17)
    (he : error ≤ 27) (hx : exitCode ≤ 11) (hr : report ≤ 29) :
    syntaxBytes + status + id + error + exitCode + report ≤ 152 ∧
    syntaxBytes + status + id + error + exitCode + report ≤ 384 := by
  omega

/-- Refine the lifecycle's sessionReady boundary. A configuration exchange
    consumes no delegated turn. Only a verified run can reach submit. -/
inductive ModelGate where
  | discovery | unconstrained | rejected | selection (wanted reported : String) (contradiction : Bool)

def ModelGate.ready : ModelGate → Bool
  | .discovery | .rejected => false
  | .unconstrained => true
  | .selection wanted reported contradiction => wanted == reported && !contradiction

theorem no_dispatch_without_selection (wanted reported : String) (conflict : Bool)
    (h : wanted ≠ reported ∨ conflict = true) :
    (ModelGate.selection wanted reported conflict).ready = false := by
  rcases h with h | h <;> simp [ModelGate.ready, h]

theorem no_discovery_or_rejected_dispatch :
    ModelGate.discovery.ready = false ∧ ModelGate.rejected.ready = false := by
  exact ⟨rfl, rfl⟩

open Lean in
run_cmd do
  for theoremName in [``no_dispatch_without_selection, ``no_discovery_or_rejected_dispatch,
      ``completed_iff, ``failed_iff, ``unknown_iff, ``lost_artifact_unknown,
      ``denial_requires_local_write, ``raw_exit_five_unknown, ``receipt_budget] do
    for axiomName in ← collectAxioms theoremName do
      unless [``propext, ``Classical.choice, ``Quot.sound].contains axiomName do
        throwError "Unexpected proof dependency {axiomName} in {theoremName}"

end Delegist
