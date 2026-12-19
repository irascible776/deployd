# GhostShip | Codex handoff

**Owner:** Utkarsh  
**Prepared:** 19 December 2026  
**Status:** Design and planning. No GhostShip implementation or benchmark result has been verified.

GhostShip is a personal, self-hosted deployment platform for containerised HTTP applications. Its purpose is to automate the journey from a GitHub commit or container image to a healthy application with its own URL, monitoring, version history and failure recovery. Pull request previews and opt-in hibernation distinguish it from a basic CI/CD demo.

This package carries the technical context of the ChatGPT planning discussion into a Codex workspace. It consolidates the decisions, recommendations, alternatives and concepts from the available conversation. It includes a chronological conversation record with original user wording and selected assistant excerpts, plus a more complete organised technical specification. It is not a byte-for-byte export of the ChatGPT thread or its interactive widgets.

## Read in this order

| File | Purpose |
|---|---|
| [CONVERSATION.md](CONVERSATION.md) | Origin, project selection, user concerns, original requests, decisions and evolution of the design |
| [PROJECT_SPEC.md](PROJECT_SPEC.md) | Product requirements, scope, feature inventory, stack, JD mapping, decision register |
| [ARCHITECTURE.md](ARCHITECTURE.md) | HLD, LLD, database, API, CI/CD, orchestration, concurrency, recovery, security and infrastructure |
| [ENGINEERING_CONCEPTS.md](ENGINEERING_CONCEPTS.md) | SDE and DevOps concepts, what they mean, concrete application, trade-offs and interview questions |
| [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) | Ordered, verifiable implementation milestones and completion criteria |
| [TESTING_BENCHMARKS.md](TESTING_BENCHMARKS.md) | Test cases, failure injection, benchmark protocols, target metrics and honest reporting |
| [AGENTS.md](AGENTS.md) | Repository instructions and boundaries for Codex |

## Transfer to Codex

Extract the archive into the root of a new local GhostShip repository or an existing GhostShip workspace. Inspect existing files before merging if there is already an AGENTS.md. Open that workspace in Codex. Use this starter prompt.

> Read README.md, CONVERSATION.md, PROJECT_SPEC.md, ARCHITECTURE.md, ENGINEERING_CONCEPTS.md, IMPLEMENTATION_PLAN.md, TESTING_BENCHMARKS.md and AGENTS.md completely. This is the full technical handoff from our GhostShip planning conversation. Understand the project, the chosen direction, every SDE/DevOps concept and the rationale, constraints, open decisions and benchmark targets. Inspect the repository for any existing implementation. Summarise the proposed MVP, any conflicts or gaps and the remaining decisions in simple English. Continue the design discussion with me. Do not start implementation or provision paid infrastructure yet. When I authorise implementation, follow the phased plan, test each increment and record real evidence.

This archive contains planning documents only. No code, AWS credentials, personal CV, or cloud resources are included. No repository has been created or modified by this handoff.

## Status vocabulary

- **Chosen:** The user selected GhostShip and its general purpose. The user wants a strong, feasible SDE + DevOps portfolio project with free or low-cost development.
- **Proposed:** A concrete implementation approach from the discussion. Review material open choices before building the relevant feature.
- **MVP:** The minimum runnable system that demonstrates real deployment orchestration.
- **Next:** A valuable extension after the MVP, included in the intended portfolio scope.
- **Future:** Deliberately deferred. Avoid adding it to the first release without a reason.
- **Measured:** Requires a reproducible test and stored evidence. At handoff there are zero measured GhostShip results.

Use the decision register in PROJECT_SPEC.md when settling questions. Use ARCHITECTURE.md as the provisional technical contract. If the discussion and the detailed plan differ, preserve the user's confirmed preference and explain any proposed refinement.
