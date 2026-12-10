"""What the tools raise. docs/impl/21-tools-toolkit.md"""


class ToolkitError(Exception):
    """A tool could not do what the code asked; the message is shown to the member."""


class AccountMissing(ToolkitError):
    """ctx.account has no values to give: a test run, or the member has not entered them yet."""
