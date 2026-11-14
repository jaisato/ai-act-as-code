import hashlib

import pytest
from pydantic import ValidationError

from ai_act.auth import CredentialStore


def test_credential_store_rejects_duplicate_identity_and_token() -> None:
    item = {
        "subject": "operator",
        "roles": ["operator"],
        "token_sha256": hashlib.sha256(b"unit-fixture").hexdigest(),
    }
    with pytest.raises(ValidationError, match="duplicate subjects"):
        CredentialStore.model_validate({"principals": [item, item]})
    with pytest.raises(ValidationError, match="duplicate credentials"):
        CredentialStore.model_validate({"principals": [item, item | {"subject": "auditor"}]})
