import os
import unittest
from unittest.mock import patch

from fastapi import HTTPException, Response

from api.security import (
    SESSION_COOKIE_NAME,
    SESSION_LIFETIME_SECONDS,
    authenticate_admin,
    create_session_token,
    require_admin,
    require_mutation_request,
    session_username,
    set_session_cookie,
)


AUTH_ENV = {
    "NCCC_ADMIN_USERNAME": "operator",
    "NCCC_ADMIN_PASSWORD": "unique-test-value",
    "NCCC_SESSION_SECRET": "test-session-secret-with-32-bytes-minimum",
}


class AdministratorAuthenticationTests(unittest.TestCase):
    def test_missing_configuration_is_fail_closed(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(HTTPException) as caught:
                require_admin(None)

        self.assertEqual(caught.exception.status_code, 503)

    def test_valid_credentials_are_accepted(self):
        with patch.dict(os.environ, AUTH_ENV, clear=True):
            self.assertEqual(
                authenticate_admin("operator", "unique-test-value"),
                "operator"
            )

    def test_invalid_credentials_are_rejected(self):
        with patch.dict(os.environ, AUTH_ENV, clear=True):
            with self.assertRaises(HTTPException) as caught:
                authenticate_admin("operator", "wrong-test-value")

        self.assertEqual(caught.exception.status_code, 401)

    def test_valid_session_cookie_authenticates(self):
        with patch.dict(os.environ, AUTH_ENV, clear=True):
            token = create_session_token("operator")

            self.assertEqual(
                require_admin(token),
                "operator"
            )

    def test_tampered_session_cookie_is_rejected(self):
        with patch.dict(os.environ, AUTH_ENV, clear=True):
            token = create_session_token("operator", now=1000)

            payload, signature = token.split(".", 1)
            tampered = f"{payload}.{('A' if signature[0] != 'A' else 'B')}{signature[1:]}"

            self.assertIsNone(session_username(tampered, now=1000))

            with self.assertRaises(HTTPException) as caught:
                with patch("api.security.time.time", return_value=1000):
                    require_admin(tampered)

        self.assertEqual(caught.exception.status_code, 401)

    def test_session_expires_after_thirty_days(self):
        with patch.dict(os.environ, AUTH_ENV, clear=True):
            token = create_session_token("operator", now=1000)

            self.assertEqual(
                session_username(
                    token,
                    now=1000 + SESSION_LIFETIME_SECONDS - 1
                ),
                "operator"
            )
            self.assertIsNone(session_username(
                token,
                now=1000 + SESSION_LIFETIME_SECONDS
            ))

    def test_session_cookie_name_is_host_specific(self):
        self.assertEqual(SESSION_COOKIE_NAME, "nccc_session")

    def test_session_cookie_is_secure_http_only_and_persistent(self):
        with patch.dict(os.environ, AUTH_ENV, clear=True):
            response = Response()
            set_session_cookie(response, "operator")

        cookie = response.headers["set-cookie"].lower()
        self.assertIn("httponly", cookie)
        self.assertIn("secure", cookie)
        self.assertIn("samesite=strict", cookie)
        self.assertIn(
            f"max-age={SESSION_LIFETIME_SECONDS}",
            cookie
        )


class MutationProtectionTests(unittest.TestCase):
    def test_valid_custom_header_is_accepted(self):
        require_mutation_request("1")

    def test_missing_custom_header_is_rejected(self):
        with self.assertRaises(HTTPException) as caught:
            require_mutation_request(None)

        self.assertEqual(caught.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
