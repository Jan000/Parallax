import procrastinate

from app.core.config import get_settings

app = procrastinate.App(
    connector=procrastinate.PsycopgConnector(conninfo=get_settings().raw_dsn),
    import_paths=["app.jobs.tasks"],
)
