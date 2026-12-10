"""The app SDK's http module under its old name: this name *is* life_app.http (sys.modules), so imports and
monkeypatches reach the one module. docs/impl/21-tools-toolkit.md"""

import sys

import life_app.http as _module

sys.modules[__name__] = _module
