from fastapi import APIRouter
from . import bridge, entities, files, imports, tools

router = APIRouter()
for module in (entities, files, bridge, imports, tools):
    router.include_router(module.router)
