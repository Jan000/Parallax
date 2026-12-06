import asyncio
import logging

from app.jobs.app import app


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("trafilatura").setLevel(logging.ERROR)
    async with app.open_async():
        await app.run_worker_async(concurrency=4, install_signal_handlers=True)


if __name__ == "__main__":
    asyncio.run(main())
