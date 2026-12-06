import json
from urllib.parse import urlsplit

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from django_app.features.identity.telegram_membership import (
    TelegramUnavailable,
    telegram_api,
    telegram_ready,
)


class Command(BaseCommand):
    help = 'Register the Easy English membership webhook with the configured Telegram bot.'

    def add_arguments(self, parser):
        parser.add_argument('api_origin', help='Public HTTPS origin of the Easy English API gateway')

    def handle(self, *args, **options):
        if settings.TELEGRAM_UPDATE_MODE != 'webhook' or not telegram_ready():
            raise CommandError('Configure the Telegram bot username, token, and webhook secret.')

        origin = urlsplit(options['api_origin'])
        if (
            origin.scheme != 'https'
            or not origin.hostname
            or origin.username
            or origin.path not in ('', '/')
            or origin.query
            or origin.fragment
        ):
            raise CommandError('Provide an HTTPS API origin, such as https://api.easy-english.uz.')

        try:
            bot = telegram_api('getMe')
            if bot.get('username', '').lower() != settings.TELEGRAM_BOT_USERNAME.lower():
                raise CommandError('The configured username does not match the Telegram bot token.')
            telegram_api(
                'setWebhook',
                url=f'https://{origin.netloc}/api/v1/telegram-membership/webhook/',
                secret_token=settings.TELEGRAM_WEBHOOK_SECRET,
                allowed_updates=json.dumps(['message', 'callback_query', 'chat_member']),
            )
        except TelegramUnavailable:
            raise CommandError('Telegram rejected webhook registration or could not be reached.') from None
        self.stdout.write(self.style.SUCCESS('Telegram membership webhook registered.'))
