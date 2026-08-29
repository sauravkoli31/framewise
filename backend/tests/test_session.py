from sqlalchemy import text

from framewise.db.session import make_engine, make_session_factory


def test_session_commit_is_visible_to_another_connection(test_schema_url):
    engine = make_engine(test_schema_url)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE session_probe (value integer NOT NULL)"))

    Session = make_session_factory(engine)
    with Session() as session:
        session.execute(text("INSERT INTO session_probe (value) VALUES (17)"))
        session.commit()

    with engine.connect() as connection:
        assert connection.execute(text("SELECT value FROM session_probe")).scalar_one() == 17
