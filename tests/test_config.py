import os
import unittest
from unittest.mock import patch

from agent.config import get_network


class NetworkConfigurationTests(unittest.TestCase):
    def test_documentation_network_is_valid(self):
        with patch.dict(
            os.environ,
            {"NCCC_NETWORK_CIDR": "192.0.2.0/24"}
        ):
            self.assertEqual(
                str(get_network()),
                "192.0.2.0/24"
            )

    def test_invalid_network_fails_explicitly(self):
        with patch.dict(
            os.environ,
            {"NCCC_NETWORK_CIDR": "not-a-network"}
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "not a valid network"
            ):
                get_network()


if __name__ == "__main__":
    unittest.main()
