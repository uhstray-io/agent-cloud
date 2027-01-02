"""Encrypt one value for a GitHub Actions secret, so that only GitHub can read the result.

GitHub accepts a secret's value only as a libsodium sealed box for the repository's public key
(https://docs.github.com/en/rest/guides/encrypting-secrets-for-the-rest-api). Standard input is one JSON
object, {"public_key": <base64>, "value": <text>}; the value is never an argument. Standard output is the
sealed value in base64, which is safe to show.
"""

import json
import sys
from base64 import b64encode

from nacl.encoding import Base64Encoder
from nacl.public import PublicKey, SealedBox


def main() -> None:
    given = json.load(sys.stdin)
    if not given["value"]:
        sys.exit("refused: the value is empty")
    box = SealedBox(PublicKey(given["public_key"].encode(), Base64Encoder))
    print(b64encode(box.encrypt(given["value"].encode())).decode())


if __name__ == "__main__":
    main()
