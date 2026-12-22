"""Registers every analysis runner with app.jobs, loading each one on first use.

OSMnx, scikit-learn and GDAL take seconds to import; on a free host's fraction of a CPU, importing them at startup
stretched every cold start by about half a minute. The proxy imports the real module, whose @jobs.register replaces
the proxy, and hands the call on.
"""

from __future__ import annotations

import importlib
from typing import Any

from app import jobs

MODULES = {"detection": "app.services.sar.run", "forecast": "app.services.forecast.predict",
           "risk": "app.services.risk", "lifeline": "app.services.lifeline"}


def _lazy(kind: str, module: str) -> jobs.Runner:
    def proxy(ctx: jobs.JobContext, params: dict[str, Any]) -> jobs.JobOutput:
        importlib.import_module(module)
        real = jobs.RUNNERS[kind]
        if real is proxy:
            raise RuntimeError(f"{module} did not register a {kind!r} runner")
        return real(ctx, params)
    return proxy


for _kind, _module in MODULES.items():
    jobs.RUNNERS.setdefault(_kind, _lazy(_kind, _module))
