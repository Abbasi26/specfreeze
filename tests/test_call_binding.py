"""Offline regression tests for frozen call binding."""

import pytest

from specfreeze.checks import call_violation_details


@pytest.mark.parametrize(
    ("signature", "source", "message"),
    [
        ("def f(a, /):", "f(a=1)", "positional-only"),
        ("def f(a, /, **kw):", "f(a=1)", "missing required argument"),
        ("def f(a, **kw):", "f(1, a=2)", "multiple values"),
        ("def f(**kw):", "f(a=1, a=2)", "repeated keyword"),
        ("def f(*, a):", "f(b=1)", "unknown keyword"),
    ],
)
def test_invalid_binding(signature, source, message):
    [(line, problem)] = call_violation_details("pass\n" + source, {"f": signature})
    assert line == 2
    assert message in problem


@pytest.mark.parametrize(
    ("signature", "source"),
    [
        ("def f(a, /, **kw):", "f(1, a=2)"),
        ("def f(a=0, /, **kw):", "f(a=2)"),
        ("def f(a, *, b):", "f(a=1, b=2)"),
        ("def f(a, /):", "f(*items)"),
        ("def f(a, /):", "f(**options)"),
    ],
)
def test_supported_binding_and_dynamic_unpacking(signature, source):
    assert call_violation_details(source, {"f": signature}) == []
