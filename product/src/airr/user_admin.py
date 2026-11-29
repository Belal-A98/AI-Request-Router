"""Provision or reset human credentials from a trusted local terminal."""

import argparse
from getpass import getpass

from sqlalchemy import delete, select

from .config import Settings
from .db import make_engine, make_session_factory
from .modules.audit.models import AuditEvent
from .modules.auth.models import BrowserSession, User
from .modules.auth.service import PASSWORDS, create_user


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("email")
    parser.add_argument("--role", choices=("admin", "reviewer"), default="admin")
    parser.add_argument("--reset-password", action="store_true")
    args = parser.parse_args()
    password = getpass("New account passphrase (12-128 characters): ")
    repeat = getpass("Repeat passphrase: ")
    if password != repeat or not 12 <= len(password) <= 128:
        raise SystemExit("Passphrases must match and contain 12-128 characters")

    engine = make_engine(Settings.from_env().db_url)
    try:
        with make_session_factory(engine).begin() as db:
            if args.reset_password:
                user = db.scalar(select(User).where(User.email == args.email.strip().casefold()))
                if user is None:
                    raise SystemExit("Account not found")
                user.password_hash = PASSWORDS.hash(password)
                user.failed_attempts = 0
                user.locked_until = None
                db.execute(delete(BrowserSession).where(BrowserSession.user_id == user.id))
                db.add(
                    AuditEvent(
                        request_id=None,
                        event_type="PASSWORD_RESET",
                        actor_type="operator",
                    )
                )
                role = user.role
            else:
                user = create_user(db, args.email, password, args.role)
                role = user.role
        print(f"Local account operation completed for role: {role}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
