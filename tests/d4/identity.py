"""Ephemeral signing material used only by offline tests."""

import os
import time
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

ISSUER = "https://d4.invalid/"
AUDIENCE = "d4-api"


class Identities:
    def __init__(self, enter):
        enter(patch.dict(os.environ, AUTH0_ISSUER=ISSUER, AUTH0_AUDIENCE=AUDIENCE))
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.lookup = enter(patch("backend.database.connection._keys"))
        self.lookup.return_value.get_signing_key_from_jwt.return_value.key = self.key.public_key()

    def sign(self, subject, **overrides):
        now = int(time.time())
        claims = dict(sub=subject, iss=ISSUER, aud=AUDIENCE, iat=now - 1, exp=now + 900)
        return jwt.encode({**claims, **overrides}, self.key, algorithm="RS256")
