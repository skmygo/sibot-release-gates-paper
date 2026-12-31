import Gate.Model
/-!
Each of the four provisions of `release_once` is needed: without it, a few events release the same healthy commit twice.
One machine and at most one failure are enough, except for `pinned`, which takes two machines.
-/
namespace Gate

def full : Cfg := { home := 1, platform := false, checks := true, pinned := true, contained := true, truthful := true }

/-- Did this list of events happen in the model, and was a release repeated? -/
def repeats (c : Cfg) (es : List Event) : Bool := match exec c {} es with
  | some s => s.twice
  | none => false

/-- Item 1 is merged as commit 1 and its release (run 1) is with machine 1. -/
def merged : List Event := [.item 1, .start 1 1, .merge 7, .claim 1 1]

/-- The report of run 1 is lost, the dispatcher starts run 2 on machine `m`. -/
def again (m : Nat) : List Event := [.lose 1, .finish 1 false, .settle 1 (.run 2), .claim 2 m]

/-- The setting names no version to look for: the worker dies after the release, before its report. -/
theorem needs_checks : ∃ es, repeats { full with checks := false } es = true :=
  ⟨merged ++ [.look 1 1 1 false, .release 1 1 1 true, .die 1] ++ again 1 ++ [.look 1 2 1 true, .release 1 2 1 true], by decide⟩

/-- Two machines release the same repository: the silent one goes on with what it had started. -/
theorem needs_pinned : ∃ es, repeats { full with pinned := false } es = true :=
  ⟨merged ++ [.look 1 1 1 false] ++ again 2 ++ [.look 2 2 1 false, .release 2 2 1 true, .release 1 1 1 true], by decide⟩

/-- The release command outlives its worker: it finishes after the next one has looked. -/
theorem needs_contained : ∃ es, repeats { full with contained := false } es = true :=
  ⟨merged ++ [.look 1 1 1 false, .die 1] ++ again 1 ++ [.look 1 2 1 false, .late 1 true, .release 1 2 1 true], by decide⟩

/-- One look fails although the version is there (a time-out, a proxy error): no crash and no lost report needed. -/
theorem needs_truthful : ∃ es, repeats { full with truthful := false } es = true :=
  ⟨merged ++ [.look 1 1 1 false, .release 1 1 1 true, .free 1 1, .finish 1 true, .settle 1 (.run 2), .claim 2 1,
    .look 1 2 1 false, .release 1 2 1 true], by decide⟩

/-- What the worker looks for is not what the user was promised: with all four provisions, a commit that was rolled back
still counts as "there", because the running version contains it in its history. -/
theorem there_but_undone : ∃ es, (match exec full {} es with
    | some s => decide (1 ∈ s.undone) && decide (1 ≤ s.live) && s.ok && s.op 1 == some ⟨2, 1, false⟩
    | none => false) = true :=
  ⟨merged ++ [.look 1 1 1 false, .release 1 1 1 false, .revert 1 1, .release 1 1 2 true, .die 1] ++ again 1 ++ [.look 1 2 1 true],
    by decide⟩

end Gate
