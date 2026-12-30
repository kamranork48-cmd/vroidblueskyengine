import os
import unittest
from pathlib import Path
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from config import get_settings
from database import (
    AccountSettings,
    Base,
    BlueskyAccount,
    ChatAutoReply,
    ChatConversation,
    ChatMessage,
    User,
)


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


class AutomaticChatReplyTests(unittest.TestCase):
    def test_portfolio_directory_contains_shared_artwork(self) -> None:
        portfolio = Path("PREVIOUS ARTWORKS")
        images = list(portfolio.glob("*"))
        self.assertTrue(portfolio.is_dir())
        self.assertEqual(len(images), 12)
        self.assertTrue(all(image.suffix.casefold() in {".jpg", ".jpeg", ".png", ".webp"} for image in images))

    def setUp(self) -> None:
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        now = datetime.now(timezone.utc)
        with self.session_factory() as session:
            user = User(username="ai-chat-test", password_hash="unused")
            session.add(user)
            session.flush()
            account = BlueskyAccount(
                handle="ai-chat-test.bsky.social",
                encrypted_app_password="unused",
                created_by_user_id=user.id,
            )
            session.add(account)
            session.flush()
            session.add_all(
                [
                    AccountSettings(
                        account_id=account.id,
                        ai_chat_auto_reply_enabled=True,
                        ai_chat_enabled_at=now - timedelta(minutes=1),
                    ),
                    ChatConversation(
                        account_id=account.id,
                        conversation_id="convo-1",
                        participant_did="did:plc:prospect",
                    ),
                ]
            )
            session.commit()
            self.account_id = account.id
        self.inbound = {
            "id": "incoming-1",
            "text": "Hi, can you tell me more about your work?",
            "sender": {"did": "did:plc:prospect"},
            "sentAt": now.isoformat(),
        }
        self.conversation_payload = {
            "id": "convo-1",
            "status": "accepted",
            "lastMessage": self.inbound,
        }
        self.client = SimpleNamespace(
            chat_get_messages=Mock(return_value=SimpleNamespace(content={"messages": [self.inbound]})),
            chat_send_message=Mock(
                return_value=SimpleNamespace(
                    content={
                        "message": {
                            "id": "outgoing-1",
                            "text": "Thanks for reaching out!",
                            "sender": {"did": "did:plc:account"},
                            "sentAt": now.isoformat(),
                        }
                    }
                )
            ),
        )
        patchers = (
            patch.object(main, "session_factory", self.session_factory),
            patch.object(main, "is_global_emergency_stop_active", return_value=False),
            patch.object(main, "record_audit_event"),
        )
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        main.auto_reply_contact_locks.clear()
        self.engine.dispose()

    def test_sends_once_and_records_local_reply(self) -> None:
        with patch.object(main, "generate_chat_reply", return_value={"reply": "Thanks for reaching out!", "handoff": False}):
            main._try_auto_reply(self.account_id, self.client, "did:plc:account", self.conversation_payload)
            main._try_auto_reply(self.account_id, self.client, "did:plc:account", self.conversation_payload)

        self.client.chat_send_message.assert_called_once_with("convo-1", "Thanks for reaching out!")
        with self.session_factory() as session:
            reply = session.scalar(select(ChatAutoReply))
            sent_message = session.scalar(select(ChatMessage).where(ChatMessage.message_id == "outgoing-1"))
            self.assertEqual(reply.status, "sent")
            self.assertEqual(reply.response_message_id, "outgoing-1")
            self.assertIsNotNone(sent_message)

    def test_old_daily_limit_status_is_not_returned_as_latest(self) -> None:
        with self.session_factory() as session:
            session.add(
                ChatAutoReply(
                    account_id=self.account_id,
                    conversation_id="convo-1",
                    incoming_message_id="incoming-old",
                    participant_did="did:plc:prospect",
                    status="daily_limit",
                )
            )
            session.commit()

        import asyncio

        request = SimpleNamespace(cookies={"session": "unused"})
        with patch.object(main, "require_user", return_value=SimpleNamespace(id=1)), patch.object(
            main,
            "require_account",
            return_value=SimpleNamespace(
                id=self.account_id,
                status="active",
                chat_sync_status="ok",
                chat_sync_error=None,
                chat_sync_retry_at=None,
            ),
        ), patch.object(main, "is_global_emergency_stop_active", return_value=False), patch.object(
            main,
            "_inbox_sync_block_reason",
            return_value=None,
        ):
            result = asyncio.run(main.get_ai_chat_settings(request, self.account_id))

        self.assertIsNone(result["last_reply"])

    def test_continues_same_chat_and_blocks_other_account_contact(self) -> None:
        second_inbound = {
            "id": "incoming-2",
            "text": "I mostly stream cozy games.",
            "sender": {"did": "did:plc:prospect"},
            "sentAt": (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat(),
        }
        first_outgoing = {
            "id": "outgoing-1",
            "text": "Thanks for reaching out!",
            "sender": {"did": "did:plc:account"},
            "sentAt": datetime.now(timezone.utc).isoformat(),
        }
        second_outgoing = {
            "id": "outgoing-2",
            "text": "That sounds fun. What do you like about those games?",
            "sender": {"did": "did:plc:account"},
            "sentAt": (datetime.now(timezone.utc) + timedelta(seconds=2)).isoformat(),
        }
        self.client.chat_send_message.side_effect = [
            SimpleNamespace(content={"message": first_outgoing}),
            SimpleNamespace(content={"message": second_outgoing}),
        ]
        generator = Mock(
            side_effect=[
                {"reply": first_outgoing["text"], "handoff": False},
                {"reply": second_outgoing["text"], "handoff": False},
            ]
        )
        with patch.object(main, "generate_chat_reply", generator):
            main._try_auto_reply(self.account_id, self.client, "did:plc:account", self.conversation_payload)
            self.client.chat_get_messages.return_value = SimpleNamespace(
                content={"messages": [self.inbound, first_outgoing, second_inbound]}
            )
            second_payload = {
                **self.conversation_payload,
                "lastMessage": second_inbound,
            }
            main._try_auto_reply(self.account_id, self.client, "did:plc:account", second_payload)

            self.assertEqual(
                [message["role"] for message in generator.call_args_list[1].args[0]],
                ["system", "user", "assistant", "user"],
            )

            with self.session_factory() as session:
                other_account = BlueskyAccount(
                    handle="second-ai-chat.bsky.social",
                    encrypted_app_password="unused",
                    created_by_user_id=1,
                )
                session.add(other_account)
                session.flush()
                session.add_all(
                    [
                        AccountSettings(
                            account_id=other_account.id,
                            ai_chat_auto_reply_enabled=True,
                            ai_chat_enabled_at=datetime.now(timezone.utc) - timedelta(minutes=1),
                        ),
                        ChatConversation(
                            account_id=other_account.id,
                            conversation_id="convo-2",
                            participant_did="did:plc:prospect",
                        ),
                    ]
                )
                other_account_id = other_account.id
                session.commit()
            other_inbound = {
                "id": "incoming-other-account",
                "text": "Can you tell me about your services?",
                "sender": {"did": "did:plc:prospect"},
                "sentAt": datetime.now(timezone.utc).isoformat(),
            }
            other_client = SimpleNamespace(chat_send_message=Mock())
            main._try_auto_reply(
                other_account_id,
                other_client,
                "did:plc:other-account",
                {
                    "id": "convo-2",
                    "status": "accepted",
                    "lastMessage": other_inbound,
                },
            )

        self.assertEqual(self.client.chat_send_message.call_count, 2)
        other_client.chat_send_message.assert_not_called()
        self.assertEqual(generator.call_count, 2)
        with self.session_factory() as session:
            self.assertEqual(
                session.scalar(
                    select(ChatAutoReply.status).where(
                        ChatAutoReply.incoming_message_id == "incoming-other-account"
                    )
                ),
                "cross_account_duplicate",
            )

    def test_disabled_account_does_not_generate_or_send(self) -> None:
        with self.session_factory() as session:
            account_settings = session.scalar(select(AccountSettings).where(AccountSettings.account_id == self.account_id))
            account_settings.ai_chat_auto_reply_enabled = False
            session.commit()

        with patch.object(main, "generate_chat_reply") as generate:
            main._try_auto_reply(self.account_id, self.client, "did:plc:account", self.conversation_payload)

        generate.assert_not_called()
        self.client.chat_send_message.assert_not_called()

    def test_retries_same_inbound_after_temporary_generation_failure(self) -> None:
        with self.session_factory() as session:
            session.add(
                ChatAutoReply(
                    account_id=self.account_id,
                    conversation_id="convo-1",
                    incoming_message_id="incoming-1",
                    participant_did="did:plc:prospect",
                    status="failed",
                    error="Could not reach the local Ollama service",
                    created_at=datetime.now(timezone.utc) - timedelta(minutes=2),
                )
            )
            session.commit()

        with patch.object(main, "generate_chat_reply", return_value={"reply": "Hello!", "handoff": False}):
            main._try_auto_reply(self.account_id, self.client, "did:plc:account", self.conversation_payload)

        self.client.chat_send_message.assert_called_once_with("convo-1", "Hello!")
        with self.session_factory() as session:
            reply = session.scalar(select(ChatAutoReply))
            self.assertEqual(reply.status, "sent")
            self.assertEqual(reply.error, "")

    def test_does_not_reply_to_messages_that_predate_enablement(self) -> None:
        with self.session_factory() as session:
            account_settings = session.scalar(select(AccountSettings).where(AccountSettings.account_id == self.account_id))
            account_settings.ai_chat_enabled_at = datetime.now(timezone.utc) + timedelta(minutes=1)
            session.commit()

        with patch.object(main, "generate_chat_reply") as generate:
            main._try_auto_reply(self.account_id, self.client, "did:plc:account", self.conversation_payload)

        generate.assert_not_called()
        self.client.chat_send_message.assert_not_called()

    def test_disable_during_generation_blocks_send(self) -> None:
        def disable_then_generate(*args, **kwargs):
            with self.session_factory() as session:
                account_settings = session.scalar(
                    select(AccountSettings).where(AccountSettings.account_id == self.account_id)
                )
                account_settings.ai_chat_auto_reply_enabled = False
                account_settings.ai_chat_enabled_at = None
                session.commit()
            return {"reply": "Thanks for reaching out!", "handoff": False}

        with patch.object(main, "generate_chat_reply", side_effect=disable_then_generate):
            main._try_auto_reply(self.account_id, self.client, "did:plc:account", self.conversation_payload)

        self.client.chat_send_message.assert_not_called()
        with self.session_factory() as session:
            reply = session.scalar(select(ChatAutoReply))
            self.assertEqual(reply.status, "paused")

    def test_pricing_conversation_is_answered_without_human_handoff(self) -> None:
        with patch.object(main, "generate_chat_reply", return_value={"reply": "Tell me about the artwork, character count, and style so we can discuss the scope."}) as generate:
            main._try_auto_reply(self.account_id, self.client, "did:plc:account", self.conversation_payload)

        self.client.chat_send_message.assert_called_once()
        system_prompt = generate.call_args.args[0][0]["content"]
        self.assertIn("You are Julie Evan", system_prompt)
        self.assertIn("laid-back, witty, and warm", system_prompt)
        self.assertIn("contractions, short sentences", system_prompt)
        self.assertIn("optionally with a light joke", system_prompt)
        self.assertNotIn("say youre human", system_prompt)
        self.assertIn("based in the United States", system_prompt)
        self.assertIn("one or two relevant questions", system_prompt)
        self.assertIn("do not repeatedly pitch", system_prompt)
        self.assertIn("Do not make every conversation a sales conversation", system_prompt)
        self.assertIn("Never initiate sexual topics", system_prompt)
        self.assertIn("If there has been a response delay", system_prompt)
        self.assertIn("Julie's AI assistant", system_prompt)
        self.assertIn("truthfully that you are Julie's AI assistant", system_prompt)
        self.assertIn("do not lead with an unsolicited AI disclosure", system_prompt)
        self.assertIn("four-stage conversation approach", system_prompt)
        self.assertIn("Never invent prices", system_prompt)
        self.assertNotIn("Set handoff=true", system_prompt)
        self.assertIn("portfolio", system_prompt)
        with self.session_factory() as session:
            reply = session.scalar(select(ChatAutoReply))
            self.assertEqual(reply.status, "sent")

    def test_global_emergency_stop_blocks_model_and_send(self) -> None:
        with patch.object(main, "is_global_emergency_stop_active", return_value=True):
            with patch.object(main, "generate_chat_reply") as generate:
                main._try_auto_reply(self.account_id, self.client, "did:plc:account", self.conversation_payload)

        generate.assert_not_called()
        self.client.chat_send_message.assert_not_called()


if __name__ == "__main__":
    unittest.main()
