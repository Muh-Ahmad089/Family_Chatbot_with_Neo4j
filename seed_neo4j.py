"""
seed_neo4j.py
----------------------------------------
Run this ONCE (or as many times as you want -- it's idempotent, uses
MERGE) to load a starter family of 25 Pakistani-named people into
Neo4j, spread across 3 generations, with enough parent/spouse links
that every derived relation in kb_engine.py (father, mother, sibling,
grandparent, uncle, aunt, cousin, nephew, niece, ancestor, descendant,
generation, oldest/youngest, ...) has real data to answer from.

Usage:
    python seed_neo4j.py

Safe to re-run: MERGE means existing nodes/edges are matched, not
duplicated. If you want a totally clean slate first, run this in the
Neo4j Browser:
    MATCH (n:Person) DETACH DELETE n
"""

from neo4j_client import run_query, KBConnectionError
from derive_relationships import rebuild_derived_relationships

# (id, display_name, gender, dob DD-MM-YYYY, age)
PEOPLE = [
    # ---- Generation 1 (grandparents) ----
    ("hassan",  "Hassan",  "M", "12-03-1958", 68),
    ("fatima",  "Fatima",  "F", "05-07-1960", 65),
    ("imran",   "Imran",   "M", "20-01-1956", 70),
    ("ayesha",  "Ayesha",  "F", "14-09-1959", 66),

    # ---- Generation 2 (children of gen 1 + spouses marrying in) ----
    ("ahmad",   "Ahmad",   "M", "02-05-1985", 41),
    ("bilal",   "Bilal",   "M", "18-11-1987", 38),
    ("sana",    "Sana",    "F", "09-02-1989", 37),
    ("usman",   "Usman",   "M", "23-06-1984", 42),
    ("hira",    "Hira",    "F", "30-08-1990", 35),
    ("sadia",   "Sadia",   "F", "11-12-1991", 34),   # unmarried sibling

    ("maham",   "Maham",   "F", "17-04-1987", 39),   # married ahmad
    ("laiba",   "Laiba",   "F", "25-10-1989", 36),   # married bilal
    ("junaid",  "Junaid",  "M", "03-01-1986", 40),   # married sana
    ("amna",    "Amna",    "F", "19-07-1988", 38),   # married usman
    ("farhan",  "Farhan",  "M", "08-09-1987", 38),   # married hira

    # ---- Generation 3 (grandchildren) ----
    ("ali",      "Ali",      "M", "15-02-2010", 16),  # ahmad + maham
    ("maryam",   "Maryam",   "F", "21-06-2012", 14),
    ("hamza",    "Hamza",    "M", "09-09-2011", 14),  # bilal + laiba
    ("zainab",   "Zainab",   "F", "03-03-2014", 12),
    ("saad",     "Saad",     "M", "27-05-2013", 13),  # sana + junaid
    ("iqra",     "Iqra",     "F", "12-12-2015", 10),
    ("abdullah", "Abdullah", "M", "06-04-2012", 14),  # usman + amna
    ("eman",     "Eman",     "F", "30-08-2016", 9),
    ("ibrahim",  "Ibrahim",  "M", "14-01-2015", 11),  # hira + farhan
    ("zoya",     "Zoya",     "F", "22-10-2017", 8),
]

# (parent_id, child_id)
PARENTS = [
    # Hassan & Fatima's children
    ("hassan", "ahmad"), ("fatima", "ahmad"),
    ("hassan", "bilal"), ("fatima", "bilal"),
    ("hassan", "sana"),  ("fatima", "sana"),
    ("hassan", "sadia"), ("fatima", "sadia"),

    # Imran & Ayesha's children
    ("imran", "usman"), ("ayesha", "usman"),
    ("imran", "hira"),  ("ayesha", "hira"),

    # Generation 3
    ("ahmad", "ali"),      ("maham", "ali"),
    ("ahmad", "maryam"),   ("maham", "maryam"),

    ("bilal", "hamza"),    ("laiba", "hamza"),
    ("bilal", "zainab"),   ("laiba", "zainab"),

    ("sana", "saad"),      ("junaid", "saad"),
    ("sana", "iqra"),      ("junaid", "iqra"),

    ("usman", "abdullah"), ("amna", "abdullah"),
    ("usman", "eman"),     ("amna", "eman"),

    ("hira", "ibrahim"),   ("farhan", "ibrahim"),
    ("hira", "zoya"),      ("farhan", "zoya"),
]

# (a, b) -- one SPOUSE_OF edge per couple, Cypher matches it either direction
SPOUSES = [
    ("hassan", "fatima"),
    ("imran", "ayesha"),
    ("ahmad", "maham"),
    ("bilal", "laiba"),
    ("sana", "junaid"),
    ("usman", "amna"),
    ("hira", "farhan"),
]


def seed():
    print("Seeding Neo4j with 25 people ...")

    # one uniqueness constraint so MERGE-by-id is fast and safe
    run_query(
        "CREATE CONSTRAINT person_id_unique IF NOT EXISTS "
        "FOR (p:Person) REQUIRE p.id IS UNIQUE"
    )

    for pid, name, gender, dob, age in PEOPLE:
        run_query(
            "MERGE (p:Person {id:$id}) "
            "SET p.name=$name, p.gender=$gender, p.dob=$dob, p.age=$age",
            id=pid, name=name, gender=gender, dob=dob, age=age,
        )

    for parent_id, child_id in PARENTS:
        run_query(
            "MATCH (p:Person {id:$p}), (c:Person {id:$c}) "
            "MERGE (p)-[:PARENT_OF]->(c)",
            p=parent_id, c=child_id,
        )

    for a, b in SPOUSES:
        run_query(
            "MATCH (a:Person {id:$a}), (b:Person {id:$b}) "
            "MERGE (a)-[:SPOUSE_OF]->(b)",
            a=a, b=b,
        )

    count = run_query("MATCH (p:Person) RETURN count(p) AS n")[0]["n"]
    print(f"Done. {count} Person nodes now in the database.")

    print("Deriving father/mother/uncle/aunt/cousin/... relationship types ...")
    rebuild_derived_relationships()
    print("Done. Open Neo4j Browser and run:")
    print("  MATCH (p:Person) OPTIONAL MATCH (p)-[r]-(q) RETURN p,r,q")
    print("to see every relationship type, colour-coded.")


if __name__ == "__main__":
    try:
        seed()
    except KBConnectionError as e:
        print(f"Could not seed Neo4j: {e}")