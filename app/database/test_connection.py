
from app.database.session import engine
from sqlalchemy import text


def test_database_connection():

    with engine.connect() as connection:

        result = connection.execute(
            text("""
                SELECT
                    current_database(),
                    current_user,
                    version(),
                    current_setting('transaction_read_only')
            """)
        )

        database, user, version, read_only = result.fetchone()

        print("Database:", database)
        print("User:", user)
        print("PostgreSQL:", version)
        print("Read only:", read_only)


if __name__ == "__main__":
    test_database_connection()
