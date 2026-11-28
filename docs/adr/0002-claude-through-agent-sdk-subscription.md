# 2. Call Claude through the Agent SDK on the Claude subscription

Date: 2026-11-28

The app must not add a monthly fee, so it cannot use a paid API key. It calls Claude through the Claude Agent SDK for Python, which uses the login of the Claude CLI on the same host. As a result, a Claude CLI login must exist on the LXC, and the app must keep its Claude calls few because they share the subscription limits.
