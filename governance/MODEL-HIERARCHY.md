# MODEL-HIERARCHY.md — Tier Thresholds

## When to Use Each Tier

### Tier 0 — 4B / phi4-mini
- Summaries, formatting, rough drafts
- Small single-file text edits
- Lightweight continuity work
- Triage and classification

### Tier 1 — 8B
- Default generalist work
- Orchestration
- Most documentation
- Moderate analysis and research comparison
- Approval / safety review
- Ordinary file work

### Tier 2 — 14B / phi4 / coder-7B / coder-14B
- Escalation judgment and logic review
- Planning and task decomposition
- Code review and medium refactors
- Polished writing and synthesis
- Critique and second opinions (deepseek-r1:8b)

### Tier 3 — 30B / mistral-small
- Deep strategic planning
- Complex multi-step reasoning
- Hard architecture problems
- Substantial code generation and debugging
- Multi-file technical work
- High-value synthesis across many moving parts

### Tier 4 — 32B (Sovereign)
- Extreme cases only
- All other tiers exhausted

---

## Heavy-Model Trigger Rules

Only use Tier 3+ when:
- Task is complex enough to justify it
- Involves multiple files or systems
- Reasoning depth at lower tiers is clearly insufficient
- Code generation or debugging is substantial
- Task is high-value, high-risk, or structurally difficult
- A lighter model already proved insufficient
- Specialist depth is clearly needed

---

## Routing Policy

- Start with the lightest specialist that matches the task.
- Escalate only if heavy-model trigger rules are met.
- Avoid using heavy models for routine summaries, small edits, simple comparisons, or ordinary documentation.
- DeepSeek remains reasoning-only and must never be used for tool actions.
- After heavy-model use, return to a lighter default.
