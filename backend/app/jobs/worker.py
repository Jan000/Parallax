import asyncio
import logging
import os

from app.jobs.app import app


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("trafilatura").setLevel(logging.ERROR)
    async with app.open_async():
        # WORKER_QUEUES: kommagetrennt; Standard-Worker ohne „media“ (läuft im eigenen, speicherbegrenzten Container)
        queues = [q for q in os.environ.get("WORKER_QUEUES", "default,llm").split(",") if q]
        concurrency = int(os.environ.get("WORKER_CONCURRENCY", "4"))
        await app.run_worker_async(queues=queues, concurrency=concurrency, install_signal_handlers=True)


if __name__ == "__main__":
    asyncio.run(main())
