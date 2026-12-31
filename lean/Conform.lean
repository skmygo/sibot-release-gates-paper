import Gate.Model
/-!
Runs `Gate.step`, the function the theorems are about, over recorded traces.

    conform FILE...
Prints one line per trace that the model does not accept (name, position, event) and a summary line.
-/
open Gate

def flag (s : String) : Option Bool := match s with
  | "1" => some true
  | "0" => some false
  | _ => none

def parse (line : String) : Option Event := do
  let w := (line.splitOn " ")
  let n (i : Nat) : Option Nat := do (← w[i]?).toNat?
  let b (i : Nat) : Option Bool := do flag (← w[i]?)
  match ← w[0]? with
  | "item" => return .item (← n 1)
  | "start" => return .start (← n 1) (← n 2)
  | "claim" => return .claim (← n 1) (← n 2)
  | "unclaim" => return .unclaim (← n 1)
  | "lose" => return .lose (← n 1)
  | "back" => return .back (← n 1)
  | "finish" => return .finish (← n 1) (← b 2)
  | "revive" => return .revive (← n 1) (← n 2)
  | "settle" => match ← w[2]? with
      | "run" => return .settle (← n 1) (.run (← n 3))
      | "wait" => return .settle (← n 1) .wait
      | "ask" => return .settle (← n 1) .ask
      | "done" => return .settle (← n 1) .done
      | _ => none
  | "merge" => return .merge (← n 1)
  | "watch" => return .watch (← n 1) (← n 2) (← n 3)
  | "look" => return .look (← n 1) (← n 2) (← n 3) (← b 4)
  | "release" => return .release (← n 1) (← n 2) (← n 3) (← b 4)
  | "failed" => return .failed (← n 1) (← n 2)
  | "revert" => return .revert (← n 1) (← n 2)
  | "free" => return .free (← n 1) (← n 2)
  | "die" => return .die (← n 1)
  | "late" => return .late (← n 1) (← b 2)
  | "rebuilt" => return .rebuilt (← n 1) (← b 2)
  | "health" => return .health (← b 1)
  | "abandon" => return .abandon (← n 1)
  | _ => none

def header (line : String) : Option (String × Cfg) := do
  let w := line.splitOn " "
  let b (i : Nat) : Option Bool := do flag (← w[i]?)
  return (← w[1]?, { home := ← (← w[2]?).toNat?, platform := ← b 3, checks := ← b 4, pinned := ← b 5,
                     contained := ← b 6, truthful := ← b 7 })

structure Tally where
  traces : Nat := 0
  steps : Nat := 0
  rejected : Nat := 0

/-- One trace: stops at the first event the model refuses. -/
partial def follow (c : Cfg) (s : State) (es : List String) (k : Nat) : Nat × Option String := match es with
  | [] => (k, none)
  | e :: es => match (parse e).bind (step c s) with
      | some t => follow c t es (k + 1)
      | none => (k + 1, some e)

def main (files : List String) : IO UInt32 := do
  let mut t : Tally := {}
  for file in files do
    let text ← IO.FS.readFile file
    for block in (text.splitOn "trace ").drop 1 do
      let lines := (block.splitOn "\n").filter (· ≠ "")
      match lines with
      | [] => pure ()
      | h :: es =>
        let some (name, cfg) := header ("trace " ++ h) | IO.println s!"bad header: {h}"; return 2
        let (k, bad) := follow cfg {} es 0
        t := { t with traces := t.traces + 1, steps := t.steps + k }
        if let some e := bad then
          t := { t with rejected := t.rejected + 1 }
          IO.println s!"rejected {name} at {k}: {e}"
  IO.println s!"traces {t.traces} steps {t.steps} rejected {t.rejected}"
  return 0
