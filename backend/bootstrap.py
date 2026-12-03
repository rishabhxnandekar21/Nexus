"""Initialize PostgreSQL tables, agencies, and default user accounts (no synthetic graph data).

Usage:
    python bootstrap.py          # create tables and seed agencies/users if empty
    python bootstrap.py --reset  # drop all tables, recreate, and add agencies/users
"""

from __future__ import annotations

import argparse

from sqlalchemy import select

from app.auth import hash_password
from app.database import Base, SessionLocal, engine, init_db
from app.models import Agency, User

AGENCY_SPECS = [
    ("Central Investigation Bureau", "CENTRAL_BUREAU"),
    ("Telecom Records Bureau", "TELECOM"),
    ("Regional Transport Office", "RTO"),
]

USER_SPECS = [
    ("admin", "admin", "CENTRAL_BUREAU"),
    ("investigator", "investigator", "CENTRAL_BUREAU"),
    ("telecom_officer", "investigator", "TELECOM"),
    ("rto_officer", "investigator", "RTO"),
]


def bootstrap(reset: bool = False) -> None:
    if reset:
        Base.metadata.drop_all(bind=engine)
    init_db()

    db = SessionLocal()
    try:
        agencies: dict[str, int] = {}
        for name, code in AGENCY_SPECS:
            existing = db.scalar(select(Agency).where(Agency.code == code))
            if existing is None:
                existing = Agency(name=name, code=code)
                db.add(existing)
                db.flush()
            agencies[code] = existing.id

        for username, role, agency_code in USER_SPECS:
            if db.scalar(select(User).where(User.username == username)) is None:
                db.add(
                    User(
                        username=username,
                        password_hash=hash_password(f"{username}123"),
                        role=role,
                        agency_id=agencies[agency_code],
                    )
                )
        db.commit()
        print("Database initialized with 3 agencies and 4 users (1 admin, 3 investigators; 0 synthetic entities).")
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args()
    bootstrap(reset=args.reset)
