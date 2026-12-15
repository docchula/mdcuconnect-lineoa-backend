from django.test import TestCase
from django.core.management import call_command
from unittest.mock import patch, MagicMock


class CancelDefaultRichMenuCommandTestCase(TestCase):
    def setUp(self):
        self.command = "cancel_default_rich_menu"

        self.patcher_api_client = patch(
            "webhook.management.commands.cancel_default_rich_menu.ApiClient"
        )
        self.patcher_messaging_api = patch(
            "webhook.management.commands.cancel_default_rich_menu.MessagingApi"
        )

        self.mock_api_client = self.patcher_api_client.start()
        self.mock_messaging_api = self.patcher_messaging_api.start()

        self.mock_line_bot_api = MagicMock()
        self.mock_messaging_api.return_value = self.mock_line_bot_api

    def tearDown(self):
        self.patcher_api_client.stop()
        self.patcher_messaging_api.stop()

    def test_cancel_default_rich_menu(self):
        # Act
        call_command(self.command)

        # Assert
        self.mock_line_bot_api.cancel_default_rich_menu.assert_called_once_with()
