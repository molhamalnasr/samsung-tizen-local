## Summary

Describe the change and why it is needed (include affected hardware/protocol if applicable).

## Type of Change

- [ ] Bug fix (non-breaking change fixing an issue)
- [ ] New feature / TV or Soundbar profile enhancement
- [ ] On-TV Agent (`tv-agent/`) improvement
- [ ] Documentation / Limitations update

## Checklist

- [ ] No tokens, certificates (`.p12`), `config.local.json`, real MACs, UUIDs, or local IPs included.
- [ ] Any edits inside `tv-agent/` are strict pure **ES5** (`Node v4.4.3` & `Chromium M63` compatible).
- [ ] Ran `node tests/tv_agent/test_agent.js` and all tests pass.
- [ ] Ran `pytest tests/ha_integration -v` and all tests pass.
- [ ] Ran `ruff format --check --config pyproject.toml .` and `ruff check --config pyproject.toml .`.
- [ ] Updated `docs/PROTOCOL.md`, `docs/LIMITATIONS.md`, or `README.md` if behavior or limitations changed.
