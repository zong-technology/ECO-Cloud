from fastapi import APIRouter
from . import bridge, entities, files, imports, tools, vault

router = APIRouter()
for module in (entities, files, bridge, imports, tools, vault):
    router.include_router(module.router)
