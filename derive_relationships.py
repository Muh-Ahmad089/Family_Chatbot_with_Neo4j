"""
derive_relationships.py
----------------------------------------
family_kb.pl (Unit 1/2, Prolog) defined ~30 relation rules on top of
just `parent/2` and `spouse/2` facts: father, mother, child, son,
daughter, sibling, brother, sister, grandparent, grandfather,
grandmother, grandchild, grandson, granddaughter, uncle, aunt, cousin,
nephew, niece, husband, wife, father_in_law, mother_in_law, ancestor,
descendant, older_than, younger_than, same_age ...

kb_engine.py answers all of these live with Cypher traversals over
just PARENT_OF / SPOUSE_OF -- that's enough for the chatbot to talk.

BUT you asked to actually see all these relation *types* as real,
separate, colour-coded edges in the Neo4j graph (like the Prolog file
had them as separate rules) -- not just two generic edge types. This
script computes every one of them from the base facts and MERGEs them
in as real relationships, e.g. :FATHER_OF, :UNCLE_OF, :COUSIN_OF ...

WHEN THIS RUNS
--------------
- Automatically, at the end of seed_neo4j.py.
- Automatically, every time the chatbot itself changes the family data
  (kb_engine.py calls rebuild_derived_relationships() after
  add_parent / set_spouse / append_person / delete_person / set_gender
  / set_dob), so the derived edges never go stale from chatbot use.
- Manually, any time YOU edit the graph directly in Neo4j Browser
  (add/delete a person, add a parent/spouse edge by hand) and want the
  ~30 derived relationship types refreshed to match:
      python derive_relationships.py

HOW IT WORKS
------------
1. Delete every relationship that ISN'T one of the two base/source
   types (PARENT_OF, SPOUSE_OF) -- i.e. wipe only the *derived* edges.
2. Recompute all derived edges fresh from the current PARENT_OF /
   SPOUSE_OF / gender / age facts using MERGE (so re-running is safe
   and idempotent).

Base/source-of-truth types (never touched by this script):
    PARENT_OF, SPOUSE_OF

Derived types this script (re)builds:
    FATHER_OF, MOTHER_OF, CHILD_OF, SON_OF, DAUGHTER_OF,
    SIBLING_OF, BROTHER_OF, SISTER_OF,
    GRANDPARENT_OF, GRANDFATHER_OF, GRANDMOTHER_OF,
    GRANDCHILD_OF, GRANDSON_OF, GRANDDAUGHTER_OF,
    UNCLE_OF, AUNT_OF, COUSIN_OF, NEPHEW_OF, NIECE_OF,
    HUSBAND_OF, WIFE_OF, FATHER_IN_LAW_OF, MOTHER_IN_LAW_OF,
    ANCESTOR_OF, DESCENDANT_OF,
    OLDER_THAN, YOUNGER_THAN, SAME_AGE_AS
"""

from neo4j_client import run_query, KBConnectionError

BASE_TYPES = ["PARENT_OF", "SPOUSE_OF"]

