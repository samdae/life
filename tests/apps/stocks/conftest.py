"""For the 주식칼럼 tests: the app's actions are registered when this folder is collected.

The tests reach them by key (stocks.trend, stocks.trend_delete), through the routes and through
actions.run. They are registered when life.apps.stocks.actions is first imported, which normally
happens when a test makes the web app. A test elsewhere that swaps the registry for a scratch one and
then makes the app first would keep them for itself, so they are imported here, before any test runs.
"""

from life.apps.stocks import actions  # noqa: F401 - registers the actions
