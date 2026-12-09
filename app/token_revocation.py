"""Revocation list for issued access tokens, keyed by `jti`.

A signed token is otherwise valid until it expires. Recording its `jti` here
lets a specific token be rejected before that point, which is what makes the
claim worth issuing.

The list is held in the database rather than in process memory: a per-process
dict leaves a revoked token working on every other worker and forgets the
revocation entirely on restart, which looks like a control without being one.

Entries are pruned once the token would have expired anyway, so the table stays
bounded.
"""

import datetime

from db.models import RevokedToken
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session


def revoke(db: Session, jti: str, expires_at: float, user_id: int = None) -> None:
    """Reject this token id until `expires_at` (a UNIX timestamp) passes."""
    purge_expired(db)
    expiry = datetime.datetime.fromtimestamp(expires_at, tz=datetime.timezone.utc)
    db.add(
        RevokedToken(
            jti=jti,
            user_id=user_id,
            expires_at=expiry.replace(tzinfo=None),
        )
    )
    try:
        db.commit()
    except IntegrityError:
        # Logging out twice with the same token is not an error.
        db.rollback()


def is_revoked(db: Session, jti: str) -> bool:
    entry = db.get(RevokedToken, jti)
    if entry is None:
        return False
    if entry.expires_at <= datetime.datetime.utcnow():
        return False
    return True


def purge_expired(db: Session) -> int:
    """Drop rows for tokens that would have expired anyway."""
    removed = (
        db.query(RevokedToken)
        .filter(RevokedToken.expires_at <= datetime.datetime.utcnow())
        .delete(synchronize_session=False)
    )
    db.commit()
    return removed


def reset_all(db: Session) -> None:
    """Clear all tracked state. Intended for tests."""
    db.query(RevokedToken).delete(synchronize_session=False)
    db.commit()
