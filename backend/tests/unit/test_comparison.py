import pytest

from rag_assistant.rag.query_analysis import comparison_sides


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("stack ile queue arasındaki fark ne", ("stack", "queue")),
        ("stack ve queue'nun farkı nedir", ("stack", "queue")),
        ("linked list ile array arasındaki temel farklar", ("linked list", "array")),
        ("stack nedir", None),
        ("Ali ile toplantı ne zaman", None),
    ],
)
def test_comparison_sides(query, expected):
    assert comparison_sides(query) == expected
