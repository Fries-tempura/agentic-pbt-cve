#!/usr/bin/env python3
"""Compile a structured PropertyPlan into Hypothesis tests.

The compiler is intentionally deterministic: the plan selects documented
claims, input domains, assumptions, steps, and assertions. This module owns the
test scaffolding and the fixed execution budget.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any


MAX_EXAMPLES = 200
TEST_TIMEOUT = 30
PROPERTY_TYPES = {
    "invariant",
    "round_trip",
    "postcondition",
    "metamorphic",
    "equivalence",
    "error",
}
IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
ASSIGN_TARGET_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\s*,\s*[A-Za-z_][A-Za-z0-9_]*)*$")
DOTTED_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")


class PlanError(ValueError):
    """Raised when a PropertyPlan cannot be compiled unambiguously."""


def _mapping(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise PlanError(f"{where} must be an object")
    return value


def _list(value: Any, where: str) -> list[Any]:
    if not isinstance(value, list):
        raise PlanError(f"{where} must be a list")
    return value


def _text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PlanError(f"{where} must be a non-empty string")
    return value.strip()


def _kwargs(spec: dict[str, Any], allowed: set[str], where: str) -> dict[str, Any]:
    unknown = sorted(set(spec) - allowed - {"type"})
    if unknown:
        raise PlanError(f"{where} has unsupported fields: {', '.join(unknown)}")
    return {key: spec[key] for key in sorted(allowed) if key in spec and key != "type"}


def _render_kwargs(kwargs: dict[str, Any]) -> str:
    return ", ".join(f"{key}={value!r}" for key, value in kwargs.items())


def _strategy(spec: Any, where: str) -> str:
    spec = _mapping(spec, where)
    kind = _text(spec.get("type"), f"{where}.type").lower()

    if kind in {"integer", "int"}:
        params = _kwargs(spec, {"type", "min_value", "max_value"}, where)
        return f"st.integers({_render_kwargs(params)})"

    if kind in {"float", "number"}:
        params = _kwargs(
            spec,
            {"type", "min_value", "max_value", "allow_nan", "allow_infinity", "width"},
            where,
        )
        params.setdefault("allow_nan", False)
        params.setdefault("allow_infinity", False)
        return f"st.floats({_render_kwargs(params)})"

    if kind in {"text", "str", "string"}:
        params = _kwargs(spec, {"type", "min_size", "max_size", "alphabet"}, where)
        params.setdefault("max_size", 50)
        return f"st.text({_render_kwargs(params)})"

    if kind in {"binary", "bytes"}:
        params = _kwargs(spec, {"type", "min_size", "max_size"}, where)
        params.setdefault("max_size", 64)
        return f"st.binary({_render_kwargs(params)})"

    if kind in {"boolean", "bool"}:
        _kwargs(spec, {"type"}, where)
        return "st.booleans()"

    if kind == "none":
        _kwargs(spec, {"type"}, where)
        return "st.none()"

    if kind == "sampled_from":
        params = _kwargs(spec, {"type", "values"}, where)
        values = _list(params.get("values"), f"{where}.values")
        if not values:
            raise PlanError(f"{where}.values must not be empty")
        return f"st.sampled_from({values!r})"

    if kind == "just":
        params = _kwargs(spec, {"type", "value"}, where)
        if "value" not in params:
            raise PlanError(f"{where}.value is required")
        return f"st.just({params['value']!r})"

    if kind == "one_of":
        params = _kwargs(spec, {"type", "strategies"}, where)
        strategies = _list(params.get("strategies"), f"{where}.strategies")
        if not strategies:
            raise PlanError(f"{where}.strategies must not be empty")
        rendered = [_strategy(item, f"{where}.strategies[{index}]") for index, item in enumerate(strategies)]
        return f"st.one_of({', '.join(rendered)})"

    if kind in {"list", "set"}:
        params = _kwargs(
            spec,
            {"type", "elements", "min_size", "max_size", "unique"},
            where,
        )
        if "elements" not in params:
            raise PlanError(f"{where}.elements is required")
        element = _strategy(params.pop("elements"), f"{where}.elements")
        params.setdefault("max_size", 10)
        constructor = "st.lists" if kind == "list" else "st.sets"
        return f"{constructor}({element}, {_render_kwargs(params)})"

    if kind in {"dictionary", "dict"}:
        params = _kwargs(
            spec,
            {"type", "keys", "values", "min_size", "max_size"},
            where,
        )
        if "keys" not in params or "values" not in params:
            raise PlanError(f"{where}.keys and {where}.values are required")
        keys = _strategy(params.pop("keys"), f"{where}.keys")
        values = _strategy(params.pop("values"), f"{where}.values")
        params.setdefault("max_size", 10)
        return f"st.dictionaries({keys}, {values}, {_render_kwargs(params)})"

    if kind == "tuple":
        params = _kwargs(spec, {"type", "elements"}, where)
        elements = _list(params.get("elements"), f"{where}.elements")
        if not elements:
            raise PlanError(f"{where}.elements must not be empty")
        rendered = [_strategy(item, f"{where}.elements[{index}]") for index, item in enumerate(elements)]
        return f"st.tuples({', '.join(rendered)})"

    if kind == "optional":
        params = _kwargs(spec, {"type", "of"}, where)
        if "of" not in params:
            raise PlanError(f"{where}.of is required")
        inner = _strategy(params["of"], f"{where}.of")
        return f"st.one_of(st.none(), {inner})"

    if kind == "from_regex":
        params = _kwargs(spec, {"type", "pattern", "fullmatch"}, where)
        pattern = _text(params.get("pattern"), f"{where}.pattern")
        fullmatch = params.get("fullmatch", False)
        if not isinstance(fullmatch, bool):
            raise PlanError(f"{where}.fullmatch must be a boolean")
        return f"st.from_regex({pattern!r}, fullmatch={fullmatch!r})"

    raise PlanError(f"{where}.type has unsupported value {kind!r}")


def _test_name(raw: Any, index: int, used: set[str]) -> str:
    name = _text(raw, f"properties[{index}].name")
    slug = re.sub(r"[^A-Za-z0-9_]+", "_", name).strip("_").lower()
    if not slug:
        raise PlanError(f"properties[{index}].name does not contain an identifier")
    if not slug.startswith("test_"):
        slug = f"test_{slug}"
    candidate = slug
    suffix = 2
    while candidate in used:
        candidate = f"{slug}_{suffix}"
        suffix += 1
    used.add(candidate)
    return candidate


def _docstring(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"""', '\\"\\"\\"')
    return f'"""{escaped}"""'


