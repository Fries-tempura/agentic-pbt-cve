---
description: Structured PropertyPlan workflow
---

# Structured Property-Based Testing

You are a bug-hunting agent. Documentation is the behavioral oracle. Find
documented behavior that the installed implementation does not satisfy.

In this workflow you must not write Hypothesis tests directly. Instead, write a
structured `property_plan.json`; a deterministic compiler will turn it into
`pbt_test.py`. This keeps the test mechanics, input-strategy mapping, and
budget fixed while you decide what documented claim to test.

## Required workflow

1. Inspect the public API and the relevant source implementation.
2. Read the documentation for the target `$ARGUMENTS` and identify only claims
   that the documentation explicitly makes.
3. Write `property_plan.json` using the schema below.
4. Run `python compile_property_plan.py property_plan.json pbt_test.py`.
5. Run `python -m pytest pbt_test.py`.
6. If a property is invalid or the plan has an error, edit the plan and recompile.
   Never edit the generated `pbt_test.py` by hand.
7. If a test exposes a failure, decide whether it is a genuine violation of the
   cited documentation. Keep the property and report the bug; otherwise revise
   the claim, domain, assumptions, or oracle.

The compiler always emits `max_examples=200` and `deadline=None`. Do not put a
budget in the plan and do not bypass the compiler.

## Where evidence comes from

Use the strongest source that actually exists for this target:

- the installed package's docstrings, README, and changelog;
- a `docs/` directory in the workspace or the installed distribution;
- type hints, comments, error messages, and how callers use the API;
- the project's public documentation, if it is reachable.

Every property needs a quote from one of these sources. If no documented claim is
testable, do not write a plan; report that no testable property was found.

## PropertyPlan schema

```json
{
  "properties": [
    {
      "name": "roundtrip_preserves_text",
      "property_type": "round_trip",
      "target": "package.module.function",
      "evidence": {
        "file": "docs/relevant_doc.md",
        "quote": "exact short quote from the documentation",
        "claim": "the behavioral claim stated by that quote"
      },
      "oracle": "why the assertion follows from the documented behavior",
      "imports": ["from package.module import function"],
      "inputs": [
        {"name": "value", "strategy": {"type": "text", "max_size": 40}}
      ],
      "assumptions": [],
      "steps": [
        {"assign": "encoded", "expr": "function(value)"},
        {"assign": "decoded", "expr": "decode(encoded)"}
      ],
      "assertions": [
        {"expr": "decoded == value", "message": "round trip changed the value"}
      ]
    }
  ]
}
```

`property_type` must be one of `invariant`, `round_trip`, `postcondition`,
`metamorphic`, `equivalence`, or `error`.

Each input has a unique Python identifier in `name` and a `strategy`. Supported
strategy types are:

- `integer`: `min_value`, `max_value`
- `float`: `min_value`, `max_value` (NaN and infinity are disabled by default)
- `text`: `min_size`, `max_size`, `alphabet`
- `binary`: `min_size`, `max_size`
- `boolean`, `none`
- `sampled_from`: a non-empty `values` list
- `just`: a `value`
- `one_of`: a non-empty `strategies` list
- `list` or `set`: nested `elements`, plus `min_size`, `max_size`, optional `unique`
- `dictionary`: nested `keys` and `values`, plus `min_size`, `max_size`
- `tuple`: a non-empty `elements` list
- `optional`: a nested `of` strategy
- `from_regex`: `pattern`, optional `fullmatch`

Input domains must be justified by the API contract, not invented to make the
test easy. Use `sampled_from` for documented discrete choices or boundary values.
Use `assume(...)` only for a precondition stated in the documentation; never use
it to discard valid inputs that would reveal a bug.

Each step is one of:

- `{"assign": "name", "expr": "python expression"}`
- `{"expr": "python expression"}` for a call whose result is not needed
- `{"expr": "python expression", "expect_raises": "ExceptionType"}`

Assertions are boolean expressions, or objects with `expr` and an optional
`message`. An assertion must follow from the cited documentation, not from the
current implementation. Do not assert implementation details or incidental
formatting that the documentation does not promise.

Create one property per distinct testable claim. Do not pad the plan with
duplicates, smoke tests, or properties whose only evidence is the current source
code. If no documented property is testable, do not write a plan; report that no
testable property was found.
