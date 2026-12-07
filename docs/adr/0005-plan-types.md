# 5. Plans follow published plan types

Date: 2026-12-06

Claude made each plan from scratch, inside the guardrails. The runner wants plans that follow published plans, which have a known shape: base, build, peak and taper. A plan type is one such plan. `plan_types.py` holds the catalog, and `docs/plan-types.md` gives the source of every value.

A plan type joins the catalog only when its own page or sheet gives every value: the weeks, the taper, the longest long run, the weekly volumes for the long run share, and the hard sessions. No source names base, build and peak, so code derives the phases by one rule for all of them. A plan known only from reviews or summaries waits.

Code checks the values that keep a plan safe and on its shape: the long run share, the longest long run, the taper weeks and the taper drop. The runner's own long run limits in the weekly template win over the plan type's. The other values, such as the hard sessions and the peak volume, guide Claude. A plan of more or fewer weeks than the published one keeps the published peak and taper; base and build share the other weeks.

A plan with no plan type keeps the defaults, so plans made before plan types do not change.

`guardrails.py` does not import the catalog. The managers turn a plan type into `PlanLimits`, and the guardrails, the prompt and the fake proposer read only those.
