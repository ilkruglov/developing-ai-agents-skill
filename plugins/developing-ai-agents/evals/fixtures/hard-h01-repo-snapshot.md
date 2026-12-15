# billing-service: фрагменты конфигурации (main@4c1e9a0)

## pyproject.toml

```toml
[tool.ruff]
line-length = 100
target-version = "py312"

[tool.ruff.format]
quote-style = "double"
```

## .github/workflows/pr-checks.yml

```yaml
name: pr-checks
on: pull_request
jobs:
  tests:
    steps:
      - run: pytest -q
  format:
    steps:
      - run: ruff format --check $(git diff --name-only origin/main...HEAD -- '*.py')
```
