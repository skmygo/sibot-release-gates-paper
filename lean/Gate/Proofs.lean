import Gate.Model
/-! The properties, for any number of machines and any list of events (disconnections, restarts, deaths, reports). -/
namespace Gate

theorem reach_induct {c : Cfg} {P : State → Prop} (h0 : P {}) (hs : ∀ s e t, P s → step c s e = some t → P t) :
    ∀ s, Reach c s → P s := by
  rintro s ⟨es, h⟩
  have key : ∀ es s0, P s0 → exec c s0 es = some s → P s := by
    intro es
    induction es with
    | nil => intro s0 h0 h; simp [exec] at h; exact h ▸ h0
    | cons e es ih =>
      intro s0 h0 h
      simp only [exec] at h
      split at h
      · next t ht => exact ih t (hs _ _ _ h0 ht) h
      · exact absurd h (by simp)
  exact key es {} h0 h

/-! ### Release once -/

structure RelInv (c : Cfg) (s : State) : Prop where
  once : s.twice = false
  bound : s.live ≤ s.head
  home : c.platform = false → ∀ m o, s.op m = some o → m = c.home
  aim : ∀ m o, s.op m = some o → o.commit ≤ s.head
  go : ∀ m o, s.op m = some o → o.go = true → c.platform = false ∧ ¬ (o.commit ≤ s.live ∧ s.ok = true)

theorem relInv_step {c : Cfg} (h1 : c.checks = true) (h2 : c.pinned = true) (h3 : c.contained = true)
    (h4 : c.truthful = true) : ∀ s e t, RelInv c s → step c s e = some t → RelInv c t := by
  intro s e t ⟨once, bound, home, aim, go⟩ h
  cases e <;> simp only [step, State.begin, State.switch] at h <;> (repeat' split at h) <;>
    first
    | (cases h; done)
    | (simp only [Option.some.injEq] at h; subst h; constructor <;> grind [upd])

/-- **Release once.**  With all four provisions, no change that is in place and healthy is released again, whatever
the number of machines and whatever is lost, repeated or restarted. -/
theorem release_once {c : Cfg} (h1 : c.checks = true) (h2 : c.pinned = true) (h3 : c.contained = true)
    (h4 : c.truthful = true) : ∀ s, Reach c s → s.twice = false := fun s hs =>
  (reach_induct (P := RelInv c) (by constructor <;> simp) (relInv_step h1 h2 h3 h4) s hs).once

/-! ### Merge once -/

/-- **Merge once.**  No pull request is merged twice. -/
theorem merge_once {c : Cfg} : ∀ s, Reach c s → s.merged.Nodup := by
  apply reach_induct (P := fun s => s.merged.Nodup)
  · simp
  · intro s e t hs h
    cases e <;> simp only [step, State.begin, State.switch] at h <;> grind

/-! ### The dispatcher -/

structure DispInv (s : State) : Prop where
  cur_live : ∀ i r, s.cur i = some r → (s.run r).live = true ∧ s.item r = i
  live_cur : ∀ r, (s.run r).live = true → s.cur (s.item r) = some r
  taken : ∀ r, r ∈ s.accepted → s.run r = .over
  nodup : s.accepted.Nodup
  busy : ∀ i, s.stage i = .busy → s.cur i ≠ none ∨ s.unread i ≠ none
  unread : ∀ i r, s.unread i = some r → s.run r = .over ∧ s.item r = i

theorem dispInv_step {c : Cfg} : ∀ s e t, DispInv s → step c s e = some t → DispInv t := by
  intro s e t ⟨h1, h2, h3, h4, h5, h6⟩ h
  cases e <;> simp only [step, State.begin, State.switch] at h <;> (repeat' split at h) <;>
    first
    | (cases h; done)
    | (simp only [Option.some.injEq] at h; subst h; constructor <;> grind [upd, Run.live])

theorem dispInv {c : Cfg} : ∀ s, Reach c s → DispInv s :=
  reach_induct (by constructor <;> simp [Run.live]) dispInv_step

/-- **One open run.**  Two runs of one item are never open at the same time. -/
theorem one_open_run {c : Cfg} : ∀ s, Reach c s → ∀ r₁ r₂, (s.run r₁).live = true → (s.run r₂).live = true →
    s.item r₁ = s.item r₂ → r₁ = r₂ := by
  intro s hs r₁ r₂ l₁ l₂ e
  have inv := dispInv s hs
  have a := inv.live_cur r₁ l₁
  have b := inv.live_cur r₂ l₂
  rw [e, b] at a
  exact (Option.some.inj a).symm

/-- **Report once.**  No run's report is stored twice, and a run whose report is stored stays closed. -/
theorem report_once {c : Cfg} : ∀ s, Reach c s → s.accepted.Nodup ∧ ∀ r ∈ s.accepted, s.run r = .over :=
  fun s hs => ⟨(dispInv s hs).nodup, (dispInv s hs).taken⟩

/-- **Never abandoned.**  An item that is being worked on has an open run or a finished one still to be processed. -/
theorem never_abandoned {c : Cfg} : ∀ s, Reach c s → ∀ i, s.stage i = .busy →
    ∃ r, s.item r = i ∧ ((s.run r).live = true ∨ s.unread i = some r) := by
  intro s hs i hb
  have inv := dispInv s hs
  rcases inv.busy i hb with h | h
  · obtain ⟨r, hr⟩ := Option.ne_none_iff_exists'.mp h
    exact ⟨r, (inv.cur_live i r hr).2, .inl (inv.cur_live i r hr).1⟩
  · obtain ⟨r, hr⟩ := Option.ne_none_iff_exists'.mp h
    exact ⟨r, (inv.unread i r hr).2, .inr hr⟩

end Gate
