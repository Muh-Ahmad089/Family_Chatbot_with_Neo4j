"""
neo4j_client.py
----------------------------------------
Single place that owns the Neo4j driver connection.

Every other module (kb_engine.py, seed_neo4j.py) imports `get_session()`
from here instead of talking to the `neo4j` package directly. That way
there is exactly ONE place to change the URI / user / password, and
exactly ONE place that turns raw driver errors into friendly messages.

CONFIGURATION
-------------
Reads three environment variables (with safe local defaults so it
works out-of-the-box against Neo4j Desktop):

    NEO4J_URI       default: bolt://localhost:7687
    NEO4J_USER      default: neo4j
    NEO4J_PASSWORD  default: password   <-- CHANGE THIS to match your DB

You can either export these before running main.py, e.g.:

    export NEO4J_URI=bolt://localhost:7687
    export NEO4J_USER=neo4j
    export NEO4J_PASSWORD=your_real_password
    python main.py

...or just edit the three DEFAULT_* constants below. See
NEO4J_SETUP_GUIDE.md for the full step-by-step walkthrough.
"""

import os
from neo4j import GraphDatabase
from neo4j.exceptions import ServiceUnavailable, AuthError, Neo4jError

DEFAULT_URI = "bolt://127.0.0.1:7687"
DEFAULT_USER = "neo4j"
DEFAULT_PASSWORD = "Ahmad123"

URI = os.environ.get("NEO4J_URI", DEFAULT_URI)
USER = os.environ.get("NEO4J_USER", DEFAULT_USER)
PASSWORD = os.environ.get("NEO4J_PASSWORD", DEFAULT_PASSWORD)

_driver = None


class KBConnectionError(RuntimeError):
    """Raised whenever the chatbot can't reach / authenticate with Neo4j."""
    pass


def get_driver():
    """Lazily create (once) and return the shared driver instance."""
    global _driver
    if _driver is None:
        try:
            _driver = GraphDatabase.driver(URI, auth=(USER, PASSWORD))
            _driver.verify_connectivity()
        except AuthError:
            _driver = None
            raise KBConnectionError(
                f"Could not log in to Neo4j at {URI} with user '{USER}'. "
                f"Check NEO4J_USER / NEO4J_PASSWORD."
            )
        except ServiceUnavailable:
            _driver = None
            raise KBConnectionError(
                f"Could not reach Neo4j at {URI}. Is Neo4j Desktop running "
                f"and is the database started (green dot)?"
            )
    return _driver


def get_session():
    """Return a fresh session on the shared driver. Caller uses `with`."""
    try:
        return get_driver().session()
    except KBConnectionError:
        raise
    except Exception as e:  # anything else the driver throws
        raise KBConnectionError(f"Unexpected Neo4j connection error: {e}")


def run_query(query, **params):
    """
    Convenience helper: open a session, run one query, return list of
    plain dicts (record.data()), close the session. Good enough for a
    chatbot that fires small, cheap queries — no need to hand-manage
    sessions everywhere else in the codebase.
    """
    try:
        with get_session() as session:
            result = session.run(query, **params)
            return [record.data() for record in result]
    except KBConnectionError:
        raise
    except Neo4jError as e:
        raise KBConnectionError(f"Neo4j query failed: {e}")


def close_driver():
    global _driver
    if _driver is not None:
        _driver.close()
        _driver = None