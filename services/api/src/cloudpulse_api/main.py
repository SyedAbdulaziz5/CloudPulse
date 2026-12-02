"""FastAPI application entrypoint.

Phase 0 exposes only a liveness probe. Configuration, persistence, readiness
checks and the domain endpoints arrive in Phase 1.
"""

from fastapi import FastAPI

import cloudpulse_core

app = FastAPI(
    title="CloudPulse API",
    version=cloudpulse_core.__version__,
    description="AI-powered cloud operations, incident investigation and FinOps platform.",
)


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    """Liveness probe: the process is up and serving requests."""
    return {"status": "ok", "version": cloudpulse_core.__version__}
