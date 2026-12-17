"""
app/services/auth_service.py
==============================
UPGRADE 7: Admin authentication using the EXISTING `users` table.

Uses the same bcrypt password hashes already in the DB.
Creates short-lived session tokens stored in admin_sessions.
"""

import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Optional

import bcrypt
from sqlalchemy import text

from app.database import AdminSession, get_db_session
from app.utils.logger import get_logger

logger = get_logger(__name__)

SESSION_DURATION_HOURS = 8
ALLOWED_ROLES = {"admin", "editor"}


class AuthService:

    def login(self, email: str, password: str, ip: str = "", ua: str = "") -> Optional[str]:
        """
        Authenticate against the existing `users` table.
        Returns session token on success, None on failure.
        """
        try:
            with get_db_session() as session:
                row = session.execute(
                    text(
                        "SELECT id, password, role, status FROM users "
                        "WHERE email = :email LIMIT 1"
                    ),
                    {"email": email},
                ).fetchone()

                if not row:
                    logger.warning(f"Login failed – user not found: {email}")
                    return None

                user_id, pw_hash, role, status = row

                if status != "active":
                    logger.warning(f"Login failed – account not active: {email}")
                    return None

                if role not in ALLOWED_ROLES:
                    logger.warning(f"Login failed – insufficient role ({role}): {email}")
                    return None

                # Verify bcrypt password
                if not bcrypt.checkpw(password.encode(), pw_hash.encode()):
                    logger.warning(f"Login failed – wrong password: {email}")
                    return None

                # Create session token
                token = secrets.token_urlsafe(64)
                expires = datetime.utcnow() + timedelta(hours=SESSION_DURATION_HOURS)

                session.add(AdminSession(
                    user_id=user_id,
                    session_token=token,
                    ip_address=ip[:45],
                    user_agent=ua[:512],
                    expires_at=expires,
                    last_activity=datetime.utcnow(),
                ))

                # Update last_login
                session.execute(
                    text("UPDATE users SET last_login = NOW() WHERE id = :id"),
                    {"id": user_id},
                )

                logger.info(f"Login success: user_id={user_id} role={role}")
                return token

        except Exception as exc:
            logger.error(f"Login error: {exc}", exc_info=True)
            return None

    def validate_token(self, token: str) -> Optional[dict]:
        """
        Validate a session token. Returns user info dict or None.
        Updates last_activity on valid token.
        """
        if not token:
            return None
        try:
            with get_db_session() as session:
                s = (
                    session.query(AdminSession)
                    .filter(
                        AdminSession.session_token == token,
                        AdminSession.expires_at > datetime.utcnow(),
                    )
                    .first()
                )
                if not s:
                    return None

                # Touch last_activity
                s.last_activity = datetime.utcnow()

                # Fetch user info
                row = session.execute(
                    text("SELECT id, first_name, last_name, email, role FROM users WHERE id = :id"),
                    {"id": s.user_id},
                ).fetchone()

                if not row:
                    return None

                return {
                    "user_id": row[0],
                    "first_name": row[1],
                    "last_name": row[2],
                    "email": row[3],
                    "role": row[4],
                    "session_expires": s.expires_at.isoformat(),
                }
        except Exception as exc:
            logger.error(f"Token validation error: {exc}")
            return None

    def logout(self, token: str) -> bool:
        try:
            with get_db_session() as session:
                s = session.query(AdminSession).filter_by(session_token=token).first()
                if s:
                    session.delete(s)
            return True
        except Exception as exc:
            logger.error(f"Logout error: {exc}")
            return False

    def cleanup_expired(self) -> int:
        """Remove expired sessions. Called periodically."""
        try:
            with get_db_session() as session:
                deleted = (
                    session.query(AdminSession)
                    .filter(AdminSession.expires_at < datetime.utcnow())
                    .delete()
                )
            return deleted
        except Exception:
            return 0


auth_service = AuthService()
