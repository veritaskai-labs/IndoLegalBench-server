"""Shared fake-OIDC login for pytest. Do not override get_current_user."""

from urllib.parse import urlencode

from app.modules.auth.seeds import AUTHOR_SUB, seed_users


def complete_login(client, db_session, sub: str | None = None, email: str | None = None):
    """Seeds users, follows /auth/login → fake authorize (with the identity) → callback, leaves `veritask_session` on the client.

    With neither `sub` nor `email`, logs in as the seeded author.
    """
    seed_users(db_session)
    identity = {}
    if sub is not None:
        identity["sub"] = sub
    if email is not None:
        identity["email"] = email
    if not identity:
        identity["sub"] = AUTHOR_SUB
    login = client.get("/auth/login", follow_redirects=False)
    assert login.status_code == 302
    # The identity is chosen at the (fake) IdP, like a user typing it into Zitadel.
    authorize = client.get(
        f"{login.headers['location']}&{urlencode(identity)}", follow_redirects=False
    )
    assert authorize.status_code == 302
    callback = client.get(authorize.headers["location"], follow_redirects=False)
    return callback
