"""
kb_engine.py
---------------------------------------
Central Knowledge Base Engine -- Neo4j edition (Unit Project 3)

Every other module imports ONLY this file, exactly like before.

WHAT CHANGED FROM THE PROLOG VERSION
-------------------------------------
Unit 1/2 used family_kb.pl (a Prolog file) as the single source of
truth, parsed with a regex reader into Python dicts once at startup.

Unit 3 replaces that entirely with a live Neo4j graph:

    (:Person {id, name, gender, dob, age})
    (:Person)-[:PARENT_OF]->(:Person)
    (:Person)-[:SPOUSE_OF]->(:Person)

Every single function below queries Neo4j FRESH, every single time it
is called. There is NO in-memory cache and NO "reload()" step needed.
That is intentional and important for the assignment requirement that
edits made directly in the Neo4j Browser (adding a person with MERGE,
deleting someone, changing a property, etc.) must be visible the very
next time the chatbot is asked about it -- because the chatbot and the
Neo4j Browser are reading the exact same live database.

All 30+ derived relationships (father, mother, sibling, grandparent,
uncle, aunt, cousin, nephew, niece, ancestor, descendant, ...) are
answered with real Cypher graph traversals, not Python loops over a
dict -- that's the "Graph Traversal and Reasoning" part of the brief.

Author : Muhammad Ahmad
"""

import re
from datetime import date, datetime

from neo4j_client import run_query, KBConnectionError
from derive_relationships import rebuild_derived_relationships

# ============================================================
# MODULE-LEVEL "PEOPLE" (kept live via module __getattr__ -- PEP 562)
# ============================================================
# main.py does `kb.PEOPLE` as a plain attribute access (not a call), so
# we can't just make it a function. __getattr__ on a module lets us
# intercept that attribute access and run a live query instead.

def __getattr__(name):
    if name == "PEOPLE":
        rows = run_query(
            "MATCH (p:Person) WHERE p.id IS NOT NULL RETURN p.id AS id ORDER BY p.id"
        )
        return [r["id"] for r in rows if r["id"]]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# ============================================================
# DISPLAY NAME / EXISTENCE
# ============================================================

def display_name(pid):
    if pid is None:
        return "Unknown"
    rows = run_query("MATCH (p:Person {id:$id}) RETURN p.name AS name", id=pid)
    if rows and rows[0]["name"]:
        return rows[0]["name"]
    return pid.replace("_", " ").title()


def exists(pid):
    if pid is None:
        return False
    rows = run_query("MATCH (p:Person {id:$id}) RETURN p.id AS id", id=pid.lower())
    return len(rows) > 0


# ============================================================
# RUNTIME REGISTRATION & VALIDATION ENGINE
# ============================================================

MIN_MARRIAGE_AGE = 18
MAX_AGE = 90
MIN_PARENT_GAP = 18
MIN_GRANDPARENT_GAP = 36
MIN_CHILD_GAP = 18


def sanitize_id(raw):
    """'Shahmeer Khan' -> 'shahmeer_khan' (lowercase, spaces -> underscore)."""
    if not raw:
        return ""
    s = raw.strip().lower()
    s = re.sub(r"[^a-z0-9\s_]", "", s)
    s = re.sub(r"\s+", "_", s)
    return s


def parse_list(text):
    """'laiba, Hamza , none' -> ['laiba','hamza']. Empty/'none' -> []."""
    if not text or text.strip().lower() in ("none", "n/a", "unknown", "-", ""):
        return []
    return [t.strip() for t in text.split(",") if t.strip()]


def age_from_dob(dob_str, today=None):
    d = datetime.strptime(dob_str, "%d-%m-%Y").date()
    t = today or date.today()
    years = t.year - d.year - ((t.month, t.day) < (d.month, d.day))
    return years


def validate_dob(dob_str):
    try:
        age = age_from_dob(dob_str)
    except ValueError:
        return False, "That doesn't look like a valid date (use DD-MM-YYYY)."
    if age < 0:
        return False, "That date of birth is in the future."
    if age > MAX_AGE:
        return False, f"That would make them {age} years old -- please double-check the DOB (max {MAX_AGE})."
    return True, age


def ensure_person(raw_id):
    """Get-or-create a bare stub person node, sanitized."""
    pid = sanitize_id(raw_id)
    if not pid:
        return pid
    run_query(
        "MERGE (p:Person {id:$id}) ON CREATE SET p.name=$name",
        id=pid, name=pid.replace("_", " ").title(),
    )
    return pid


