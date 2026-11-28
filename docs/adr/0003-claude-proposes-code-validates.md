# 3. Claude proposes plan changes and code validates them

Date: 2026-11-28

A plan that an LLM writes as free text can break training rules, and nothing can test it. Claude returns each plan and each adjustment as a structured proposal. Code calculates the pace zones, applies the guardrails and rejects a proposal that fails. Code also decides when an adjustment is necessary, so Claude runs only after a trigger.
