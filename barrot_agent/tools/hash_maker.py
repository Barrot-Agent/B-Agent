import hashlib

def make_hash(text: str) -> str:
    """Return the SHA-256 hex digest of the given text.

    Args:
        text: The input string to hash.

    Returns:
        A 64-character hexadecimal string representing the SHA-256 hash.
    """
    return hashlib.sha256(text.encode('utf-8')).hexdigest()
