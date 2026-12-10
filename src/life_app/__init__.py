"""life_app: what an app's server code works with (the app SDK). docs/impl/21-tools-toolkit.md

It never imports life: the same code runs in life's own process (life.tools.toolkit.Ctx) and in an
app's container (life_app.remote.Ctx, which reaches life over its app API). App code imports from here:

    from life_app import AccountMissing, ToolkitError

    base.py      BaseCtx: everything of a run that stays inside it, and the limits of one run
    remote.py    Ctx and Api: the container's reaches to life
    run.py       running one function (execute) and the container's entry (python -m life_app.run)
    http.py      ctx.http
    sources.py   ready-made sources (ctx.sources; life's own code uses them too)
    browser.py   a headless browser (ctx.browser; the assistant's browsing too)
    errors.py    ToolkitError, AccountMissing
"""

from life_app.errors import AccountMissing, ToolkitError

__all__ = ["AccountMissing", "ToolkitError"]
