---
name: code-comments
description: Rules for writing, reviewing and removing comments and docstrings in this repo. Use whenever you write or edit any code or configuration file here (Python, YAML, Kubernetes manifests, Helm values, Terraform, Dockerfiles, GitHub Actions workflows), and whenever asked to add, review or clean up comments, even if the request does not mention comments.
---

# Code comments

Aim for few comments, each one worth reading. People skim this repo to judge the work, and a
comment that restates the code teaches them to skip comments, including the one that matters.

## The test

Before writing a comment, ask: would a competent reader be misled or stuck without it?
If not, leave it out.

## Rules

1. **Say why, never what.** The code already says what it does. A comment earns its place by
   giving the reason: a trade-off, a non-obvious consequence, a thing that was tried and failed.
2. **Rename before you comment.** If a clearer name, a named constant or a small function
   would make the comment unnecessary, change the code and drop the comment.
3. **Keep limits that come from outside the code, and name the source.** A version pin, a
   vendor quirk, an API quota, a business rule. Say where it comes from, and for a workaround,
   when it can be removed. Nobody can recover these from the code alone.
4. **Docstrings on public functions and classes only, one line.** State what the signature
   cannot: units (MW or MWh), time zone (UTC or local), side effects (writes a file, calls a
   network service), what it raises. Units and time zones are the usual silent bugs in
   forecasting code. Do not add `Args:` and `Returns:` sections that repeat the type hints.
5. **In config files, give the reason for every non-default setting.** YAML, Terraform, Helm
   values and workflow files are mostly settings, so the reason is the only thing a comment
   can add. A setting left at its default gets no comment.
6. **No commented-out code, and no `TODO` without an issue link.** Git keeps old code. A
   `TODO` nobody tracks never gets done.
7. **When you edit code, fix or delete comments your change made false.** Leave other
   correct comments alone unless asked to clean up.

## Examples

Inline comment:

```python
# Bad: restates the line below
# Add one to the retry count
retries += 1

# Good: a limit from outside the code, with its source
# Open-Meteo allows 10,000 calls a day without a key; stay well under it.
MAX_CALLS_PER_RUN = 500
```

Docstring:

```python
# Bad: repeats the signature
def mape(actual: pd.Series, forecast: pd.Series) -> float:
    """Calculate MAPE.

    Args:
        actual: The actual values.
        forecast: The forecast values.

    Returns:
        The MAPE.
    """


# Good: one line, states the unit and the edge case
def mape(actual: pd.Series, forecast: pd.Series) -> float:
    """Mean absolute percentage error as a fraction (0.03 means 3%); hours with zero actual are skipped."""
```

Config:

```yaml
# Bad
replicas: 1 # number of replicas

# Good
# Pinned to 1.36.4: Kubeflow Pipelines 2.18.3 is tested on 1.33, 1.34 and 1.36, not on kind's default 1.37.
image: kindest/node:v1.36.4
```

## When asked to review comments

Report, with `file:line` for each: comments to delete (and which rule they break), comments
to rewrite (with the new wording), and places where rule 3 or 5 calls for a comment that is
missing.
