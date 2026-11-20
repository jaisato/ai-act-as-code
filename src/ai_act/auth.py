import hashlib
import hmac
import json
from pathlib import Path
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field, model_validator

from ai_act.contracts import Contract, Identifier, Role


class Principal(Contract):
    subject: Identifier
    roles: tuple[Role, ...] = Field(min_length=1)


class Credential(Principal):
    token_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", repr=False)


class CredentialStore(Contract):
    principals: list[Credential] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_credentials(self) -> "CredentialStore":
        if len({p.subject for p in self.principals}) != len(self.principals):
            raise ValueError("duplicate subjects")
        if len({p.token_sha256 for p in self.principals}) != len(self.principals):
            raise ValueError("duplicate credentials")
        return self


def load_credentials(path: Path) -> CredentialStore:
    return CredentialStore.model_validate(json.loads(path.read_text()))


bearer = HTTPBearer(auto_error=False)


def current_principal(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Principal:
    if credentials is not None:
        digest = hashlib.sha256(credentials.credentials.encode()).hexdigest()
        store: CredentialStore = request.app.state.credentials
        for item in store.principals:
            if hmac.compare_digest(item.token_sha256, digest):
                return Principal(subject=item.subject, roles=item.roles)
    raise HTTPException(401, "authentication_required", headers={"WWW-Authenticate": "Bearer"})


def require_operator(principal: Annotated[Principal, Depends(current_principal)]) -> Principal:
    if Role.OPERATOR not in principal.roles:
        raise HTTPException(403, "operator_role_required")
    return principal


def require_reviewer(principal: Annotated[Principal, Depends(current_principal)]) -> Principal:
    if Role.REVIEWER not in principal.roles:
        raise HTTPException(403, "reviewer_role_required")
    return principal
