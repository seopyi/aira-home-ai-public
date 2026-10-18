"""Mobile views of connected sites, independent of upstream dashboard schemas."""
from fastapi import APIRouter

from aria_core.integrations.my_website import site_snapshot

router = APIRouter(prefix="/sites", tags=["connected-sites"])


@router.get("")
def connected_sites() -> dict:
    return {"sites": [site_snapshot()]}
