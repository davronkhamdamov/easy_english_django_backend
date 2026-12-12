# Telegram membership for the Flutter app

The signed-in Flutter app checks membership in [@easyenglishapp](https://t.me/easyenglishapp) before showing learning screens. Learners tap **Open Telegram bot** in the app, then tap **Start** in Telegram. The bot offers **Join @easyenglishapp** and **Verify subscription**. The app rechecks access when the learner returns. The bot links the Telegram account using a one-time code valid for 10 minutes. Django checks current membership against channel ID `-1003742424124` at sign-in, when the app returns to the foreground, and every two minutes while it is open. A confirmed exit returns the learner to the gate. The bot records the most recent exit Telegram reports for each linked account.

## Run the bot on your backend

Use the ignored `easy_english_django_backend/.env` file for local Django configuration. Set `TELEGRAM_BOT_USERNAME`, `TELEGRAM_BOT_TOKEN`, and `TELEGRAM_UPDATE_MODE=polling`. Add the bot as a channel administrator. Then run the following commands from the Django directory:

```sh
venv/bin/python manage.py migrate
venv/bin/python manage.py run_telegram_bot
```

Run one polling worker per bot. The worker replies to a regular **Start** with directions. To link a learner account, open the bot from **Open Telegram bot** in the app. Set `TELEGRAM_MEMBERSHIP_REQUIRED=true` on Django when ready to enforce membership. Restart Django after changing its environment. The Flutter app reads the access decision from Django each time it opens the gate.

## Use a webhook instead

1. Create a dedicated bot with [@BotFather](https://t.me/BotFather) and add it as an administrator of @easyenglishapp.
2. Set these environment variables on Django. For the root Compose stack, use its environment or ignored `.env` file.
   - `TELEGRAM_BOT_USERNAME` is the bot's username.
   - `TELEGRAM_BOT_TOKEN` is the bot token from BotFather.
   - `TELEGRAM_WEBHOOK_SECRET` is a separate random secret. Generate one with `openssl rand -hex 32`.
3. Apply migrations with `python manage.py migrate`.
4. Register the webhook from the deployed Django environment (rerun registration for existing webhooks to receive button callbacks and channel membership updates) with `python manage.py register_telegram_webhook https://api.easy-english.uz`. Use the public HTTPS origin that routes to the Go gateway.
5. Set `TELEGRAM_MEMBERSHIP_REQUIRED=true` in the deployed Django environment to enable the gate.
6. In the updated Flutter app, confirm that a nonmember sees the join screen and a linked channel member can reach the dashboard.

One Telegram account can link to one Easy English account. The gate applies to the updated Flutter app.

## App Review access

Use a dedicated, non-admin account with a password on the Go gateway. Set `APP_REVIEW_USER_ID` to that account's gateway ID and `APP_REVIEW_ACCESS_UNTIL` to a timezone-qualified ISO 8601 timestamp in Django's environment. Restart Django to load the settings. This account can use the iOS **App Review sign-in** during the configured window without linking Telegram. Add the credentials to the version's App Review Information in App Store Connect. Disable the review account and remove these settings when review access is no longer needed.
