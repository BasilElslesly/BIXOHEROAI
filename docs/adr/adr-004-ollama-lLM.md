# ADR-004: Ollama for Local LLM

**Status:** Accepted
**Date:** 2026-07-16

## Context
Need an LLM runtime that provides privacy, cost savings, and offline capability while supporting local models.

## Decision
Use Ollama for local LLM inference with support for cloud models in the future.

## Rationale
- Local inference privacy
- No API costs
- Supports qwen3-coder, qwen3-embedding
- Easy model switching
- Cloud model support planned

## Alternatives Considered
- **OpenAI API**: External, cost per request
- **Anthropic API**: External, cost per request
- **HuggingFace**: More setup required

## Consequences
- Default models: qwen3-coder, qwen3 8B, qwen3-embedding
- Plugin architecture for cloud providers
- Memory must be model-independent