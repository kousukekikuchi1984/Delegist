import Delegist.Contract

open Delegist

def outcomeLabel : Outcome → String
  | .completed => "completed"
  | .failed => "failed"
  | .unknown => "unknown"

def errorLabel : Verdict → String
  | .completed => "-"
  | .permissionDenied => "PERMISSION_DENIED"
  | .agentError => "AGENT_ERROR"
  | .incompleteTurn => "INCOMPLETE_TURN"
  | .artifactUnavailable => "ARTIFACT_UNAVAILABLE"
  | .executionStateUnavailable => "EXECUTION_STATE_UNAVAILABLE"

def parseExit : String → Option (Option Int)
  | "signal" => some none
  | number => number.toInt?.map some

def parseTerminal : String → Option Terminal
  | "absent" => some .absent
  | "cancelled" => some .cancelled
  | "end_turn" => some .endTurn
  | "refusal" | "max_tokens" | "max_turn_requests" => some .incomplete
  | "prompt_error" => some .promptError
  | _ => none

def parseFlag (yes no value : String) : Option Bool :=
  if value == yes then some true else if value == no then some false else none

def checkVector (row : String) : Bool := Id.run do
  let [rawExit, rawTerminal, rawValid, rawDenial, expected, expectedError] :=
    row.splitOn "\t" | return false
  let some exit := parseExit rawExit | return false
  let some terminal := parseTerminal rawTerminal | return false
  let some streamValid := parseFlag "valid" "invalid" rawValid | return false
  let some denied := parseFlag "denied" "no_denial" rawDenial | return false
  let verdict := classify ⟨exit, terminal, streamValid, denied, true⟩
  return outcomeLabel verdict.outcome == expected && errorLabel verdict == expectedError

def main : IO Unit := do
  let vectors ← IO.FS.lines "../tests/fixtures/formal-outcomes.tsv"
  if vectors.isEmpty then
    throw (IO.userError "Missing outcome vectors")
  for vector in vectors do
    unless checkVector vector do
      throw (IO.userError s!"Outcome vector failed: {vector}")
  IO.println s!"Validated {vectors.size} shared outcome vectors"
