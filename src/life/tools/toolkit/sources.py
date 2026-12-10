"""The app SDK's sources module under its old name: this name *is* life_app.sources (sys.modules), so imports and
monkeypatches reach the one module. docs/impl/21-tools-toolkit.md"""

import sys

import life_app.sources as _module

sys.modules[__name__] = _module
