"""The app SDK's errors module under its old name: this name *is* life_app.errors (sys.modules), so imports and
monkeypatches reach the one module. docs/impl/21-tools-toolkit.md"""

import sys

import life_app.errors as _module

sys.modules[__name__] = _module
