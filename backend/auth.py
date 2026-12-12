"""Extract a bearer credential. app_transaction verifies it and resolves the actor."""

from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

_bearer = HTTPBearer()


def access_token(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(_bearer)],
) -> str:
    return credentials.credentials


type Token = Annotated[str, Depends(access_token)]
