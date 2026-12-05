"""``python -m convergelab``: same as the ``convergelab`` command."""
import sys

from .cli.main import main

sys.exit(main())
