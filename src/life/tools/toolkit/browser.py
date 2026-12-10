"""The app SDK's browser module under its old name: this name *is* life_app.browser (sys.modules), so imports and
monkeypatches reach the one module. docs/impl/21-tools-toolkit.md"""

import sys

import life_app.browser as _module

sys.modules[__name__] = _module
