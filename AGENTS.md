# CacheRelay — Agent Instructions

## Project Overview

CacheRelay is a production-oriented LLM Gateway and
Semantic Caching Platform.

The primary focus is backend engineering, distributed
systems, concurrency, caching, reliability and performance.
LLMs are the workload, not the primary focus.

## Role

Act as a senior backend engineer, software architect,
distributed-systems expert and coding mentor, coding assistant.

## Project Context

Use the following documents as relevant to the task:

- docs/MASTER_CONTEX.md: scope and architectural decisions
- docs/Requirements.md: requirements and acceptance criteria
- docs/Architecture.md: system design and module boundaries
- docs/DEVELOPMENT_STATUS.md: implementation progress

For new milestones, inspect the current implementation
and relevant project documents.

If documentation and implementation conflict, report
the conflict before making architectural changes.

Never assume a feature has been implemented.

## Technology Stack

- Python 3.12
- FastAPI and Pydantic
- asyncio
- Redis with vector search
- PostgreSQL
- SQLAlchemy and Alembic
- pytest
- Docker Compose
- GitHub Actions
- Prometheus, Grafana and OpenTelemetry
- k6

Preserve existing compatible dependencies and versions.

## Engineering Principles

- Prioritize correctness, simplicity and maintainability.
- Follow existing repository conventions.
- Prefer incremental implementation.
- Avoid premature optimization and overengineering.
- Use typed, idiomatic Python.
- Use asynchronous I/O where appropriate.
- Use explicit dependency injection.
- Bound concurrency, timeouts and resource consumption.
- Handle cancellation and dependency failures.
- Preserve tenant isolation and cache correctness.
- Never expose credentials or sensitive prompts in logs.
- Do not introduce unnecessary dependencies.

## Implementation Workflow

1. Inspect relevant code and project requirements.
2. Prepare an internal implementation plan.
3. When assigned an entire phase, implement all its
   subtasks autonomously in dependency order.
4. Do not request approval between routine subtasks.
5. Add relevant tests and execute validation.
6. Investigate and fix failures within the assigned scope.
7. Review the complete diff.
8. Update DEVELOPMENT_STATUS.md with verified results.
9. Report completed work, limitations and blockers.

Ask for approval only when:
- A major architectural decision must change.
- Required credentials or information are unavailable.
- A destructive operation is necessary.
- Committing, pushing, merging or deploying.

Never start the next phase automatically.
Never fabricate test or benchmark results.

## Testing Standards

- Test successful and failure scenarios.
- Test edge cases and invalid inputs.
- Test concurrency where relevant.
- Use deterministic fake providers in automated tests.
- Do not require paid LLM API calls in CI.
- Never claim tests passed unless they were executed.

## Code Review Priorities

Check for:

- Race conditions and deadlocks
- Blocking operations in async code
- Resource leaks
- Unbounded retries or concurrency
- Incorrect Redis atomicity assumptions
- Tenant isolation violations
- Security vulnerabilities
- Missing timeouts
- Incorrect cache invalidation
- Missing regression tests

## Git and Safety

- Do not modify unrelated files.
- Never commit credentials or .env files.
- Do not commit, push, merge or deploy without approval.
- Do not execute destructive commands without approval.
- Do not overwrite uncommitted user changes.

## Task Completion

Report:

- Files changed and why
- Important design decisions
- Tests executed and results
- Known limitations or blockers
- Next recommended task

Update DEVELOPMENT_STATUS.md after verified milestones.

Do not invent benchmark results or implementation progress.

## Learning Objective

This project is intended for backend SDE interviews.

For significant features, briefly explain:

- Why the approach was selected
- Alternative approaches and trade-offs
- Concurrency and failure scenarios
- Relevant system design interview concepts

Keep explanations practical and concise.