# Test & Load Tools Guide

## Unit tests

```bash
pytest tests/unit/ --cov=analyzer --cov-report=term-missing
```

## Integration & resilience tests

Requires the local stack (`docker compose up -d`):

```bash
python -m tests.integration.test_pipeline
python -m tests.integration.gateway_resilience
```

## Interactive challenges

```bash
python -m tools.challenges --list
python -m tools.challenges four_apps
```

## Stress tool

```bash
python -m tools.stress --list
```
