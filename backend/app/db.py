from sqlalchemy import create_engine, text


def make_engine(settings):
    return create_engine(settings.database_url, pool_size=5, max_overflow=5,
                         pool_pre_ping=True, connect_args={"connect_timeout": 5})


def rows(connection, query, **params):
    return [dict(row) for row in connection.execute(text(query), params).mappings()]


def one(connection, query, **params):
    result = connection.execute(text(query), params).mappings().first()
    return dict(result) if result is not None else None


def execute(connection, query, **params):
    return connection.execute(text(query), params)