def person_exists_error(pid):
    rows = run_query(
        "MATCH (p:Person {id:$id}) WHERE p.gender IS NOT NULL AND p.age IS NOT NULL "
        "RETURN p.id AS id", id=pid,
    )
    if rows:
        return "This person already exists in the family record."
    return None


def set_gender(pid, gender):
    """gender: 'M' or 'F'. Refuses to silently overwrite a known gender."""
    pid = ensure_person(pid)
    current = get_gender(pid)
    if current is not None:
        if current != gender:
            existing = "male" if current == "M" else "female"
            raise ValueError(f"{display_name(pid)} is already recorded as {existing}.")
        return pid
    run_query("MATCH (p:Person {id:$id}) SET p.gender=$g", id=pid, g=gender)
    rebuild_derived_relationships()
    return pid


def set_dob(pid, dob):
    """Also derives and stores age(pid, N) automatically."""
    pid = ensure_person(pid)
    if get_dob(pid) is not None:
        raise ValueError(f"{display_name(pid)} already has a DOB recorded.")
    ok, age_or_reason = validate_dob(dob)
    if not ok:
        raise ValueError(age_or_reason)
    run_query(
        "MATCH (p:Person {id:$id}) SET p.dob=$dob, p.age=$age",
        id=pid, dob=dob, age=age_or_reason,
    )
    rebuild_derived_relationships()
    return age_or_reason


def add_parent(parent_pid, child_pid):
    parent_pid = ensure_person(parent_pid)
    child_pid = ensure_person(child_pid)
    if parent_pid == child_pid:
        raise ValueError(f"{display_name(parent_pid)} can't be their own parent.")
    run_query(
        "MATCH (p:Person {id:$pid}), (c:Person {id:$cid}) "
        "MERGE (p)-[:PARENT_OF]->(c)",
        pid=parent_pid, cid=child_pid,
    )
    rebuild_derived_relationships()
    return parent_pid


def check_parent_gap(parent_pid, child_age):
    age = get_age(parent_pid)
    if age is not None and child_age is not None and age - child_age < MIN_PARENT_GAP:
        return False, (f"{display_name(parent_pid)} must be at least {MIN_PARENT_GAP} "
                        f"years older to be a parent here.")
    return True, None


def check_grandparent_gap(gp_pid, grandchild_age):
    age = get_age(gp_pid)
    if age is not None and grandchild_age is not None and age - grandchild_age < MIN_GRANDPARENT_GAP:
        return False, (f"{display_name(gp_pid)} must be at least {MIN_GRANDPARENT_GAP} "
                        f"years older to be a grandparent here.")
    return True, None


def check_child_gap(parent_age, child_pid):
    age = get_age(child_pid)
    if parent_age is not None and age is not None and parent_age - age < MIN_CHILD_GAP:
        return False, f"{display_name(child_pid)} must be at least {MIN_CHILD_GAP} years younger."
    return True, None


def generation_of_new(father_pid, mother_pid):
    gens = [generation(p) + 1 for p in (father_pid, mother_pid) if p]
    return max(gens) if gens else None


def is_blood_related(a, b):
    return (b in get_ancestors(a) or b in get_descendants(a) or b in get_siblings(a)
            or a in get_ancestors(b) or a in get_descendants(b))


def validate_marriage(gender_a, age_a, gen_a, pid_b):
    if get_spouse(pid_b):
        return False, f"{display_name(pid_b)} is already married."
    gender_b = get_gender(pid_b)
    if gender_a and gender_b and gender_a == gender_b:
        return False, "Marriage requires one male and one female."
    if age_a is not None and age_a < MIN_MARRIAGE_AGE:
        return False, f"Both people must be at least {MIN_MARRIAGE_AGE} to marry."
    age_b = get_age(pid_b)
    if age_b is not None and age_b < MIN_MARRIAGE_AGE:
        return False, f"{display_name(pid_b)} is under {MIN_MARRIAGE_AGE}."
    gen_b = generation(pid_b) if get_parents(pid_b) else None
    if gen_a is not None and gen_b is not None and gen_a != gen_b:
        return False, "They appear to belong to different generations."
    return True, None


