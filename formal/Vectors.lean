import Delegist.Contract

open Delegist

def resultLabel : Outcome → String
  | .completed => "completed"
  | .failed => "failed"
  | .unknown => "unknown"

def parseExit : String → Option ExitKind
  | "0" => some .clean
  | "1" => some .agentError
  | "5" => some .permissionDenied
  | "signal" => some .interrupted
  | number => number.toInt?.map (fun _ => .other)

def parseTerminal : String → Option Terminal
  | "absent" | "cancelled" => some .absent
  | "end_turn" => some .endTurn
  | "refusal" | "max_tokens" | "max_turn_requests" => some .incomplete
  | "prompt_error" => some .promptError
  | _ => none

def parseValidity : String → Option Bool
  | "valid" => some true
  | "invalid" => some false
  | _ => none

def checkVector (row : String) : Bool := Id.run do
  let [rawExit, rawTerminal, rawValid, expected, _] := row.splitOn "\t" | return false
  let some exit := parseExit rawExit | return false
  let some terminal := parseTerminal rawTerminal | return false
  let some streamValid := parseValidity rawValid | return false
  return resultLabel (classify ⟨exit, terminal, streamValid, true⟩) == expected

def main : IO Unit := do
  let vectors ← IO.FS.lines "../tests/fixtures/formal-outcomes.tsv"
  if vectors.isEmpty then
    throw (IO.userError "Missing outcome vectors")
  for vector in vectors do
    unless checkVector vector do
      throw (IO.userError s!"Outcome vector failed: {vector}")
  IO.println s!"Validated {vectors.size} shared outcome vectors"
