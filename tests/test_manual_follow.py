import asyncio
import os
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from config import get_settings
from database import AccountSettings, Base, BlueskyAccount, TargetUser, User, count_follows_today
from safety import is_global_emergency_stop_active


def _import_main_with_isolated_database():
    previous_database_url = os.environ.get("DATABASE_URL")
    get_settings.cache_clear()
    os.environ["DATABASE_URL"] = "sqlite://"
    try:
        import main as app_module
        return app_module
    finally:
        if previous_database_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous_database_url


main = _import_main_with_isolated_database()
get_settings.cache_clear()


class TakedownError(Exception):
    def __init__(self) -> None:
        super().__init__("Bluesky account was taken down")
        self.response = SimpleNamespace(
            status_code=401,
            content=SimpleNamespace(error="AccountTakedown", message="Account has been taken down"),
            headers={},
        )


class ManualFollowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        with self.session_factory() as session:
            user = User(username="manual-follow-test", password_hash="unused")
            session.add(user)
            session.flush()
            self.account = BlueskyAccount(
                handle="manual-follow-test.bsky.social",
                encrypted_app_password="unused",
                created_by_user_id=user.id,
            )
            session.add(self.account)
            session.flush()
            session.add_all(
                [
                    AccountSettings(account_id=self.account.id, max_follows_per_day=1),
                    TargetUser(
                        account_id=self.account.id,
                        handle="discovered.bsky.social",
                        did="did:plc:discovered",
                        status="discovered",
                    ),
                ]
            )
            session.commit()
            self.account_id = self.account.id
        self.client = SimpleNamespace(
            get_profile=Mock(return_value=SimpleNamespace(viewer_following=False)),
            follow=Mock(return_value="at://follow-record"),
        )
        patches = (
            patch.object(main, "session_factory", self.session_factory),
            patch.object(main, "require_editor", return_value=SimpleNamespace(id=1)),
            patch.object(main, "require_account", return_value=self.account),
            patch.object(main, "_chat_client_for_account", return_value=(self.account, self.client)),
            patch.object(main, "is_global_emergency_stop_active", return_value=False),
            patch.object(main, "record_audit_event"),
            patch.object(main.logger, "exception"),
        )
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        main.manual_follow_locks.clear()
        self.engine.dispose()

    def test_follow_is_explicit_recorded_and_idempotent(self) -> None:
        async def submit_twice():
            return await asyncio.gather(
                main.follow_discovered_target(object(), self.account_id, "did:plc:discovered"),
                main.follow_discovered_target(object(), self.account_id, "did:plc:discovered"),
            )

        results = asyncio.run(submit_twice())

        self.assertEqual({result["already_following"] for result in results}, {False, True})
        self.client.follow.assert_called_once_with("did:plc:discovered")
        with self.session_factory() as session:
            target = session.scalar(select(TargetUser).where(TargetUser.did == "did:plc:discovered"))
            self.assertEqual(target.status, "followed")
            self.assertIsNotNone(target.followed_at_timestamp)
            self.assertEqual(count_follows_today(session, self.account_id), 1)

    def test_follow_obeys_per_account_daily_limit(self) -> None:
        with self.session_factory() as session:
            session.add(
                TargetUser(
                    account_id=self.account_id,
                    handle="already-followed.bsky.social",
                    did="did:plc:already-followed",
                    status="followed",
                    followed_at_timestamp=datetime.now(timezone.utc),
                )
            )
            session.commit()

        with self.assertRaises(HTTPException) as raised:
            asyncio.run(main.follow_discovered_target(object(), self.account_id, "did:plc:discovered"))

        self.assertEqual(raised.exception.status_code, 429)
        self.client.follow.assert_not_called()

    def test_existing_follow_is_marked_without_consuming_daily_limit(self) -> None:
        self.client.get_profile.return_value.viewer_following = True

        result = asyncio.run(
            main.follow_discovered_target(object(), self.account_id, "did:plc:discovered")
        )

        self.assertTrue(result["already_following"])
        self.client.follow.assert_not_called()
        with self.session_factory() as session:
            target = session.scalar(select(TargetUser).where(TargetUser.did == "did:plc:discovered"))
            self.assertEqual(target.status, "followed")
            self.assertIsNone(target.followed_at_timestamp)
            self.assertEqual(count_follows_today(session, self.account_id), 0)

    def test_follow_is_blocked_by_global_emergency_stop(self) -> None:
        with patch.object(main, "is_global_emergency_stop_active", return_value=True):
            with self.assertRaises(HTTPException) as raised:
                asyncio.run(main.follow_discovered_target(object(), self.account_id, "did:plc:discovered"))

        self.assertEqual(raised.exception.status_code, 423)
        self.client.get_profile.assert_not_called()

    def test_takedown_response_activates_existing_account_protection(self) -> None:
        self.client.get_profile.side_effect = TakedownError()

        with self.assertRaises(HTTPException) as raised:
            asyncio.run(main.follow_discovered_target(object(), self.account_id, "did:plc:discovered"))

        self.assertEqual(raised.exception.status_code, 423)
        self.assertTrue(is_global_emergency_stop_active(self.session_factory))
        with self.session_factory() as session:
            account = session.get(BlueskyAccount, self.account_id)
            self.assertEqual(account.status, "suspended")

    def test_only_saved_discovery_results_can_be_followed(self) -> None:
        with self.assertRaises(HTTPException) as raised:
            asyncio.run(main.follow_discovered_target(object(), self.account_id, "did:plc:unknown"))

        self.assertEqual(raised.exception.status_code, 404)
        self.client.get_profile.assert_not_called()
