import pytest

from barrot_agent.structural_analysis import StructuralInput


@pytest.mark.parametrize("value", [None, 1, 1.5, [], {}, object()])
def test_representation_type_rejects_non_strings(value):
    with pytest.raises(TypeError, match="representation_type must be a string"):
        StructuralInput(representation=0, representation_type=value)


@pytest.mark.parametrize("value", ["", "   ", "\t\n"])
def test_representation_type_rejects_empty_or_whitespace_strings(value):
    with pytest.raises(ValueError, match="representation_type must be non-empty"):
        StructuralInput(representation=0, representation_type=value)


def test_representation_type_accepts_non_empty_string():
    record = StructuralInput(representation=0, representation_type="scalar")
    assert record.representation_type == "scalar"