def can_marry(a, b):
    if a == b:
        return False, "A person can't marry themselves."
    if get_spouse(a):
        return False, f"{display_name(a)} is already married."
    if is_blood_related(a, b):
        return False, (f"{display_name(b)} is a direct relative of {display_name(a)} "
                        f"(ancestor/descendant/sibling) -- can't be registered as a spouse.")
    gender_a = get_gender(a)
    age_a = get_age(a)
    gen_a = generation(a) if get_parents(a) else None
    return validate_marriage(gender_a, age_a, gen_a, b)


def set_spouse(a, b):
    """Writes ONE :SPOUSE_OF edge -- Cypher matches it in either direction."""
    run_query(
        "MATCH (a:Person {id:$a}), (b:Person {id:$b}) MERGE (a)-[:SPOUSE_OF]->(b)",
        a=a, b=b,
    )
    rebuild_derived_relationships()


def add_marriage(raw_a, raw_b):
    a = ensure_person(raw_a)
    b = ensure_person(raw_b)
    ga, gb = get_gender(a), get_gender(b)
    if ga is None and gb is not None:
        set_gender(a, "F" if gb == "M" else "M")
    elif gb is None and ga is not None:
        set_gender(b, "F" if ga == "M" else "M")
    ok, reason = can_marry(a, b)
    if not ok:
        raise ValueError(reason)
    set_spouse(a, b)
    return a, b


def delete_person(raw_id):
    """DETACH DELETE removes the node and every relationship touching it."""
    pid = sanitize_id(raw_id)
    if not exists(pid):
        raise ValueError(f"'{display_name(pid)}' is not in the knowledge base.")
    run_query("MATCH (p:Person {id:$id}) DETACH DELETE p", id=pid)
    rebuild_derived_relationships()
    return pid


def append_person(pid, gender, age=None, dob=None, father_pid=None,
                   mother_pid=None, spouse_pid=None):
    pid = sanitize_id(pid)
    if not pid:
        raise ValueError("Empty person id.")
    if exists(pid):
        raise ValueError("This person already exists in the family record.")
    if age is None and dob:
        ok, age_or_reason = validate_dob(dob)
        if not ok:
            raise ValueError(age_or_reason)
        age = age_or_reason

    run_query(
        "MERGE (p:Person {id:$id}) "
        "SET p.name=$name, p.gender=$gender"
        + (", p.age=$age" if age is not None else "")
        + (", p.dob=$dob" if dob else ""),
        id=pid, name=pid.replace("_", " ").title(), gender=gender,
        **({"age": int(age)} if age is not None else {}),
        **({"dob": dob} if dob else {}),
    )
    if father_pid:
        add_parent(father_pid, pid)
    if mother_pid:
        add_parent(mother_pid, pid)
    if spouse_pid:
        set_spouse(pid, spouse_pid)
    return pid


# ============================================================
# BASIC FACTS
# ============================================================

def get_gender(pid):
    rows = run_query("MATCH (p:Person {id:$id}) RETURN p.gender AS g", id=pid)
    return rows[0]["g"] if rows else None


def get_dob(pid):
    rows = run_query("MATCH (p:Person {id:$id}) RETURN p.dob AS d", id=pid)
    return rows[0]["d"] if rows else None


def get_age(pid):
    rows = run_query("MATCH (p:Person {id:$id}) RETURN p.age AS a", id=pid)
    return rows[0]["a"] if rows else None


# ============================================================
# PARENTS / CHILDREN  (direct graph traversal)
# ============================================================

def get_parents(pid):
    rows = run_query(
        "MATCH (parent:Person)-[:PARENT_OF]->(:Person {id:$id}) "
        "RETURN parent.id AS id ORDER BY parent.id", id=pid,
    )
    return [r["id"] for r in rows]


def get_father(pid):
    for p in get_parents(pid):
        if get_gender(p) == "M":
            return p
    return None


def get_mother(pid):
    for p in get_parents(pid):
        if get_gender(p) == "F":
            return p
    return None


def get_children(pid):
    rows = run_query(
        "MATCH (:Person {id:$id})-[:PARENT_OF]->(c:Person) "
        "RETURN c.id AS id ORDER BY c.id", id=pid,
    )
    return [r["id"] for r in rows]


def get_sons(pid):
    return [c for c in get_children(pid) if get_gender(c) == "M"]


def get_daughters(pid):
    return [c for c in get_children(pid) if get_gender(c) == "F"]


# ============================================================
# SPOUSE
# ============================================================

def get_spouse(pid):
    rows = run_query(
        "MATCH (p:Person {id:$id})-[:SPOUSE_OF]-(s:Person) RETURN s.id AS id LIMIT 1",
        id=pid,
    )
    return rows[0]["id"] if rows else None


