import Lean

set_option warningAsError true

namespace Delegist

inductive Outcome where
  | completed | failed | unknown
  deriving DecidableEq, Repr

inductive ExitKind where
  | clean | agentError | permissionDenied | interrupted | other
  deriving DecidableEq, Repr

inductive Terminal where
  | absent | endTurn | incomplete | promptError
  deriving DecidableEq, Repr

structure Evidence where
  exit : ExitKind
  terminal : Terminal
  streamValid : Bool
  artifactSaved : Bool

/-- Terminal evidence comes from a correlated prompt response. -/
def completionEvidence (e : Evidence) : Prop :=
  e.exit = .clean ∧ e.terminal = .endTurn ∧ e.streamValid = true ∧ e.artifactSaved = true

def failureEvidence (e : Evidence) : Prop :=
  e.artifactSaved = true ∧
    (e.exit = .permissionDenied ∨
      (e.streamValid = true ∧
        ((e.exit = .clean ∧ e.terminal = .incomplete) ∨
          (e.exit = .agentError ∧ e.terminal = .promptError))))

def classify (e : Evidence) : Outcome :=
  if !e.artifactSaved then .unknown
  else if e.exit == .permissionDenied then .failed
  else if !e.streamValid then .unknown
  else
    match e.exit, e.terminal with
    | .clean, .endTurn => .completed
    | .clean, .incomplete | .agentError, .promptError => .failed
    | _, _ => .unknown

theorem completed_iff (e : Evidence) :
    classify e = .completed ↔ completionEvidence e := by
  obtain ⟨exit, terminal, valid, saved⟩ := e
  cases exit <;> cases terminal <;> cases valid <;> cases saved <;> simp [classify, completionEvidence]

theorem unknown_iff (e : Evidence) :
    classify e = .unknown ↔ ¬ completionEvidence e ∧ ¬ failureEvidence e := by
  obtain ⟨exit, terminal, valid, saved⟩ := e
  cases exit <;> cases terminal <;> cases valid <;> cases saved <;> simp [classify, completionEvidence, failureEvidence]

theorem lost_artifact_unknown (e : Evidence) (lost : e.artifactSaved = false) :
    classify e = .unknown := by
  simp [classify, lost]

/-- JSON punctuation and the final newline consume at most 59 bytes.
    Each other budget counts the encoded field value without surrounding quotes. -/
theorem receipt_budget (syntaxBytes status id error exitCode report : Nat)
    (hs : syntaxBytes ≤ 59) (ht : status ≤ 9) (hi : id ≤ 17)
    (he : error ≤ 27) (hx : exitCode ≤ 11) (hr : report ≤ 29) :
    syntaxBytes + status + id + error + exitCode + report ≤ 152 ∧
    syntaxBytes + status + id + error + exitCode + report ≤ 384 := by
  omega

open Lean in
run_cmd do
  for theoremName in [``completed_iff, ``unknown_iff, ``lost_artifact_unknown, ``receipt_budget] do
    for axiomName in ← collectAxioms theoremName do
      unless [``propext, ``Classical.choice, ``Quot.sound].contains axiomName do
        throwError "Unexpected proof dependency {axiomName} in {theoremName}"

end Delegist
