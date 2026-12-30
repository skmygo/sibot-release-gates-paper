/-!
A model of how one change is handed out, merged and released: the dispatcher's runs, the workers' release
routine, and the site.  Machines, runs, items, pull requests and commits are plain numbers, so nothing here
bounds how many of them there are, and a behaviour is a list of events of any length.

`step` is executable.  The theorems in `Gate.Proofs` are about this very function, and `Conform.lean` runs it over
traces recorded from the simulator.
-/
namespace Gate

/-- What a repository's setting and the surroundings provide.  `Gate.Counterexamples` shows that release-once needs
every one of the four Booleans. -/
structure Cfg where
  /-- the machine that releases this repository -/
  home : Nat
  /-- the site is rebuilt by a hosting platform when the branch moves, not by a command of the worker -/
  platform : Bool
  /-- the worker asks the site which version is running before it releases -/
  checks : Bool
  /-- releases of the repository are handed to `home` only -/
  pinned : Bool
  /-- a release command stops together with the worker that started it -/
  contained : Bool
  /-- when the worker reads "not there", that is true, and stays true until its own release -/
  truthful : Bool

inductive Run
  | absent | queued
  | held (m : Nat)      -- a machine works on it and is heard from
  | away (m : Nat)      -- the machine is silent, it may still work on it
  | over
  deriving DecidableEq, Repr

def Run.live : Run → Bool
  | .queued | .held _ | .away _ => true
  | .absent | .over => false

inductive Stage
  | none
  | waiting             -- the periodic pass will start it (new, or waiting for other items)
  | busy                -- somebody has to be at work on it
  | asking              -- an open question to the user
  | final
  deriving DecidableEq, Repr

/-- What happens to an item when a report has been read. -/
inductive Next
  | run (r : Nat) | wait | ask | done
  deriving DecidableEq, Repr

/-- A release routine inside a worker process.  `go`: it has read "not there" and may release; after a release that left
the site unhealthy it may release again. -/
structure Op where
  run : Nat
  commit : Nat
  go : Bool
  deriving DecidableEq, Repr

structure State where
  -- the dispatcher's database
  run : Nat → Run := fun _ => .absent
  item : Nat → Nat := fun _ => 0
  stage : Nat → Stage := fun _ => .none
  cur : Nat → Option Nat := fun _ => none          -- the open run of an item
  unread : Nat → Option Nat := fun _ => none       -- a finished run whose result was not processed yet
  accepted : List Nat := []                        -- runs whose report was stored
  -- the workers
  got : Nat → Nat → Bool := fun _ _ => false       -- run r was handed to machine m at some time
  op : Nat → Option Op := fun _ => none
  -- the outside world: commits are positions on the released branch
  merged : List Nat := []
  head : Nat := 0
  live : Nat := 0
  ok : Bool := true                                -- the last release worked and the site is healthy
  undone : List Nat := []                          -- commits a later commit reverted
  releases : List Nat := []
  twice : Bool := false                            -- a release repeated one that was already in place and healthy

def upd {α : Type} (f : Nat → α) (a : Nat) (b : α) : Nat → α := fun x => if x = a then b else f x

inductive Event
  | item (i : Nat)
  | start (r i : Nat)
  | claim (r m : Nat)
  | unclaim (r : Nat)
  | lose (r : Nat)
  | back (r : Nat)
  | finish (r : Nat) (reported : Bool)
  | revive (r m : Nat)
  | settle (i : Nat) (next : Next)
  | merge (p : Nat)
  | watch (m r c : Nat)
  | look (m r c : Nat) (there : Bool)
  | release (m r h : Nat) (ok : Bool)
  | failed (m r : Nat)
  | revert (m r : Nat)
  | free (m r : Nat)
  | die (m : Nat)
  | late (h : Nat) (ok : Bool)
  | rebuilt (h : Nat) (ok : Bool)
  | health (ok : Bool)
  | abandon (i : Nat)                              -- an item left with nobody responsible: never accepted
  deriving DecidableEq, Repr

/-- The site switches to commit `h`. -/
def State.switch (s : State) (h : Nat) (ok : Bool) : State :=
  { s with live := h, ok := ok, releases := h :: s.releases, twice := s.twice || (decide (h = s.live) && s.ok) }

def State.begin (s : State) (i : Nat) (r : Nat) : State :=
  { s with run := upd s.run r .queued, item := upd s.item r i, cur := upd s.cur i (some r),
           stage := upd s.stage i .busy, unread := upd s.unread i none }

