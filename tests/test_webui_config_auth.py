import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dotenv import dotenv_values
from fastapi.testclient import TestClient

from xianyu_webui.app import auth, config_store, main as web_main


class WebUIConfigAuthTest(unittest.TestCase):
    def test_all_webui_env_example_keys_are_exposed_as_config_fields(self):
        example_path = Path("xianyu_webui/.env.example")
        example_keys = set(dotenv_values(example_path).keys())
        field_keys = {field["key"] for field in config_store.BOT_CONFIG_FIELDS}

        self.assertTrue(example_keys)
        self.assertEqual(set(), example_keys - field_keys)

    def test_default_admin_is_seeded_from_empty_or_placeholder_auth_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text(
                "\n".join(
                    [
                        "WEBUI_SECRET_KEY=replace_with_scripts_create_admin_output",
                        "WEBUI_ADMIN_USERNAME=",
                        "WEBUI_ADMIN_PASSWORD_HASH=replace_with_scripts_create_admin_output",
                        "WEBUI_COOKIE_SECURE=false",
                        "WEBUI_SESSION_HOURS=12",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            config_store.ensure_default_auth_config(env_path)

            values = config_store.read_env(env_path)
            self.assertEqual("admin", values["WEBUI_ADMIN_USERNAME"])
            self.assertNotEqual("replace_with_scripts_create_admin_output", values["WEBUI_SECRET_KEY"])
            self.assertTrue(auth.verify_password("changepassword", values["WEBUI_ADMIN_PASSWORD_HASH"]))
            self.assertEqual("true", values["WEBUI_PASSWORD_CHANGE_REQUIRED"])

    def test_plain_admin_password_is_migrated_to_hash_and_cleared(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text(
                "\n".join(
                    [
                        "WEBUI_SECRET_KEY=test-secret",
                        "WEBUI_ADMIN_USERNAME=admin",
                        "WEBUI_ADMIN_PASSWORD_HASH=",
                        "WEBUI_ADMIN_PASSWORD=legacy-password-123",
                        "WEBUI_COOKIE_SECURE=false",
                        "WEBUI_SESSION_HOURS=12",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            config_store.ensure_default_auth_config(env_path)

            values = config_store.read_env(env_path)
            self.assertEqual("", values["WEBUI_ADMIN_PASSWORD"])
            self.assertTrue(auth.verify_password("legacy-password-123", values["WEBUI_ADMIN_PASSWORD_HASH"]))
            self.assertEqual("false", values["WEBUI_PASSWORD_CHANGE_REQUIRED"])

    def test_default_password_login_must_change_password_before_config_access(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text(
                "\n".join(
                    [
                        "WEBUI_SECRET_KEY=replace_with_scripts_create_admin_output",
                        "WEBUI_ADMIN_USERNAME=admin",
                        "WEBUI_ADMIN_PASSWORD_HASH=replace_with_scripts_create_admin_output",
                        "WEBUI_COOKIE_SECURE=false",
                        "WEBUI_SESSION_HOURS=12",
                        "API_KEY=test-key",
                        "MODEL_BASE_URL=https://example.test/v1",
                        "MODEL_NAME=test-model",
                        "COOKIES_STR=test-cookie",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            with mock.patch.object(web_main, "ENV_PATH", env_path):
                web_main.login_attempts.clear()
                client = TestClient(web_main.app)

                login = client.post(
                    "/api/login",
                    json={"username": "admin", "password": "changepassword"},
                )
                self.assertEqual(200, login.status_code)
                self.assertTrue(login.json()["password_change_required"])

                session = client.get("/api/session")
                self.assertEqual(200, session.status_code)
                csrf_token = session.json()["csrf_token"]
                self.assertTrue(session.json()["password_change_required"])

                blocked = client.get("/api/config")
                self.assertEqual(403, blocked.status_code)
                self.assertIn("修改默认密码", blocked.json()["detail"])

                changed = client.post(
                    "/api/password",
                    headers={auth.CSRF_HEADER: csrf_token},
                    json={
                        "current_password": "changepassword",
                        "new_password": "better-password-123",
                    },
                )
                self.assertEqual(200, changed.status_code)
                self.assertFalse(changed.json()["password_change_required"])

                unlocked = client.get("/api/config")
                self.assertEqual(200, unlocked.status_code)

                fresh_client = TestClient(web_main.app)
                old_login = fresh_client.post(
                    "/api/login",
                    json={"username": "admin", "password": "changepassword"},
                )
                self.assertEqual(401, old_login.status_code)

                new_login = fresh_client.post(
                    "/api/login",
                    json={"username": "admin", "password": "better-password-123"},
                )
                self.assertEqual(200, new_login.status_code)
                self.assertFalse(new_login.json()["password_change_required"])


if __name__ == "__main__":
    unittest.main()
