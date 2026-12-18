import json
import os
import tempfile
import unittest

from src.bpo.auth import AuthStore, hash_password


class AuthStoreTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.seed_path = os.path.join(self.temp_dir.name, "seed.json")
        self.db_path = os.path.join(self.temp_dir.name, "accounts.sqlite3")
        with open(self.seed_path, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "users": [
                        {
                            "username": "admin",
                            "display_name": "管理员甲",
                            "role": "admin",
                            "channels": ["ud", "qiyu"],
                            "must_change_password": False,
                            "password_hash": hash_password("AdminPass!123"),
                        },
                        {
                            "username": "agent1",
                            "display_name": "一线甲",
                            "role": "agent",
                            "channels": ["ud"],
                            "must_change_password": False,
                            "password_hash": hash_password("AgentPass!123"),
                        },
                    ]
                },
                handle,
                ensure_ascii=False,
            )
        self.store = AuthStore(self.db_path, self.seed_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_seed_roles_permissions_and_session(self):
        users = self.store.list_users()
        self.assertEqual(len(users), 2)
        admin = next(user for user in users if user["username"] == "admin")
        agent = next(user for user in users if user["username"] == "agent1")
        self.assertIn("accounts.manage", admin["permissions"])
        self.assertIn("monitor.self", agent["permissions"])
        self.assertNotIn("monitor.all", agent["permissions"])

        user, token, _ = self.store.authenticate(
            "管理员甲", "AdminPass!123", ip="127.0.0.1"
        )
        self.assertEqual(user["username"], "admin")
        resolved = self.store.resolve_session(token)
        self.assertEqual(resolved["display_name"], "管理员甲")
        self.store.revoke_session(token, user, "127.0.0.1")
        self.assertIsNone(self.store.resolve_session(token))

    def test_wrong_password_and_rate_limit(self):
        with self.assertRaises(PermissionError):
            self.store.authenticate("agent1", "wrong-password", ip="10.0.0.1")
        for _ in range(4):
            with self.assertRaises(PermissionError):
                self.store.authenticate("agent1", "wrong-password", ip="10.0.0.1")
        with self.assertRaisesRegex(PermissionError, "登录尝试过多"):
            self.store.authenticate("agent1", "AgentPass!123", ip="10.0.0.1")

    def test_change_password_revokes_sessions(self):
        user, token, _ = self.store.authenticate(
            "agent1", "AgentPass!123", ip="127.0.0.1"
        )
        changed = self.store.change_password(
            user["id"],
            "AgentPass!123",
            "NewAgentPass!456",
            "127.0.0.1",
        )
        self.assertFalse(changed["must_change_password"])
        self.assertIsNone(self.store.resolve_session(token))
        authenticated, _, _ = self.store.authenticate(
            "agent1", "NewAgentPass!456", ip="127.0.0.1"
        )
        self.assertEqual(authenticated["username"], "agent1")

    def test_admin_can_create_update_and_reset_user(self):
        admin, _, _ = self.store.authenticate(
            "admin", "AdminPass!123", ip="127.0.0.1"
        )
        created, temporary_password = self.store.create_user(
            "agent2",
            "一线乙",
            "agent",
            ["qiyu"],
            actor=admin,
            ip="127.0.0.1",
        )
        self.assertTrue(created["must_change_password"])
        self.assertEqual(created["channels"], ["qiyu"])
        authenticated, _, _ = self.store.authenticate(
            "agent2", temporary_password, ip="127.0.0.1"
        )
        self.assertTrue(authenticated["must_change_password"])

        updated = self.store.update_user(
            created["id"],
            "一线乙",
            "agent",
            ["ud", "qiyu"],
            "disabled",
            actor=admin,
            ip="127.0.0.1",
        )
        self.assertEqual(updated["status"], "disabled")
        with self.assertRaises(PermissionError):
            self.store.authenticate("agent2", temporary_password, ip="127.0.0.1")

        reset_password = self.store.reset_password(
            admin["id"], actor=admin, ip="127.0.0.1"
        )
        self.assertGreaterEqual(len(reset_password), 12)


if __name__ == "__main__":
    unittest.main()