# ============================================================
# SIBLINGS -- share at least one parent
# ============================================================

def get_siblings(pid):
    rows = run_query(
        "MATCH (:Person {id:$id})<-[:PARENT_OF]-(par:Person)-[:PARENT_OF]->(sib:Person) "
        "WHERE sib.id <> $id RETURN DISTINCT sib.id AS id ORDER BY sib.id", id=pid,
    )
    return [r["id"] for r in rows]


def get_brothers(pid):
    return [s for s in get_siblings(pid) if get_gender(s) == "M"]


def get_sisters(pid):
    return [s for s in get_siblings(pid) if get_gender(s) == "F"]


# ============================================================
# GRANDPARENTS / GRANDCHILDREN -- 2-hop traversal
# ============================================================

def get_grandparents(pid):
    rows = run_query(
        "MATCH (gp:Person)-[:PARENT_OF]->(:Person)-[:PARENT_OF]->(:Person {id:$id}) "
        "RETURN DISTINCT gp.id AS id ORDER BY gp.id", id=pid,
    )
    return [r["id"] for r in rows]


def get_grandfathers(pid):
    return [p for p in get_grandparents(pid) if get_gender(p) == "M"]


def get_grandmothers(pid):
    return [p for p in get_grandparents(pid) if get_gender(p) == "F"]


def get_grandchildren(pid):
    rows = run_query(
        "MATCH (:Person {id:$id})-[:PARENT_OF]->(:Person)-[:PARENT_OF]->(gc:Person) "
        "RETURN DISTINCT gc.id AS id ORDER BY gc.id", id=pid,
    )
    return [r["id"] for r in rows]


def get_grandsons(pid):
    return [p for p in get_grandchildren(pid) if get_gender(p) == "M"]


def get_granddaughters(pid):
    return [p for p in get_grandchildren(pid) if get_gender(p) == "F"]


# ============================================================
# UNCLES & AUNTS -- siblings of a parent (children of a grandparent,
# excluding the parent themself)
# ============================================================

def get_uncles_aunts(pid):
    rows = run_query(
        "MATCH (:Person {id:$id})<-[:PARENT_OF]-(par:Person)<-[:PARENT_OF]-(gp:Person), "
        "      (gp)-[:PARENT_OF]->(ua:Person) "
        "WHERE ua.id <> par.id "
        "RETURN DISTINCT ua.id AS id ORDER BY ua.id", id=pid,
    )
    return [r["id"] for r in rows]


def get_uncles(pid):
    return [p for p in get_uncles_aunts(pid) if get_gender(p) == "M"]


def get_aunts(pid):
    return [p for p in get_uncles_aunts(pid) if get_gender(p) == "F"]


# ============================================================
# COUSINS -- children of an uncle/aunt
# ============================================================

def get_cousins(pid):
    rows = run_query(
        "MATCH (:Person {id:$id})<-[:PARENT_OF]-(par:Person)<-[:PARENT_OF]-(gp:Person), "
        "      (gp)-[:PARENT_OF]->(ua:Person)-[:PARENT_OF]->(cousin:Person) "
        "WHERE ua.id <> par.id AND cousin.id <> $id "
        "RETURN DISTINCT cousin.id AS id ORDER BY cousin.id", id=pid,
    )
    return [r["id"] for r in rows]


# ============================================================
# NEPHEWS & NIECES -- children of a sibling
# ============================================================

def get_nephews_nieces(pid):
    rows = run_query(
        "MATCH (:Person {id:$id})<-[:PARENT_OF]-(par:Person)-[:PARENT_OF]->(sib:Person)"
        "-[:PARENT_OF]->(nn:Person) "
        "WHERE sib.id <> $id "
        "RETURN DISTINCT nn.id AS id ORDER BY nn.id", id=pid,
    )
    return [r["id"] for r in rows]


def get_nephews(pid):
    return [p for p in get_nephews_nieces(pid) if get_gender(p) == "M"]


def get_nieces(pid):
    return [p for p in get_nephews_nieces(pid) if get_gender(p) == "F"]


# ============================================================
# ANCESTORS / DESCENDANTS -- variable-length graph traversal
# ============================================================

def get_ancestors(pid):
    rows = run_query(
        "MATCH (a:Person)-[:PARENT_OF*1..]->(:Person {id:$id}) "
        "RETURN DISTINCT a.id AS id ORDER BY a.id", id=pid,
    )
    return [r["id"] for r in rows]


