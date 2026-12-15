import sys

if "--check" in sys.argv[1:]:  # the readiness report in the console (dronedesk/selfcheck.py): no window, no models
    from .selfcheck import cli

    sys.exit(cli())

from .app import main

sys.exit(main())
