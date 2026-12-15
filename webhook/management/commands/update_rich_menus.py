from django.core.management.base import BaseCommand, CommandError
from django.conf import settings
from linebot.v3.messaging import ApiClient, MessagingApi
from linebot.v3.messaging.api import MessagingApiBlob
from linebot.v3.messaging.exceptions import ApiException
from webhook.handlers.base import configuration
from webhook.constants import RichMenuNameEnum, RICH_MENU_MAPPINGS
from webhook.models import RichMenu
import os


NAME_KEY = "name"
DEFAULT_KEY = "default"


class Command(BaseCommand):
    help = "Command line to update rich menus"

    def add_arguments(self, parser):
        parser.add_argument(f"--{NAME_KEY}", type=str, help="Rich menu name to update")
        parser.add_argument(
            f"--{DEFAULT_KEY}",
            action="store_true",
            help=(
                "Also set this rich menu as the default for all users who have no "
                "rich menu linked to them (overrides the default set in OA Manager)"
            ),
        )

    def handle(self, *args, **options):
        rich_menu_name = options.get(NAME_KEY)
        if rich_menu_name is None:
            raise CommandError("Rich menu name is required")

        rich_menu_name = rich_menu_name.strip().lower()
        try:
            RichMenuNameEnum(rich_menu_name)
        except ValueError:
            raise CommandError(f"Rich menu name '{rich_menu_name}' is not available")

        with ApiClient(configuration) as api_client:
            line_bot_api = MessagingApi(api_client)
            line_bot_api_blob = MessagingApiBlob(api_client)

        rich_menu_object = RichMenu.objects.filter(name=rich_menu_name).first()
        if rich_menu_object:
            line_bot_api.delete_rich_menu(rich_menu_object.rich_menu_id)

        rich_menu_request = RICH_MENU_MAPPINGS.get(rich_menu_name)

        try:
            line_bot_api.validate_rich_menu_object(rich_menu_request)
        except ApiException:
            raise CommandError(f"Invalid payload for rich menu '{rich_menu_name}'")

        path_to_file = os.path.join(
            settings.BASE_DIR, "assets", "images", "rich_menus", f"{rich_menu_name}.jpg"
        )
        if not os.path.isfile(path_to_file):
            raise CommandError(f"Image for rich menu '{rich_menu_name}' not found")

        response = line_bot_api.create_rich_menu(rich_menu_request)
        rich_menu_id = response.rich_menu_id

        with open(path_to_file, "rb") as image_file:
            line_bot_api_blob.set_rich_menu_image(
                rich_menu_id=rich_menu_id,
                body=image_file.read(),
                _headers={"Content-Type": "image/png"},
            )

        RichMenu.objects.update_or_create(
            name=rich_menu_name, defaults={"rich_menu_id": rich_menu_id}
        )

        self.stdout.write(
            self.style.SUCCESS(f"Rich menu '{rich_menu_name}' has been created")
        )

        # Deleting the old rich menu above also removes it as the default,
        # so the default must be set again on every update
        if options.get(DEFAULT_KEY):
            line_bot_api.set_default_rich_menu(rich_menu_id)
            self.stdout.write(
                self.style.SUCCESS(f"Rich menu '{rich_menu_name}' is now the default")
            )