# Each entry: (relationship_type, cypher_that_MATCHes + MERGEs it)
DERIVED_QUERIES = [
    ("FATHER_OF",
     "MATCH (p:Person)-[:PARENT_OF]->(c:Person) WHERE p.gender='M' "
     "MERGE (p)-[:FATHER_OF]->(c)"),

    ("MOTHER_OF",
     "MATCH (p:Person)-[:PARENT_OF]->(c:Person) WHERE p.gender='F' "
     "MERGE (p)-[:MOTHER_OF]->(c)"),

    ("CHILD_OF",
     "MATCH (p:Person)-[:PARENT_OF]->(c:Person) "
     "MERGE (c)-[:CHILD_OF]->(p)"),

    ("SON_OF",
     "MATCH (p:Person)-[:PARENT_OF]->(c:Person) WHERE c.gender='M' "
     "MERGE (c)-[:SON_OF]->(p)"),

    ("DAUGHTER_OF",
     "MATCH (p:Person)-[:PARENT_OF]->(c:Person) WHERE c.gender='F' "
     "MERGE (c)-[:DAUGHTER_OF]->(p)"),

    ("SIBLING_OF",
     "MATCH (a:Person)<-[:PARENT_OF]-(par:Person)-[:PARENT_OF]->(b:Person) "
     "WHERE a <> b MERGE (a)-[:SIBLING_OF]->(b)"),

    ("BROTHER_OF",
     "MATCH (a:Person)<-[:PARENT_OF]-(par:Person)-[:PARENT_OF]->(b:Person) "
     "WHERE a <> b AND a.gender='M' MERGE (a)-[:BROTHER_OF]->(b)"),

    ("SISTER_OF",
     "MATCH (a:Person)<-[:PARENT_OF]-(par:Person)-[:PARENT_OF]->(b:Person) "
     "WHERE a <> b AND a.gender='F' MERGE (a)-[:SISTER_OF]->(b)"),

    ("GRANDPARENT_OF",
     "MATCH (gp:Person)-[:PARENT_OF]->(:Person)-[:PARENT_OF]->(gc:Person) "
     "MERGE (gp)-[:GRANDPARENT_OF]->(gc)"),

    ("GRANDFATHER_OF",
     "MATCH (gp:Person)-[:PARENT_OF]->(:Person)-[:PARENT_OF]->(gc:Person) "
     "WHERE gp.gender='M' MERGE (gp)-[:GRANDFATHER_OF]->(gc)"),

    ("GRANDMOTHER_OF",
     "MATCH (gp:Person)-[:PARENT_OF]->(:Person)-[:PARENT_OF]->(gc:Person) "
     "WHERE gp.gender='F' MERGE (gp)-[:GRANDMOTHER_OF]->(gc)"),

    ("GRANDCHILD_OF",
     "MATCH (gp:Person)-[:PARENT_OF]->(:Person)-[:PARENT_OF]->(gc:Person) "
     "MERGE (gc)-[:GRANDCHILD_OF]->(gp)"),

    ("GRANDSON_OF",
     "MATCH (gp:Person)-[:PARENT_OF]->(:Person)-[:PARENT_OF]->(gc:Person) "
     "WHERE gc.gender='M' MERGE (gc)-[:GRANDSON_OF]->(gp)"),

    ("GRANDDAUGHTER_OF",
     "MATCH (gp:Person)-[:PARENT_OF]->(:Person)-[:PARENT_OF]->(gc:Person) "
     "WHERE gc.gender='F' MERGE (gc)-[:GRANDDAUGHTER_OF]->(gp)"),

    ("UNCLE_OF",
     "MATCH (nc:Person)<-[:PARENT_OF]-(par:Person)<-[:PARENT_OF]-(gp:Person)"
     "-[:PARENT_OF]->(ua:Person) "
     "WHERE ua <> par AND ua.gender='M' MERGE (ua)-[:UNCLE_OF]->(nc)"),

    ("AUNT_OF",
     "MATCH (nc:Person)<-[:PARENT_OF]-(par:Person)<-[:PARENT_OF]-(gp:Person)"
     "-[:PARENT_OF]->(ua:Person) "
     "WHERE ua <> par AND ua.gender='F' MERGE (ua)-[:AUNT_OF]->(nc)"),

    ("COUSIN_OF",
     "MATCH (a:Person)<-[:PARENT_OF]-(pa:Person)<-[:PARENT_OF]-(gp:Person)"
     "-[:PARENT_OF]->(pb:Person)-[:PARENT_OF]->(b:Person) "
     "WHERE pa <> pb AND a <> b MERGE (a)-[:COUSIN_OF]->(b)"),

    ("NEPHEW_OF",
     "MATCH (nn:Person)<-[:PARENT_OF]-(sib:Person)<-[:PARENT_OF]-(par:Person)"
     "-[:PARENT_OF]->(ua:Person) "
     "WHERE sib <> ua AND nn.gender='M' MERGE (nn)-[:NEPHEW_OF]->(ua)"),

    ("NIECE_OF",
     "MATCH (nn:Person)<-[:PARENT_OF]-(sib:Person)<-[:PARENT_OF]-(par:Person)"
     "-[:PARENT_OF]->(ua:Person) "
     "WHERE sib <> ua AND nn.gender='F' MERGE (nn)-[:NIECE_OF]->(ua)"),

    ("HUSBAND_OF",
     "MATCH (a:Person)-[:SPOUSE_OF]-(b:Person) "
     "WHERE a.gender='M' MERGE (a)-[:HUSBAND_OF]->(b)"),

    ("WIFE_OF",
     "MATCH (a:Person)-[:SPOUSE_OF]-(b:Person) "
     "WHERE a.gender='F' MERGE (a)-[:WIFE_OF]->(b)"),

    ("FATHER_IN_LAW_OF",
     "MATCH (x:Person)-[:FATHER_OF]->(s:Person)-[:SPOUSE_OF]-(y:Person) "
     "MERGE (x)-[:FATHER_IN_LAW_OF]->(y)"),

    ("MOTHER_IN_LAW_OF",
     "MATCH (x:Person)-[:MOTHER_OF]->(s:Person)-[:SPOUSE_OF]-(y:Person) "
     "MERGE (x)-[:MOTHER_IN_LAW_OF]->(y)"),

    ("ANCESTOR_OF",
     "MATCH (a:Person)-[:PARENT_OF*1..6]->(d:Person) "
     "MERGE (a)-[:ANCESTOR_OF]->(d)"),

    ("DESCENDANT_OF",
     "MATCH (a:Person)-[:PARENT_OF*1..6]->(d:Person) "
     "MERGE (d)-[:DESCENDANT_OF]->(a)"),

    ("OLDER_THAN",
     "MATCH (a:Person),(b:Person) "
     "WHERE a.age IS NOT NULL AND b.age IS NOT NULL AND a.age > b.age "
     "MERGE (a)-[:OLDER_THAN]->(b)"),

    ("YOUNGER_THAN",
     "MATCH (a:Person),(b:Person) "
     "WHERE a.age IS NOT NULL AND b.age IS NOT NULL AND a.age < b.age "
     "MERGE (a)-[:YOUNGER_THAN]->(b)"),

    ("SAME_AGE_AS",
     "MATCH (a:Person),(b:Person) "
     "WHERE a.age IS NOT NULL AND b.age IS NOT NULL AND a.age = b.age AND a <> b "
     "MERGE (a)-[:SAME_AGE_AS]->(b)"),
]


def rebuild_derived_relationships():
    """Wipe derived edges only, then recompute all ~27 of them fresh."""
    base_list = ", ".join(f"'{t}'" for t in BASE_TYPES)
    run_query(
        f"MATCH ()-[r]->() WHERE NOT type(r) IN [{base_list}] DELETE r"
    )
    for rel_type, query in DERIVED_QUERIES:
        run_query(query)


if __name__ == "__main__":
    try:
        rebuild_derived_relationships()
        rows = run_query(
            "MATCH ()-[r]->() RETURN type(r) AS t, count(r) AS n ORDER BY t"
        )
        print("Derived relationships rebuilt:")
        for r in rows:
            print(f"  {r['t']:<20} {r['n']}")
    except KBConnectionError as e:
        print(f"Could not rebuild relationships: {e}")