def get_descendants(pid):
    rows = run_query(
        "MATCH (:Person {id:$id})-[:PARENT_OF*1..]->(d:Person) "
        "RETURN DISTINCT d.id AS id ORDER BY d.id", id=pid,
    )
    return [r["id"] for r in rows]


# ============================================================
# GENERATION (0 = root ancestors, increases going down)
# ============================================================

def generation(pid):
    rows = run_query(
        "MATCH path=(root:Person)-[:PARENT_OF*0..]->(:Person {id:$id}) "
        "WHERE NOT (:Person)-[:PARENT_OF]->(root) "
        "RETURN max(length(path)) AS depth", id=pid,
    )
    depth = rows[0]["depth"] if rows else None
    return depth if depth is not None else 0


# ============================================================
# AGE COMPARISONS
# ============================================================

def people_older_than(pid):
    a = get_age(pid)
    if a is None:
        return []
    rows = run_query(
        "MATCH (p:Person) WHERE p.age IS NOT NULL AND p.age > $a "
        "RETURN p.id AS id ORDER BY p.id", a=a,
    )
    return [r["id"] for r in rows]


def people_younger_than(pid):
    a = get_age(pid)
    if a is None:
        return []
    rows = run_query(
        "MATCH (p:Person) WHERE p.age IS NOT NULL AND p.age < $a "
        "RETURN p.id AS id ORDER BY p.id", a=a,
    )
    return [r["id"] for r in rows]


def oldest_person():
    rows = run_query(
        "MATCH (p:Person) WHERE p.age IS NOT NULL "
        "RETURN p.id AS id ORDER BY p.age DESC LIMIT 1"
    )
    return rows[0]["id"] if rows else None


def youngest_person():
    rows = run_query(
        "MATCH (p:Person) WHERE p.age IS NOT NULL "
        "RETURN p.id AS id ORDER BY p.age ASC LIMIT 1"
    )
    return rows[0]["id"] if rows else None


# ============================================================
# GROUP QUERIES
# ============================================================

def all_males():
    rows = run_query("MATCH (p:Person {gender:'M'}) RETURN p.id AS id ORDER BY p.id")
    return [r["id"] for r in rows]


def all_females():
    rows = run_query("MATCH (p:Person {gender:'F'}) RETURN p.id AS id ORDER BY p.id")
    return [r["id"] for r in rows]


def all_married():
    rows = run_query(
        "MATCH (p:Person)-[:SPOUSE_OF]-(:Person) RETURN DISTINCT p.id AS id ORDER BY p.id"
    )
    return [r["id"] for r in rows]


def all_unmarried():
    rows = run_query(
        "MATCH (p:Person) WHERE NOT (p)-[:SPOUSE_OF]-(:Person) "
        "RETURN p.id AS id ORDER BY p.id"
    )
    return [r["id"] for r in rows]


def all_with_children():
    rows = run_query(
        "MATCH (p:Person)-[:PARENT_OF]->(:Person) RETURN DISTINCT p.id AS id ORDER BY p.id"
    )
    return [r["id"] for r in rows]


def all_without_children():
    rows = run_query(
        "MATCH (p:Person) WHERE NOT (p)-[:PARENT_OF]->(:Person) "
        "RETURN p.id AS id ORDER BY p.id"
    )
    return [r["id"] for r in rows]


# ============================================================
# PROFILE
# ============================================================

def get_profile(pid):
    g = get_gender(pid)
    gender_label = "Male" if g == "M" else ("Female" if g == "F" else "Not yet known")
    father = get_father(pid)
    mother = get_mother(pid)
    spouse = get_spouse(pid)
    return {
        "id": pid,
        "name": display_name(pid),
        "gender": gender_label,
        "age": get_age(pid),
        "dob": get_dob(pid),
        "father": display_name(father) if father else None,
        "mother": display_name(mother) if mother else None,
        "spouse": display_name(spouse) if spouse else None,
        "siblings": [display_name(x) for x in get_siblings(pid)],
        "children": [display_name(x) for x in get_children(pid)],
        "grandparents": [display_name(x) for x in get_grandparents(pid)],
        "grandchildren": [display_name(x) for x in get_grandchildren(pid)],
        "uncles": [display_name(x) for x in get_uncles(pid)],
        "aunts": [display_name(x) for x in get_aunts(pid)],
        "cousins": [display_name(x) for x in get_cousins(pid)],
    }