import json
from time import sleep

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from django_app.features.identity.telegram_membership import (
    CHANNEL_CHAT_ID,
    TelegramUnavailable,
    handle_telegram_update,
    telegram_api,
    telegram_ready,
)


class Command(BaseCommand):
    help = 'Run the Telegram membership bot using long polling.'

    def add_arguments(self, parser):
        parser.add_argument('--check', action='store_true', help='Check bot connectivity and channel permissions, then exit.')

    def handle(self, *args, **options):
        if settings.TELEGRAM_UPDATE_MODE != 'polling' or not telegram_ready():
            raise CommandError('Set TELEGRAM_UPDATE_MODE=polling and configure the bot username and token.')

        try:
            bot = telegram_api('getMe')
            if bot['username'].lower() != settings.TELEGRAM_BOT_USERNAME.lower():
                raise CommandError('The configured username does not match the bot token.')
            webhook = telegram_api('getWebhookInfo')
            if webhook['url']:
                raise CommandError('This bot has an active webhook. Remove it in Telegram before starting polling.')
            channel_member = telegram_api('getChatMember', chat_id=CHANNEL_CHAT_ID, user_id=bot['id'])
            if channel_member['status'] not in {'administrator', 'creator'}:
                raise CommandError('Add the bot as an administrator of @easyenglishapp.')
        except TelegramUnavailable:
            raise CommandError('Could not connect to Telegram or confirm access to @easyenglishapp.') from None

        if options['check']:
            self.stdout.write(self.style.SUCCESS('Telegram bot and channel access verified.'))
            return

        self.stdout.write(self.style.SUCCESS('Telegram bot is listening for messages.'))
        offset = 0
        try:
            while True:
                try:
                    updates = telegram_api(
                        'getUpdates',
                        request_timeout=35,
                        timeout=25,
                        offset=offset,
                        allowed_updates=json.dumps(['message', 'callback_query', 'chat_member']),
                    )
                except TelegramUnavailable:
                    self.stderr.write('Telegram polling failed. Retrying in 5 seconds.')
                    sleep(5)
                    continue

                for update in updates:
                    close_old_connections()
                    reply = handle_telegram_update(update)
                    if reply:
                        try:
                            telegram_api(reply.pop('method'), **reply)
                        except TelegramUnavailable:
                            self.stderr.write('Could not deliver a Telegram bot reply.')
                    offset = update['update_id'] + 1
        except KeyboardInterrupt:
            self.stdout.write('Telegram bot stopped.')
