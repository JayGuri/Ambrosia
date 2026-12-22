"""Importing this module registers every analysis runner with app.jobs."""

from app.services import lifeline as _lifeline  # noqa: F401,E402
from app.services import risk as _risk  # noqa: F401,E402
from app.services.forecast import predict as _forecast  # noqa: F401,E402
from app.services.sar import run as _detection  # noqa: F401,E402