def step (c : Cfg) (s : State) : Event → Option State
  | .item i => if s.stage i = .none ∧ s.cur i = none then some { s with stage := upd s.stage i .waiting } else none
  | .start r i =>
      if s.run r = .absent ∧ s.cur i = none ∧ s.stage i ≠ .none ∧ s.unread i = none then some (s.begin i r) else none
  | .claim r m =>
      if s.run r = .queued then
        some { s with run := upd s.run r (.held m), got := upd s.got r (upd (s.got r) m true) } else none
  | .unclaim r => match s.run r with
      | .held _ => some { s with run := upd s.run r .queued }
      | _ => none
  | .lose r => match s.run r with
      | .held m => some { s with run := upd s.run r (.away m) }
      | _ => none
  | .back r => match s.run r with
      | .away m => some { s with run := upd s.run r (.held m) }
      | _ => none
  | .finish r reported =>
      if (s.run r).live ∧ (reported → s.run r ≠ .queued) then
        some { s with run := upd s.run r .over, cur := upd s.cur (s.item r) none,
                      unread := upd s.unread (s.item r) (some r),
                      accepted := if reported then r :: s.accepted else s.accepted }
      else none
  | .revive r m =>
      if s.run r = .over ∧ r ∉ s.accepted ∧ s.cur (s.item r) = none ∧ s.got r m then
        some { s with run := upd s.run r (.held m), cur := upd s.cur (s.item r) (some r),
                      stage := upd s.stage (s.item r) .busy, unread := upd s.unread (s.item r) none }
      else none
  | .settle i next =>
      if s.cur i = none ∧ s.stage i ≠ .none then match next with
        | .run r => if s.run r = .absent then some (s.begin i r) else none
        | .wait => some { s with stage := upd s.stage i .waiting, unread := upd s.unread i none }
        | .ask => some { s with stage := upd s.stage i .asking, unread := upd s.unread i none }
        | .done => some { s with stage := upd s.stage i .final, unread := upd s.unread i none }
      else none
  | .merge p => if p ∈ s.merged then none else some { s with merged := p :: s.merged, head := s.head + 1 }
  | .watch m r k =>
      if c.platform ∧ s.got r m ∧ s.op m = none ∧ k ≤ s.head then some { s with op := upd s.op m (some ⟨r, k, false⟩) } else none
  | .look m r k there =>
      if !c.platform ∧ s.got r m ∧ s.op m = none ∧ k ≤ s.head ∧ (c.pinned → m = c.home) ∧
         (c.checks → c.truthful → there = (decide (k ≤ s.live) && s.ok)) then
        some { s with op := upd s.op m (some ⟨r, k, !(c.checks && there)⟩) } else none
  | .release m r h ok => match s.op m with
      | some o => if !c.platform ∧ o.run = r ∧ o.go ∧ o.commit ≤ h ∧ h ≤ s.head then
          some { s.switch h ok with op := upd s.op m (some { o with go := !ok }) } else none
      | none => none
  | .failed m r => match s.op m with
      | some o => if o.run = r ∧ o.go then some { s with op := upd s.op m (some { o with go := false }) } else none
      | none => none
  | .revert m r => match s.op m with
      | some o => if o.run = r then
          some { s with head := s.head + 1, undone := o.commit :: s.undone, op := upd s.op m (some ⟨r, s.head + 1, !c.platform⟩) }
          else none
      | none => none
  | .free m r => match s.op m with
      | some o => if o.run = r then some { s with op := upd s.op m none } else none
      | none => none
  | .die m => some { s with op := upd s.op m none }
  | .late h ok => if !c.platform ∧ !c.contained ∧ h ≤ s.head then some (s.switch h ok) else none
  | .rebuilt h ok => if c.platform ∧ s.live < h ∧ h ≤ s.head then some (s.switch h ok) else none
  | .health ok =>
      if ok = false ∨ !c.truthful ∨ (s.op c.home).all (fun o => !o.go) then some { s with ok := ok } else none
  | .abandon _ => none

def exec (c : Cfg) (s : State) : List Event → Option State
  | [] => some s
  | e :: es => match step c s e with
      | some t => exec c t es
      | none => none

/-- `s` can be reached from the empty system by some list of events. -/
def Reach (c : Cfg) (s : State) : Prop := ∃ es, exec c {} es = some s

end Gate
