"""life.tools.toolkit: what an app's server code works with. docs/impl/21-tools-toolkit.md
(the design: docs/APP_CONTAINER.md 4; the guide the code model reads: toolkit.md).

An app's code (`<life home>/apps/<id>/app.py`, written by the build agent) gets a `Ctx`:

    def check(ctx):                 # a job (spec "jobs")
        r = ctx.http.get("https://example.com/list")
        rows = ctx.select(r.text, "li.item")
        for row in ctx.diff("items", rows, key="text"):
            ctx.store("found", {"title": row["text"]}, key=("title",))
            ctx.notify("새 항목이 있어요", row["text"])

    def check_now(ctx, args):       # an action (spec "actions"), called by the screen: life.call()
        check(ctx)
        return {"found": len(ctx.records("found"))}

The code runs in its own process (life.tools.toolkit.run), started for each call with a time limit, in
the app's folder. Records go through the spec like every other write (life.tools.appkit.store). In a test
run (while the app is built) records live in memory, starting from the seed, and notifications
are collected, not sent.

    ctx.py       Ctx, and the limits of one run
    http.py      ctx.http
    records.py   the code's records: the database, or memory in a test run
    sources.py   ready-made sources (ctx.sources; life's own code uses them too)
    errors.py    ToolkitError, AccountMissing
    run.py       the process of one call: python -m life.tools.toolkit.run <request.json>

The names below are the ones to import from here. A test that replaces one replaces it in the module
that holds it (ctx.DIFF_KEEP, http.HOST_GAP_SECONDS), not on this package.
"""

from life.tools.toolkit.ctx import DIFF_KEEP, EXTRACT_CHARS, MAX_AI_CALLS, MAX_NOTIFICATIONS, Ctx
from life.tools.toolkit.errors import AccountMissing, ToolkitError
from life.tools.toolkit.http import HOST_GAP_SECONDS, HTTP_TIMEOUT, RETRIES, UA, Http

__all__ = [
    "AccountMissing", "Ctx", "DIFF_KEEP", "EXTRACT_CHARS", "HOST_GAP_SECONDS", "HTTP_TIMEOUT", "Http",
    "MAX_AI_CALLS", "MAX_NOTIFICATIONS", "RETRIES", "ToolkitError", "UA",
]