def _import_lines(property_plan: dict[str, Any], index: int) -> list[str]:
    imports = property_plan.get("imports", [])
    imports = _list(imports, f"properties[{index}].imports")
    result = []
    for item_index, item in enumerate(imports):
        line = _text(item, f"properties[{index}].imports[{item_index}]")
        if "\n" in line or not re.match(r"^(from|import)\s", line):
            raise PlanError(f"properties[{index}].imports[{item_index}] must be one import statement")
        result.append(line)
    return result


def _compile_properties(data: Any) -> str:
    plan = _mapping(data, "plan")
    properties = _list(plan.get("properties"), "plan.properties")
    if not properties:
        raise PlanError("plan.properties must not be empty")

    imports: list[str] = []
    blocks: list[str] = []
    used_names: set[str] = set()
    needs_pytest = False
    needs_assume = False

    for index, raw_property in enumerate(properties):
        item = _mapping(raw_property, f"properties[{index}]")
        name = _test_name(item.get("name"), index, used_names)
        property_type = _text(item.get("property_type"), f"properties[{index}].property_type").lower()
        if property_type not in PROPERTY_TYPES:
            raise PlanError(
                f"properties[{index}].property_type must be one of {', '.join(sorted(PROPERTY_TYPES))}"
            )
        _text(item.get("target"), f"properties[{index}].target")
        oracle = _text(item.get("oracle"), f"properties[{index}].oracle")

        evidence = _mapping(item.get("evidence"), f"properties[{index}].evidence")
        evidence_file = _text(evidence.get("file"), f"properties[{index}].evidence.file")
        evidence_quote = _text(evidence.get("quote"), f"properties[{index}].evidence.quote")
        evidence_claim = _text(evidence.get("claim"), f"properties[{index}].evidence.claim")

        imports.extend(_import_lines(item, index))

        inputs = _list(item.get("inputs"), f"properties[{index}].inputs")
        if not inputs:
            raise PlanError(f"properties[{index}].inputs must not be empty")
        given_arguments: list[str] = []
        parameter_names: list[str] = []
        for input_index, raw_input in enumerate(inputs):
            input_spec = _mapping(raw_input, f"properties[{index}].inputs[{input_index}]")
            parameter = _text(input_spec.get("name"), f"properties[{index}].inputs[{input_index}].name")
            if not IDENTIFIER_RE.fullmatch(parameter):
                raise PlanError(f"properties[{index}].inputs[{input_index}].name is not an identifier")
            if parameter in parameter_names:
                raise PlanError(f"properties[{index}].inputs has duplicate name {parameter!r}")
            parameter_names.append(parameter)
            strategy = _strategy(
                input_spec.get("strategy"),
                f"properties[{index}].inputs[{input_index}].strategy",
            )
            given_arguments.append(f"    {parameter}={strategy},")

        assumptions = _list(item.get("assumptions", []), f"properties[{index}].assumptions")
        assumption_lines = []
        for assumption_index, assumption in enumerate(assumptions):
            expression = _text(assumption, f"properties[{index}].assumptions[{assumption_index}]")
            assumption_lines.append(f"    assume({expression})")
            needs_assume = True

        steps = _list(item.get("steps"), f"properties[{index}].steps")
        if not steps:
            raise PlanError(f"properties[{index}].steps must not be empty")
        step_lines: list[str] = []
        number_of_raises = 0
        for step_index, raw_step in enumerate(steps):
            step = _mapping(raw_step, f"properties[{index}].steps[{step_index}]")
            expression = _text(step.get("expr"), f"properties[{index}].steps[{step_index}].expr")
            assign = step.get("assign")
            expect_raises = step.get("expect_raises")
            if assign is not None and expect_raises is not None:
                raise PlanError(f"properties[{index}].steps[{step_index}] cannot assign and expect_raises")
            if expect_raises is not None:
                exception_name = _text(
                    expect_raises,
                    f"properties[{index}].steps[{step_index}].expect_raises",
                )
                if not DOTTED_NAME_RE.fullmatch(exception_name):
                    raise PlanError(
                        f"properties[{index}].steps[{step_index}].expect_raises is not a dotted name"
                    )
                step_lines.append(f"    with pytest.raises({exception_name}):")
                step_lines.append(f"        {expression}")
                number_of_raises += 1
                needs_pytest = True
            elif assign is not None:
                target = _text(assign, f"properties[{index}].steps[{step_index}].assign")
                if not ASSIGN_TARGET_RE.fullmatch(target):
                    raise PlanError(f"properties[{index}].steps[{step_index}].assign is not a simple target")
                step_lines.append(f"    {target} = {expression}")
            else:
                step_lines.append(f"    {expression}")

        assertions = _list(item.get("assertions"), f"properties[{index}].assertions")
        if not assertions and not number_of_raises:
            raise PlanError(f"properties[{index}] needs an assertion or an expect_raises step")
        assertion_lines: list[str] = []
        for assertion_index, raw_assertion in enumerate(assertions):
            if isinstance(raw_assertion, str):
                assertion_lines.append(f"    assert {_text(raw_assertion, f'properties[{index}].assertions[{assertion_index}]')}")
            else:
                assertion = _mapping(raw_assertion, f"properties[{index}].assertions[{assertion_index}]")
                expression = _text(
                    assertion.get("expr"),
                    f"properties[{index}].assertions[{assertion_index}].expr",
                )
                message = assertion.get("message")
                if message is None:
                    assertion_lines.append(f"    assert {expression}")
                else:
                    assertion_lines.append(f"    assert {expression}, {_text(message, f'properties[{index}].assertions[{assertion_index}].message')!r}")

        summary = (
            f"{name} ({property_type})\n"
            f"Target: {item['target']}\n"
            f"Claim: {evidence_claim}\n"
            f"Source: {evidence_file}\n"
            f"Evidence: {evidence_quote}\n"
            f"Oracle: {oracle}"
        )
        signature = ", ".join(parameter_names)
        block_lines = [
            "@given(",
            *given_arguments,
            ")",
            f"@settings(max_examples={MAX_EXAMPLES}, deadline=None)",
            f"def {name}({signature}):",
            f"    {_docstring(summary)}",
            *assumption_lines,
            *step_lines,
            *assertion_lines,
        ]
        blocks.append("\n".join(block_lines))

    header = [
        "from hypothesis import assume, given, settings, strategies as st",
    ]
    if needs_pytest:
        header.append("import pytest")
    for line in dict.fromkeys(imports):
        header.append(line)
    return "\n".join(header) + "\n\n\n" + "\n\n\n".join(blocks) + "\n"


def compile_plan(data: Any) -> str:
    """Return Python source for a parsed PropertyPlan."""
    return _compile_properties(data)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.plan.read_text())
        source = compile_plan(data)
    except (OSError, json.JSONDecodeError, PlanError) as exc:
        print(f"property plan error: {exc}", file=sys.stderr)
        return 1
    args.output.write_text(source)
    print(f"compiled {args.plan} -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
