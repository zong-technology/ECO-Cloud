"""Optional LAN HTTPS endpoint. No user login, ticket issuance or arbitrary filesystem operations."""
import asyncio
import json
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
import uvicorn

from .errors import StorageFault


def direct_app(vault):
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)

    @app.post("/api/v1/deskbox/vault/transfer")
    async def transfer(request: Request):
        try:
            if request.headers.get("content-type","").split(";")[0]!="application/json":
                return JSONResponse({},415)
            raw=bytearray()
            async with asyncio.timeout(20):
                async for buf in request.stream():
                    if len(raw)+len(buf)>400000:
                        return JSONResponse({},413)
                    raw.extend(buf)
            payload=json.loads(raw)
            return await asyncio.to_thread(vault.dispatch,None,"transfer",payload)
        except StorageFault as err:
            return JSONResponse({"code":err.code},err.status)
        except (ValueError,RecursionError,TimeoutError,TypeError):
            return JSONResponse({},400)
    return app


async def serve(node, cert, key):
    server=uvicorn.Server(uvicorn.Config(direct_app(node.store.vault),host="0.0.0.0",port=8843,
        ssl_certfile=cert,ssl_keyfile=key,access_log=False,limit_concurrency=12,log_level="warning"))
    if not cert or not key:
        raise ValueError("必须同时指定 NAS 直连证书和私钥")
    task=asyncio.create_task(node.run())
    try:
        await server.serve()
    finally:
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)
