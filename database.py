from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    create_engine,
    func,
    inspect,
    select,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from config import Settings


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(512))
    is_admin: Mapped[bool] = mapped_column(default=False)
    is_master_admin: Mapped[bool] = mapped_column(default=False, index=True)
    role: Mapped[str] = mapped_column(String(32), default="member", index=True)
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class SessionToken(Base):
    __tablename__ = "session_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class TeamInvite(Base):
    __tablename__ = "team_invites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class BlueskyAccount(Base):
    __tablename__ = "bluesky_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    handle: Mapped[str] = mapped_column(String(255), index=True)
    did: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    encrypted_app_password: Mapped[str] = mapped_column(String(1024))
    status: Mapped[str] = mapped_column(String(32), default="stopped", index=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    chat_sync_status: Mapped[str] = mapped_column(String(32), default="ok")
    chat_sync_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    chat_sync_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class SystemControl(Base):
    __tablename__ = "system_controls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    emergency_stop_active: Mapped[bool] = mapped_column(Boolean, default=False)
    emergency_stop_reason: Mapped[str] = mapped_column(String(500), default="")
    updated_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    account_owner_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    account_handle: Mapped[str] = mapped_column(String(255), default="")
    actor_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    event_type: Mapped[str] = mapped_column(String(80), index=True)
    severity: Mapped[str] = mapped_column(String(16), default="info")
    category: Mapped[str] = mapped_column(String(40), default="")
    code: Mapped[str] = mapped_column(String(100), default="")
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retry_after: Mapped[str] = mapped_column(String(100), default="")
    message: Mapped[str] = mapped_column(String(1000), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )


class AccountSettings(Base):
    __tablename__ = "account_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("bluesky_accounts.id"), unique=True, index=True)
    dry_run: Mapped[bool] = mapped_column(default=True)
    max_follows_per_day: Mapped[int] = mapped_column(Integer, default=30)
    max_followers: Mapped[int] = mapped_column(Integer, default=300)
    follow_delay_min_seconds: Mapped[int] = mapped_column(Integer, default=60)
    follow_delay_max_seconds: Mapped[int] = mapped_column(Integer, default=180)
    recent_post_limit: Mapped[int] = mapped_column(Integer, default=10)
    search_keywords: Mapped[str] = mapped_column(String(4000), default="")
    ai_chat_auto_reply_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_chat_enabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TargetUser(Base):
    __tablename__ = "target_users"
    __table_args__ = (UniqueConstraint("account_id", "did", name="uq_target_account_did"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("bluesky_accounts.id"), nullable=True, index=True)
    handle: Mapped[str] = mapped_column(String(255), index=True)
    did: Mapped[str] = mapped_column(String(255), index=True)
    follower_count: Mapped[int] = mapped_column(Integer, default=0)
    matched_keyword: Mapped[str] = mapped_column(String(255), default="")
    followed_at_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="discovered", index=True)


class FollowbackNotification(Base):
    __tablename__ = "followback_notifications"
    __table_args__ = (UniqueConstraint("account_id", "did", name="uq_followback_account_did"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("bluesky_accounts.id"), index=True)
    did: Mapped[str] = mapped_column(String(255), index=True)
    handle: Mapped[str] = mapped_column(String(255), default="")
    display_name: Mapped[str] = mapped_column(String(255), default="")
    avatar: Mapped[str] = mapped_column(String(2000), default="")
    message: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FollowbackAction(Base):
    __tablename__ = "followback_actions"
    __table_args__ = (UniqueConstraint("account_id", "did", name="uq_followback_action_account_did"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("bluesky_accounts.id"), index=True)
    did: Mapped[str] = mapped_column(String(255), index=True)
    followed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    counts_toward_daily_cap: Mapped[bool] = mapped_column(Boolean, default=True)


class AccountNotification(Base):
    __tablename__ = "account_notifications"
    __table_args__ = (UniqueConstraint("account_id", "notification_id", name="uq_account_notification"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("bluesky_accounts.id"), index=True)
    notification_id: Mapped[str] = mapped_column(String(1000))
    reason: Mapped[str] = mapped_column(String(64), default="unknown", index=True)
    actor_did: Mapped[str] = mapped_column(String(255), default="")
    actor_handle: Mapped[str] = mapped_column(String(255), default="")
    actor_display_name: Mapped[str] = mapped_column(String(255), default="")
    actor_avatar: Mapped[str] = mapped_column(String(2000), default="")
    subject_uri: Mapped[str] = mapped_column(String(2000), default="")
    message: Mapped[str] = mapped_column(String(1000), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ChatConversation(Base):
    __tablename__ = "chat_conversations"
    __table_args__ = (UniqueConstraint("account_id", "conversation_id", name="uq_chat_account_conversation"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("bluesky_accounts.id"), index=True)
    conversation_id: Mapped[str] = mapped_column(String(255))
    participant_did: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    participant_handle: Mapped[str] = mapped_column(String(255), default="")
    participant_display_name: Mapped[str] = mapped_column(String(255), default="")
    participant_avatar: Mapped[str] = mapped_column(String(2000), default="")
    latest_message_id: Mapped[str] = mapped_column(String(255), default="")
    latest_message_preview: Mapped[str] = mapped_column(String(1000), default="")
    latest_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    unread_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="active", index=True)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (UniqueConstraint("account_id", "conversation_id", "message_id", name="uq_chat_account_conversation_message"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("bluesky_accounts.id"), index=True)
    conversation_id: Mapped[str] = mapped_column(String(255), index=True)
    message_id: Mapped[str] = mapped_column(String(255))
    sender_did: Mapped[str] = mapped_column(String(255), default="")
    text: Mapped[str] = mapped_column(String(10000), default="")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    is_from_account: Mapped[bool] = mapped_column(default=False)


class ChatAutoReply(Base):
    __tablename__ = "chat_auto_replies"
    __table_args__ = (
        UniqueConstraint(
            "account_id",
            "conversation_id",
            "incoming_message_id",
            name="uq_chat_auto_reply_incoming",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("bluesky_accounts.id"), index=True)
    conversation_id: Mapped[str] = mapped_column(String(255), index=True)
    incoming_message_id: Mapped[str] = mapped_column(String(255))
    participant_did: Mapped[str] = mapped_column(String(255), default="", index=True)
    status: Mapped[str] = mapped_column(String(32), default="processing", index=True)
    response_message_id: Mapped[str] = mapped_column(String(255), default="")
    error: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )


def create_database(settings: Settings) -> tuple[Any, sessionmaker[Session]]:
    if settings.require_persistent_database and settings.database_url.startswith("sqlite"):
        raise RuntimeError("REQUIRE_PERSISTENT_DATABASE is enabled; configure Railway DATABASE_URL with PostgreSQL")
    if settings.database_url.startswith("sqlite"):
        settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
    engine = create_engine(settings.database_url, connect_args=connect_args)
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        user_columns = {column["name"] for column in inspect(engine).get_columns("users")}
        if "role" not in user_columns:
            connection.execute(text("ALTER TABLE users ADD COLUMN role VARCHAR(32) DEFAULT 'member'"))
        if "is_master_admin" not in user_columns:
            connection.execute(text("ALTER TABLE users ADD COLUMN is_master_admin BOOLEAN DEFAULT FALSE"))
        if "is_active" not in user_columns:
            connection.execute(text("ALTER TABLE users ADD COLUMN is_active BOOLEAN DEFAULT TRUE"))
        connection.execute(text("UPDATE users SET role = 'admin' WHERE is_admin = TRUE AND (role IS NULL OR role = 'member')"))
        connection.execute(text("UPDATE users SET is_active = TRUE WHERE is_active IS NULL"))
        account_columns = {column["name"] for column in inspect(engine).get_columns("bluesky_accounts")}
        account_migrations = {
            "chat_sync_status": "VARCHAR(32) DEFAULT 'ok' NOT NULL",
            "chat_sync_error": "VARCHAR(500)",
            "chat_sync_retry_at": (
                "DATETIME" if engine.dialect.name == "sqlite" else "TIMESTAMP WITH TIME ZONE"
            ),
        }
        for column_name, column_definition in account_migrations.items():
            if column_name not in account_columns:
                connection.execute(
                    text(f"ALTER TABLE bluesky_accounts ADD COLUMN {column_name} {column_definition}")
                )
        account_settings_columns = {
            column["name"] for column in inspect(engine).get_columns("account_settings")
        }
        account_settings_migrations = {
            "ai_chat_auto_reply_enabled": "BOOLEAN DEFAULT FALSE NOT NULL",
            "ai_chat_enabled_at": (
                "DATETIME" if engine.dialect.name == "sqlite" else "TIMESTAMP WITH TIME ZONE"
            ),
        }
        for column_name, column_definition in account_settings_migrations.items():
            if column_name not in account_settings_columns:
                connection.execute(
                    text(f"ALTER TABLE account_settings ADD COLUMN {column_name} {column_definition}")
                )
        connection.execute(text("DROP INDEX IF EXISTS uq_chat_auto_reply_participant_day"))
        audit_columns = {column["name"] for column in inspect(engine).get_columns("audit_events")}
        audit_migrations = {
            "account_owner_user_id": "INTEGER",
            "category": "VARCHAR(40) DEFAULT '' NOT NULL",
            "http_status": "INTEGER",
            "retry_after": "VARCHAR(100) DEFAULT '' NOT NULL",
        }
        for column_name, column_definition in audit_migrations.items():
            if column_name not in audit_columns:
                connection.execute(
                    text(f"ALTER TABLE audit_events ADD COLUMN {column_name} {column_definition}")
                )
        followback_action_columns = {
            column["name"] for column in inspect(engine).get_columns("followback_actions")
        }
        if "counts_toward_daily_cap" not in followback_action_columns:
            connection.execute(
                text(
                    "ALTER TABLE followback_actions ADD COLUMN "
                    "counts_toward_daily_cap BOOLEAN DEFAULT TRUE NOT NULL"
                )
            )
        connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_audit_events_account_owner_user_id "
                "ON audit_events (account_owner_user_id)"
            )
        )
    if settings.database_url.startswith("sqlite"):
        with engine.begin() as connection:
            columns = {column["name"] for column in inspect(engine).get_columns("target_users")}
            if "account_id" not in columns:
                connection.execute(text("ALTER TABLE target_users ADD COLUMN account_id INTEGER"))
    return engine, sessionmaker(bind=engine, expire_on_commit=False)


def get_user_by_username(session: Session, username: str) -> User | None:
    return session.scalar(select(User).where(User.username == username.casefold()))


def get_user_by_session_hash(session: Session, token_hash: str) -> User | None:
    token = session.scalar(select(SessionToken).where(SessionToken.token_hash == token_hash))
    if token is None:
        return None
    expires_at = token.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
        return None
    return session.get(User, token.user_id)


def list_accounts(session: Session) -> list[BlueskyAccount]:
    return list(session.scalars(select(BlueskyAccount).order_by(BlueskyAccount.id)))


def list_accounts_for_user(session: Session, user_id: int) -> list[BlueskyAccount]:
    return list(
        session.scalars(
            select(BlueskyAccount)
            .where(BlueskyAccount.created_by_user_id == user_id)
            .order_by(BlueskyAccount.id)
        )
    )


def get_account(session: Session, account_id: int) -> BlueskyAccount | None:
    return session.get(BlueskyAccount, account_id)


def get_account_settings(session: Session, account_id: int) -> AccountSettings | None:
    return session.scalar(select(AccountSettings).where(AccountSettings.account_id == account_id))


def update_account_status(session: Session, account_id: int, status: str, last_error: str | None = None) -> None:
    account = session.get(BlueskyAccount, account_id)
    if account is not None:
        account.status = status
        account.last_error = last_error[:500] if last_error else None
        session.commit()


def remove_account(session: Session, account_id: int) -> bool:
    account = session.get(BlueskyAccount, account_id)
    if account is None:
        return False
    session.query(TargetUser).filter(TargetUser.account_id == account_id).delete(synchronize_session=False)
    session.query(AccountSettings).filter(AccountSettings.account_id == account_id).delete(synchronize_session=False)
    session.query(ChatAutoReply).filter(ChatAutoReply.account_id == account_id).delete(synchronize_session=False)
    session.query(ChatMessage).filter(ChatMessage.account_id == account_id).delete(synchronize_session=False)
    session.query(ChatConversation).filter(ChatConversation.account_id == account_id).delete(synchronize_session=False)
    session.query(FollowbackNotification).filter(FollowbackNotification.account_id == account_id).delete(synchronize_session=False)
    session.query(FollowbackAction).filter(FollowbackAction.account_id == account_id).delete(synchronize_session=False)
    session.query(AccountNotification).filter(AccountNotification.account_id == account_id).delete(synchronize_session=False)
    session.delete(account)
    session.commit()
    return True


def target_exists(session: Session, did: str, handle: str, account_id: int | None = None) -> bool:
    query = select(TargetUser.id).where((TargetUser.did == did) | (TargetUser.handle == handle))
    if account_id is not None:
        query = query.where(TargetUser.account_id == account_id)
    return session.scalar(query) is not None


def save_discovered_user(
    session: Session,
    *,
    account_id: int | None,
    handle: str,
    did: str,
    follower_count: int,
    matched_keyword: str,
) -> TargetUser:
    query = select(TargetUser).where(TargetUser.did == did)
    if account_id is not None:
        query = query.where(TargetUser.account_id == account_id)
    user = session.scalar(query)
    if user is None:
        user = TargetUser(account_id=account_id, handle=handle, did=did, follower_count=follower_count, matched_keyword=matched_keyword)
        session.add(user)
    else:
        user.follower_count = follower_count
        user.matched_keyword = matched_keyword
    session.commit()
    return user


def mark_followed(session: Session, did: str, account_id: int | None = None) -> None:
    query = select(TargetUser).where(TargetUser.did == did)
    if account_id is not None:
        query = query.where(TargetUser.account_id == account_id)
    user = session.scalar(query)
    if user:
        user.status = "followed"
        user.followed_at_timestamp = datetime.now(timezone.utc)
        session.commit()


def mark_failed(session: Session, did: str, reason: str = "failed", account_id: int | None = None) -> None:
    query = select(TargetUser).where(TargetUser.did == did)
    if account_id is not None:
        query = query.where(TargetUser.account_id == account_id)
    user = session.scalar(query)
    if user:
        user.status = reason[:32]
        session.commit()


def list_targets(session: Session, limit: int | None = None, account_id: int | None = None) -> list[TargetUser]:
    query = select(TargetUser).order_by(TargetUser.id.desc())
    if account_id is not None:
        query = query.where(TargetUser.account_id == account_id)
    if limit is not None:
        query = query.limit(limit)
    return list(session.scalars(query))


def target_counts(session: Session, account_id: int | None = None) -> dict[str, int]:
    query = select(TargetUser.status, func.count(TargetUser.id)).group_by(TargetUser.status)
    if account_id is not None:
        query = query.where(TargetUser.account_id == account_id)
    rows = session.execute(query).all()
    counts = {status: int(total) for status, total in rows}
    counts["total"] = sum(counts.values())
    counts["followed"] = counts.get("followed", 0)
    counts["pending"] = counts["total"] - counts["followed"]
    return counts


def count_follows_today(session: Session, account_id: int | None = None) -> int:
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    query = select(func.count(TargetUser.id)).where(TargetUser.followed_at_timestamp >= start)
    if account_id is not None:
        query = query.where(TargetUser.account_id == account_id)
    target_count = int(session.scalar(query) or 0)
    duplicate_target_today = (
        select(TargetUser.id)
        .where(
            TargetUser.account_id == FollowbackAction.account_id,
            TargetUser.did == FollowbackAction.did,
            TargetUser.followed_at_timestamp >= start,
        )
        .exists()
    )
    followback_query = select(func.count(FollowbackAction.id)).where(
        FollowbackAction.followed_at >= start,
        FollowbackAction.counts_toward_daily_cap.is_(True),
        ~duplicate_target_today,
    )
    if account_id is not None:
        followback_query = followback_query.where(FollowbackAction.account_id == account_id)
    return target_count + int(session.scalar(followback_query) or 0)
