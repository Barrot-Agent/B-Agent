import hashlib
from barrot_agent.tools.hash_maker import make_hash

def test_make_hash_barrot():
    input_str = "BARROT"
    expected = hashlib.sha256(input_str.encode()).hexdigest()
    assert make_hash(input_str) == expected
