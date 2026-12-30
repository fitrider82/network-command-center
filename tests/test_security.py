import os
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.security import HTTPBasicCredentials

from api.security import require_admin, require_mutation_request


class AdministratorAuthenticationTests(unittest.TestCase):
    def test_missing_configuration_is_fail_closed(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(HTTPException) as caught:
                require_admin(None)

        self.assertEqual(caught.exception.status_code, 503)

    def test_valid_credentials_are_accepted(self):
        credentials = HTTPBasicCredentials(
            username="operator",
            password="unique-test-value"
        )

        with patch.dict(
            os.environ,
            {
                "NCCC_ADMIN_USERNAME": "operator",
                "NCCC_ADMIN_PASSWORD": "unique-test-value"
            },
            clear=True
        ):
            self.assertEqual(
                require_admin(credentials),
                "operator"
            )

    def test_invalid_credentials_are_rejected(self):
        credentials = HTTPBasicCredentials(
            username="operator",
            password="wrong-test-value"
        )

        with patch.dict(
            os.environ,
            {
                "NCCC_ADMIN_USERNAME": "operator",
                "NCCC_ADMIN_PASSWORD": "unique-test-value"
            },
            clear=True
        ):
            with self.assertRaises(HTTPException) as caught:
                require_admin(credentials)

        self.assertEqual(caught.exception.status_code, 401)


class MutationProtectionTests(unittest.TestCase):
    def test_valid_custom_header_is_accepted(self):
        require_mutation_request("1")

    def test_missing_custom_header_is_rejected(self):
        with self.assertRaises(HTTPException) as caught:
            require_mutation_request(None)

        self.assertEqual(caught.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
