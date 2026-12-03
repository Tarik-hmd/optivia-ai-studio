from types import SimpleNamespace
from uuid import UUID

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

import api
import security
from ownership import get_store

OWNER = str(UUID(int=1))
OTHER = str(UUID(int=2))
ISSUER = "https://local-test.invalid/auth/v1"


class TestOwnership:
    __test__ = False

    def __init__(self):
        self.jobs = {}
        self.exports = set()
        self.profiles = {}

    def create(self, user, job):
        assert job not in self.jobs
        self.jobs[job] = {"owner": user, "result": None, "hidden": False}

    def complete(self, user, job, name, result):
        assert self.owns(user, job)
        self.jobs[job].update(name=name, result=result)

    def remove_unsubmitted(self, user, job):
        if self.owns(user, job) and self.jobs[job]["result"] is None:
            del self.jobs[job]

    def owns(self, user, job):
        return self.jobs.get(job, {}).get("owner") == user

    def completed(self, user, job):
        return self.jobs[job]["result"] if self.owns(user, job) else None

    def projects(self, user):
        return [{"name": data["name"], "result": data["result"]} for data in self.jobs.values()
                if data["owner"] == user and data["result"] is not None and not data["hidden"]]

    def hide(self, user, job):
        if not self.owns(user, job) or not self.jobs[job]["result"]:
            return False
        self.jobs[job]["hidden"] = True
        return True

    def add_export(self, user, job, index, token):
        assert self.owns(user, job)
        self.exports.add((user, job, index, token))

    def owns_export(self, user, job, index, token):
        return (user, job, index, token) in self.exports

    def profile(self, user):
        return {"display_name": self.profiles.get(user, "")}

    def update_profile(self, user, display_name):
        self.profiles[user] = display_name
        return self.profile(user)


@pytest.fixture(scope="session")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def auth_setup(monkeypatch, signing_key):
    from time import time

    class TestJWKS:
        def get_signing_key_from_jwt(self, token):
            if jwt.get_unverified_header(token)["kid"] != "local-key":
                raise jwt.InvalidTokenError("Unknown signing key")
            return SimpleNamespace(key=signing_key.public_key())

    monkeypatch.setattr(security, "auth_config", lambda: (ISSUER, TestJWKS()))
    monkeypatch.setattr(security, "work_limits", security.WindowLimits())
    monkeypatch.setenv("OPTIVIA_MEDIA_SIGNING_KEY", "local-test-only-signing-value-32-bytes")
    store = TestOwnership()
    monkeypatch.setitem(api.app.dependency_overrides, get_store, lambda: store)

    def headers(user=OWNER, **overrides):
        claims = {"iss": ISSUER, "aud": "authenticated", "exp": int(time()) + 600,
                  "sub": user, "role": "authenticated", **overrides}
        token = jwt.encode(claims, signing_key, algorithm="RS256", headers={"kid": "local-key"})
        return {"Authorization": f"Bearer {token}"}

    return SimpleNamespace(store=store, headers=headers)
