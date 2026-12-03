# ADR-001: Python 3.14+ as Primary Language

**Status:** Accepted
**Date:** 2026-07-16

## Context
Need to select a primary programming language for BIXOHEROAI that supports modern AI/ML libraries, async programming, and long-term maintenance.

## Decision
Use Python 3.14+ as the primary programming language.

## Rationale
- Excellent AI/ML ecosystem (numpy, pytorch, transformers)
- FastAPI for async web services
- Strong typing support
- Large community
- qwen3-coder and other models use Python

## Alternatives Considered
- **Rust**: Good performance, harder AI ecosystem integration
- **Go**: Good for services, less AI library support
- **TypeScript**: Good for web, less AI/ML focus

## Consequences
- Must maintain Python 3.14+ environment
- Type hints required for all code
- Use pydantic for validation