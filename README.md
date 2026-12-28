# FrankieBotKit

FrankieBotKit is a Python framework for Telegram bots that need to remember a conversation and run work later. It builds on python-telegram-bot and stores chat flows, interactive cards and scheduled jobs in an async SQLAlchemy database.

**Preview 0.1.0a1** · Python 3.11+ · [Framework guide](USAGE.md) · [MIT License](LICENSE)

**Upgrading an existing bot?** Back up your database and [migrate both flow tables](USAGE.md#upgrading-existing-flow-tables) before starting the preview. New databases get the required columns automatically when you create the schema.

## Try it locally

From the repository root, create a virtual environment and install the framework with the SQLite driver. The following commands use a POSIX shell.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install '.[test]'
python examples/smoke.py
```

The offline check sends `/remind` to a simulated chat, saves the conversation in temporary SQLite, and advances the clock by a minute. It checks that the reminder arrives exactly once and prints `Offline reminder smoke passed.` You can run it without a bot token.

### Run the reminder bot in Telegram

Set `TELEGRAM_BOT_TOKEN` in your environment to a development bot's token. Run the example from the repository root with the same virtual environment:

```sh
python examples/reminders.py
```

In a private chat, send **/remind**, then reply with **Bring the notes**. The bot confirms the reminder and sends the text back about a minute later. Stop polling with Ctrl+C.

The [example](examples/reminders.py) stores its flow and job in `reminders.sqlite3` in the working directory. To try a restart, stop the bot after confirmation, then restart it with the same database. An overdue reminder runs on the next poll. Set `DATABASE_URL` to choose another disposable database with an async SQLAlchemy driver.

## Use it in another bot

If you keep FrankieBotKit as a Git submodule, pin the submodule to the revision you tested. From the parent project, run `python -m pip install ./frankiebotkit` with the path to your checkout. Install the async driver for your database, such as `aiosqlite` for SQLite or `asyncpg` for PostgreSQL.

Import the modules defining your commands, flows and jobs before you start polling. Those imports register the handlers that the framework uses to reload saved state. See [application setup](USAGE.md#quick-start-ptb) and [job scheduling](USAGE.md#jobs-and-scheduling).

## Run the tests

With the test dependencies installed, run the following command at the repository root. Tests use disposable databases and simulated Telegram calls. The [upgrade test](tests/test_upgrade.py) uses a copy of a populated SQLite database and checks that the overdue reminder runs once across a restart.

```sh
python -m unittest discover -s tests -q
```

## Project history

FrankieBotKit began as a personal Telegram bot experiment in July 2022.
The early commits trace its evolution from simple user registration and
text reminders to persistent flows and scheduled jobs.

The Git history contains selected development milestones reconstructed from
the original private repository. Private configuration, credentials and
application-specific code have been omitted. Commit dates follow the original
milestones, and the reconstructed commits have new identities.
