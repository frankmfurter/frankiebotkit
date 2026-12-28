# FrankieBotKit Framework Usage

This repo provides a small framework on top of python-telegram-bot (PTB) for routing updates, managing stateful flows, and running scheduled jobs. This guide explains how to wire it up and extend it.

## Quick start (PTB)

Start with the [runnable reminder bot](README.md#try-it-locally) for setup and an offline check. The following wiring shows how to embed the controller in a bot with its own session factory:

```py
import os

from telegram import Bot

from frankiebotkit import AppHooks, Controller, build_ptb_app

# Replace with your async SQLAlchemy session factory.
async def db_session_factory():
    return async_session()  # must support commit/rollback/flush/close

token = os.environ["TELEGRAM_BOT_TOKEN"]

# PTB initializes and shuts down the same bot used by the gateway.
bot = Bot(token)
hooks = AppHooks(bot=bot)
controller = Controller(hooks, db_session_factory)

# Ensure your flows/handlers/jobs modules are imported so registries are populated.
import mybot.flows  # registers ChatFlow/CardFlow subclasses
import mybot.commands  # registers @command_handler handlers
import mybot.jobs  # registers JobHandler subclasses

app = build_ptb_app(token, controller)
app.run_polling()
```

Notes:
- `build_ptb_app` installs a `TypeHandler(Update, forward)` to send every update to `Controller.handle_update`.
- `build_ptb_app` reuses the PTB bot in `AppHooks` when its token matches. With a custom gateway and no PTB bot, it builds the polling bot from the token.
- The default gateway requires the polling token to match the gateway bot's token. A mismatch raises `ValueError` during application construction.
- PTB starts the job runner in `post_init` and stops it in `post_stop` before closing the bot. If startup fails after initialization, `post_shutdown` stops the runner. The built-in runner finishes the current job and skips remaining jobs in the batch when asked to stop.
- If you already have an `Application` instance and want to reuse its `bot`, add the `TypeHandler(Update, forward)` yourself and pass that bot into `AppHooks`.

## Logging

The framework uses standard library logging. To enable framework logs quickly:

```py
import logging

from frankiebotkit import configure_logging

configure_logging(logging.INFO)
```

If your app already configures root logging, call with `propagate=True` to avoid duplicate handlers:

```py
configure_logging(logging.INFO, propagate=True)
```

## Core concepts

### Controller and scope

- `Controller` orchestrates update handling and job execution. It:
  - opens a `Scope` for every update,
  - upserts `BotUser` data when `scope.uow.users` exists,
  - routes the update and executes a handler,
  - commits or rolls back the Unit of Work.
- `Scope` (see `controller/scope.py`) bundles:
  - `db`: async session
  - `uow`: `UnitOfWork` with repositories
  - `services`: service instances from `services.registry`
  - `tg`: Telegram gateway (PTB by default)
  - `flows`: `FlowManager`

`Controller` can be customized by passing `scope_factory`, `router`, or `job_runner` if you want to replace defaults.

### Routing behavior

The default router (`controller/router.py`) dispatches by update type:
- callback query -> `FlowCallbackHandler`
- message starting with `/` -> `CommandHandler`
- user messages with an active chat flow -> `FlowMessageHandler`, including photos, documents, and other supported attachments
- text messages without an active flow -> `default_message_handler_factory` from `AppHooks` (defaults to `NoopDefaultMessageHandler`)
- unsupported updates and service messages are ignored

## Commands

Command handlers are registered with a decorator:

```py
from frankiebotkit import command_handler

@command_handler("start")
class StartCommand:
    async def handle_command(self, scope, update, args):
        await scope.tg.send_message(update.message.chat_id, {"text": "Hello!"})
```

Commands prefer a no-argument constructor and can also accept `scope`. The
framework checks the signature before construction and calls the constructor once.
Command names are case-insensitive. `/START` and `/START@MyBot` resolve to
`start` when addressed to the current bot. Commands addressed to another bot are
ignored. Registering different handlers under the same name raises `RuntimeError`.

## Flows

Flows are stateful handlers with a persistent context stored in the DB. There are two kinds:

- `ChatFlow`: anchored to a chat, driven by user messages and callbacks. The message passed to `handle_message` is the original PTB message, so handlers can inspect its attachments and caption.
- `CardFlow`: anchored to a specific message (inline card style).

Both are subclasses of `BaseFlow` and are registered automatically on subclass definition.

Flow contexts and typed job payloads are Pydantic models. The framework accepts
their validation aliases and stores JSON using field names. Existing records
using field names can be loaded even when a model defines aliases.

### ChatFlow example

```py
from pydantic import BaseModel

from frankiebotkit import ChatFlow, MessageView

class SignupContext(BaseModel):
    step: str = "start"

class SignupFlow(ChatFlow[SignupContext]):
    flow_type = "signup"
    context_model = SignupContext

    async def handle_message(self, message):
        if self.context.step == "start":
            self.context.step = "confirm"
        else:
            await self.clear()

    async def handle_callback(self, data, *args):
        if data == "confirm":
            await self.clear()

    async def get_menu(self):
        return MessageView(
            text="Confirm?",
            buttons=[[("Yes", "confirm")]],
        )
```

Starting a chat flow from a command:

```py
flow = await scope.flows.start_chat_flow(
    chat_id=update.message.chat_id,
    flow_type=SignupFlow,
)

# start_chat_flow renders the initial menu and stores its message id.
```

Starting a new chat flow calls `teardown()` on the previous active flow. Override it for cleanup; the default deletes the menu message.

### CardFlow example

Card flows send a menu message immediately via `FlowManager.send_card`:

```py
from frankiebotkit import CardFlow, MessageView

class InfoCard(CardFlow[SignupContext]):
    flow_type = "info"
    context_model = SignupContext

    async def handle_callback(self, data, *args):
        if data == "close":
            await self.destroy()

    async def get_menu(self):
        return MessageView(
            text="Info card",
            buttons=[[("Close", "close")]],
        )

await scope.flows.send_card(chat_id, InfoCard)
```

### Flow result controls

Flows can control rendering using `FlowResult`:

- `await flow.clear()` / `await flow.destroy()` -> stop and delete flow
- `await flow.replace(NewFlow)` -> swap flow type
- `flow.set_callback_answer(text, show_alert=True)` -> answer callback
- `flow.result.skip_render = True` -> skip editing the menu message

When `skip_render` is false, the handlers call `flow.get_menu()` and update the menu message. Returning `None` removes the previous menu. Set `skip_render` to preserve the existing menu and its callbacks while saving the flow's state and context.

## MessageView and callbacks

`MessageView` in `tg/view.py` is a helper to build PTB payloads:

```py
view = MessageView(
    text="Pick one",
    buttons=[[("A", "choose", "a"), ("B", "choose", "b")]],
)
```

Generated flow buttons include an identity for the rendered menu:

```
flow_kind|flow_id~render_id|callback|arg1|arg2...
```

The framework stores the render identity with the flow and rejects callbacks from older renders, including when a flow ID is reused. Existing menus without a render identity remain usable until refreshed. The flow handlers parse callback data via `parse_callback_data`. The `buttons` helper only works when the framework has a `flow_kind` and `flow_id` (which it provides automatically in flow rendering). If you call `scope.tg.send_message` directly with a `MessageView` that includes `buttons`, either:
- call `view.to_payload(flow_kind, flow_id)` yourself, or
- set `reply_markup` manually.

Generated buttons reserve `|` as a separator. A callback name or argument
containing it raises `ValueError` when you build the menu. Generated callback data must fit Telegram's 64-byte UTF-8 limit, including the render identity. Use a short record
ID for arbitrary text and load the value in your handler. Raw `reply_markup`
is passed through unchanged. Use generated tuple buttons for flow callbacks
that need the current render identity. Other custom callback data can be
handled by your own callback handler.

If Telegram reports that a callback query is too old to answer, the framework
continues saving the handler's result. Other Telegram errors still propagate.

To edit a photo caption without replacing the photo, pass a payload with a
`caption` key to `scope.tg.edit_message`, for example
`{"caption": "Updated", "parse_mode": "HTML", "reply_markup": markup}`.
`MessageView(extra={"caption": "Updated"})` also supports caption edits.
An empty caption string clears the caption. Caption edit errors propagate when
Telegram cannot apply the edit.

Send-only options such as `protect_content` and `disable_notification` may
be supplied in `MessageView.extra`. The gateway retains them when it sends a
replacement and omits them from Telegram edit calls.

## Services

Services are registered globally and injected into `scope.services`:

```py
from frankiebotkit import service

@service("billing")
class BillingService:
    def __init__(self, uow):
        self._uow = uow
```

In handlers or flows, use `scope.services.billing`.

Services and repositories receive their unit of work or session when their
constructor accepts it. A no-argument constructor also works. Exceptions raised
inside a constructor propagate immediately.

Choose names that do not conflict with framework attributes. Repository names
such as `session`, `commit`, `rollback`, and `flush`, and the service name
`_uow`, are rejected at registration.

## Repositories

Repositories are registered globally and injected into `scope.uow`:

```py
from frankiebotkit import repo

@repo("widgets")
class WidgetRepository:
    def __init__(self, session):
        self._session = session
```

Use them via `scope.uow.widgets`. Custom repos are registered on import, just like services.

## Jobs and scheduling

Scheduled jobs live in the `scheduled_jobs` table and are executed by `JobRunner` (started by `Controller`).

### Define a job handler

```py
from pydantic import BaseModel
from frankiebotkit import JobHandler

class ReminderPayload(BaseModel):
    chat_id: int
    text: str

class ReminderJob(JobHandler[ReminderPayload]):
    job_type = "reminder"
    payload_model = ReminderPayload

    async def handle(self):
        await self.scope.tg.send_message(self.payload.chat_id, {"text": self.payload.text})
```

`JobHandler` subclasses register themselves via `job_type` (and optional `job_type_prefix`).

### Choosing a schedule

Use the same `Schedule` API for three kinds of timing rules.

```py
from datetime import datetime, timedelta, timezone
from frankiebotkit import Schedule, EveryWeek, Weekdays, Hour, Minute

once = Schedule.once(datetime(2026, 1, 5, 10, tzinfo=timezone.utc))
interval = Schedule.interval(timedelta(minutes=90), start=datetime(2026, 1, 5, 10, tzinfo=timezone.utc))
calendar = Schedule.calendar(
    [EveryWeek(1), Weekdays(1, 5), Hour(9), Minute(0)],
    start=datetime(2026, 1, 1),
)
```

- **One-time** reminders have a single target. An aware datetime keeps its instant, including the UTC offset. A naive datetime uses the job's local time zone.
- **Intervals** start at the supplied first run and advance by elapsed time. The runner skips missed intervals after execution and keeps the original anchor. Use an aware start for an absolute anchor.
- **Calendar** rules follow the job's local clock. The example runs on Mondays and Fridays at 09:00. `Weekdays` uses ISO numbering from Monday (1) to Sunday (7). Calendar components still support nested rules such as `EveryMonth(1), Day(31)`, which skip months without that date.

Use `schedule.kind` to distinguish `ScheduleKind.ONCE`, `INTERVAL`, and `CALENDAR`. For previews, `next_at_or_after(when)` includes an exact match and `next_after(when)` advances past it. The original `get_next_datetime(when)` remains inclusive. Use a query datetime in the job's zone for calendar previews.

### Parsing Russian reminders

```py
from datetime import datetime
from frankiebotkit import parse_schedule_result

result = parse_schedule_result(
    "Позвонить Маме в 10:00",
    now=datetime(2026, 1, 5, 9, 55),
    timezone="Europe/Moscow",
)
# result.matched_text == "в 10:00"
# result.remaining_text == "Позвонить Маме"
# result.schedule is a one-time reminder for January 5 at 10:00 Moscow time.
```

`now` defaults to the current time. A bare time means the next strictly future occurrence, once. A single weekday also means one occurrence. Repetition requires a cue such as `каждый` or `по`.

| Input | Interpretation |
| --- | --- |
| `в пн в 09:00` | Once on the next Monday at 09:00 |
| `через час 30 минут` | Once in 90 minutes |
| `каждые 90 минут` | First run in 90 minutes, then every 90 elapsed minutes |
| `каждые 2 часа 15 минут` | First run in 135 minutes, then every 135 elapsed minutes |
| `каждый день в 09:00` | Daily at 09:00 local time |
| `каждый понедельник и пятницу в 09:00` | Mondays and Fridays at 09:00 local time |

A daily or weekly repeat with a clock follows the local calendar. The parser currently requests clarification for combinations such as `каждый день в мае в 09:00`. A compound duration such as `каждые 2 часа 15 минут` has one repetition cue and advances by elapsed time. Use `начиная с` to specify the first eligible date and, when needed, its local time, as in `каждый день в 09:00 начиная с 15 мая 2028`.

Check `result.ambiguities` before saving. For example, `в 10:00 или в 12:00` gives a reason to ask for clarification and no schedule. Plain text such as `купить чай` returns no schedule and stays in `remaining_text`. The shortcut `parse_schedule(text)` returns only a `Schedule` or `None`.

### Scheduling a job

```py
from frankiebotkit.db.models import ScheduledJob

job = ScheduledJob(
    handler=ReminderJob.full_job_type(),
    schedule=calendar.to_string(),
    timezone="Europe/Moscow",
    payload={"chat_id": 123, "text": "Monday and Friday ping"},
)
scope.uow.jobs.add_job(job)
```

Set `BOT_TIMEZONE` for the default zone. Use the same zone for parsing and the job's `timezone` field. The runner stores `run_at` in UTC.

- `add_job` computes the first run at enqueue time unless you set `run_at` explicitly. It converts aware values to UTC and treats naive values as UTC. Check any older SQLite rows written with explicit offsets against their original inputs, since SQLite discarded the offset.
- `add_job` and `JobHandler.set_schedule()` validate schedule strings immediately. The built-in runner checks stored schedules before calling the handler, including jobs with an explicit due time. A late poll executes a stored due occurrence once and advances from completion. Failures follow the standard retry policy. Make external actions safe to repeat if the handler can fail after performing them.
- An overdue one-time job runs on pickup even when `run_at` is missing. Success deletes it. For old recurring rows with no `run_at`, the runner searches from the poll time.
- During a clock rollback the runner chooses the first eligible instant for a repeated wall time. During a spring gap a missing wall time moves forward by the size of the gap.
- `Schedule.schedule_from_string(value)` reads existing `origin#component=value;...` rows. Old recurring rules retain their calendar semantics, including legacy daily rules originally parsed from bare times. New one-time and interval strings use the `v2:once:` and `v2:interval:` prefixes. No database migration is required. Upgrade all workers before writing new formats.

### Concurrent runners

On databases supporting row locks, workers claim due jobs with
`FOR UPDATE SKIP LOCKED`. SQLite takes a database-wide writer lock before
checking a job and holds it through execution and rescheduling. Other writers
may wait for the configured SQLite busy timeout. Keep SQLite handlers short,
especially when the bot and the runner share a database. The built-in runner
also skips competing polls on a shared in-memory SQLite connection.

## Database schema

The framework expects these tables (`db/models.py`):
- `chat_flows` and `card_flows` for flow state
- `scheduled_jobs` for background jobs
- `bot_users` and `bot_user_aliases` for user upserts and aliases

Create the tables from the current metadata for a new database. For an existing installation, stop all writers before upgrading the flow tables. SQLAlchemy's `create_all()` leaves existing tables as they are.

### Upgrading existing flow tables

Back up the database and rehearse the upgrade on a copy. Stop all writers, including separate job runners. Apply the block for your database once if both flow tables still lack `revision`. Skip this step on fresh databases created from the preview models. Each stored flow needs a distinct, non-null revision.

**SQLite**

```sql
BEGIN;
ALTER TABLE chat_flows ADD COLUMN revision VARCHAR(32) NOT NULL DEFAULT 'legacy';
ALTER TABLE card_flows ADD COLUMN revision VARCHAR(32) NOT NULL DEFAULT 'legacy';
UPDATE chat_flows SET revision = lower(hex(randomblob(16)));
UPDATE card_flows SET revision = lower(hex(randomblob(16)));
COMMIT;
```

**PostgreSQL 16**

```sql
BEGIN;
ALTER TABLE chat_flows ADD COLUMN revision VARCHAR(32);
ALTER TABLE card_flows ADD COLUMN revision VARCHAR(32);
UPDATE chat_flows SET revision = replace(gen_random_uuid()::text, '-', '');
UPDATE card_flows SET revision = replace(gen_random_uuid()::text, '-', '');
ALTER TABLE chat_flows ALTER COLUMN revision SET NOT NULL;
ALTER TABLE card_flows ALTER COLUMN revision SET NOT NULL;
COMMIT;
```

Before restarting, compare the row counts with the backup and check that each table has as many distinct revisions as rows. Start the updated bot and workers together. Open a saved menu, change its state, restart the bot, and confirm the new state persists. Check that a due one-time job completes once across the restart. If the upgrade fails, stop the writers and restore the backup with the previous code.

Each saved flow gets a new revision. If another scope has already saved, deleted, or replaced the flow, a stale save raises `sqlalchemy.orm.exc.StaleDataError`. Roll back that scope and reload the current flow before deciding whether the action still applies. Telegram messages sent before a conflict cannot be rolled back.

## Common gotchas

- Registries (`FlowRegistry`, `JobRegistry`, `commandregistry`, `service_registry`, `repo_registry`) are populated on import. Import your modules at startup.
- Chat flows send their initial menu message in `start_chat_flow`; updates may replace the message when the view type changes.
- `MessageView.buttons` requires a `flow_kind` and `flow_id` unless you supply a custom `reply_markup`.
