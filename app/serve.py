"""Run the loopback-published listeners in one worker, sharing the test registries."""

import asyncio

import uvicorn

from .keys import tls


async def main():
    crt, key = tls()

    def server(module, port, **kw):
        return uvicorn.Server(
            uvicorn.Config(module, host="0.0.0.0", port=port, access_log=False, **kw)
        )

    ui = server("app.web:app", 3000)
    admin = server("app.control:app", 4443, ssl_certfile=crt, ssl_keyfile=key)
    reverse = server("app.apigee_api:forward", 8888)
    tasks = [asyncio.create_task(s.serve()) for s in (admin, ui, reverse)]
    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    ui.should_exit = admin.should_exit = reverse.should_exit = True
    await asyncio.gather(*tasks)


if __name__ == "__main__":
    asyncio.run(main())
