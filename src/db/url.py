def normalize_database_url(database_url: str) -> str:
    """Select the installed driver for the URL forms hosting providers give out."""
    for prefix in ("postgresql://", "postgres://"):
        if database_url.startswith(prefix):
            return "postgresql+psycopg://" + database_url.removeprefix(prefix)
    return database_url
