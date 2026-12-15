from django.core.management.base import BaseCommand
from linebot.v3.messaging import ApiClient, MessagingApi
from webhook.handlers.base import configuration


class Command(BaseCommand):
    help = (
        "Remove the default rich menu set by this backend. Users without a rich menu "
        "linked to them go back to the default rich menu set in OA Manager."
    )

    def handle(self, *args, **options):
        with ApiClient(configuration) as api_client:
            line_bot_api = MessagingApi(api_client)
            line_bot_api.cancel_default_rich_menu()

        self.stdout.write(self.style.SUCCESS("Default rich menu has been cancelled"))
