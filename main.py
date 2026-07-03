"""
Family Tree Chatbot - entry point
----------------------------------
This is the "high-five" main.py: it doesn't reimplement anything, it
just IMPORTS all your existing files and wires them together.

Modules imported:
    aiml            -> loads family_chat.aiml, does the pattern matching
    kb_engine       -> parses family_kb.pl, answers all KB questions
    fuzzy_match     -> typo-tolerant name/keyword matching
    relationship    -> "how are X and Y related" logic
    memory          -> remembers the last person discussed / history

Note: family_graph.py (matplotlib PNG family-tree drawing) was removed
in Unit 3. The family tree now lives in Neo4j itself -- open Neo4j
Browser or Neo4j Bloom and run `MATCH (p:Person) OPTIONAL MATCH
(p)-[r]-(q) RETURN p,r,q` to see/explore the graph visually there.

Run:
    python main.py
"""

import os
import re
import sys

import aiml

import kb_engine as kb
import fuzzy_match as fz
import relationship as rel
import memory as mem
from neo4j_client import KBConnectionError

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
AIML_FILE = os.path.join(BASE_DIR, "family_chat.aiml")
REGISTRATION_AIML_FILE = os.path.join(BASE_DIR, "registration.aiml")
FACTS_AIML_FILE = os.path.join(BASE_DIR, "facts.aiml")

ALL_NAMES = sorted(kb.PEOPLE)

_KERNEL = None  # set in main(); wizard/free-text commands reset AIML topic through this


# ---------------------------------------------------------------------
# Interactive Person Registration Wizard
# ---------------------------------------------------------------------
#
# Every answer is committed to family_kb.pl the moment it's given (not
# batched at the end). This is what lets "spouse"/"children" questions
# validate correctly using the already-known age/gender/parents of the
# person being registered, and lets 'cancel' cleanly roll back via
# kb.delete_person.

class RegistrationWizard:
    CORE_FIELDS = ["gender", "dob", "father", "mother", "siblings",
                   "grandfather", "grandmother", "grandchildren"]
    ADULT_FIELDS = ["spouse", "children"]

    PROMPTS = {
        "gender": "What is {name}'s gender? (male/female)",
        "dob": "What is {name}'s DOB? (format DD-MM-YYYY)",
        "father": "Who is {name}'s father? (name, or 'none' if unknown)",
        "mother": "Who is {name}'s mother? (name, or 'none' if unknown)",
        "siblings": "Who are {name}'s siblings? (comma-separated names, or 'none')",
        "grandfather": "Who is {name}'s grandfather? (name, or 'none')",
        "grandmother": "Who is {name}'s grandmother? (name, or 'none')",
        "grandchildren": "Who are {name}'s grandchildren? (comma-separated names, or 'none')",
        "spouse": "Who is {name}'s spouse? (name, or 'none')",
        "children": "Who are {name}'s children? (comma-separated names, or 'none')",
    }

    def __init__(self):
        self.active = False
        self.pid = None
        self.display = None
        self.step_index = 0
        self.fields = []
        self.answers = {}

    def start(self, raw_name):
        pid = kb.sanitize_id(raw_name)
        self.display = raw_name.strip().title() if raw_name.strip() else "This person"
        if not pid:
            return "I didn't catch a name. Try 'add person <name>' again."
        if pid in kb.PEOPLE:
            return "This person already exists in the family record."

        self.pid = kb.ensure_person(pid)   # reserve the id immediately
        global ALL_NAMES
        ALL_NAMES = sorted(kb.PEOPLE)

        self.active = True
        self.fields = list(self.CORE_FIELDS)
        self.step_index = 0
        self.answers = {}
        return (f"Let's add {self.display} to the family tree.\n"
                f"{self._current_prompt()}")

    def cancel(self):
        if self.active and self.pid:
            try:
                kb.delete_person(self.pid)
                global ALL_NAMES
                ALL_NAMES = sorted(kb.PEOPLE)
            except ValueError:
                pass
        self.active = False
        return "Okay, registration cancelled -- nothing was saved."

    def _current_prompt(self):
        field = self.fields[self.step_index]
        return self.PROMPTS[field].format(name=self.display)

    def answer(self, raw_text):
        if not self.active:
            return "There's no registration in progress. Try 'add person <name>'."

        field = self.fields[self.step_index]
        text = raw_text.strip()

        ok, value_or_error = self._validate(field, text)
        if not ok:
            return f"{value_or_error}\n{self._current_prompt()}"

        note = self._commit(field, value_or_error)
        self.step_index += 1

        if self.step_index < len(self.fields):
            return note + self._current_prompt()

        self.active = False
        return note + (f"{self.display} has been added to the family tree! "
                        f"Try 'tell me about {self.display}' or 'show family graph'.")

    # -- validation -----------------------------------------------------

    def _validate(self, field, text):
        low = text.lower()

        if field == "gender":
            if low in ("male", "m"):
                return True, "M"
            if low in ("female", "f"):
                return True, "F"
            return False, "Please answer 'male' or 'female'."

        if field == "dob":
            if not re.fullmatch(r"\d{2}-\d{2}-\d{4}", text):
                return False, "Please use the format DD-MM-YYYY, e.g. 14-05-2004."
            ok, age_or_reason = kb.validate_dob(text)
            if not ok:
                return False, age_or_reason
            return True, text

        if field in ("father", "mother"):
            if low in ("none", "n/a", "unknown", "-"):
                return True, None
            expected_gender = "M" if field == "father" else "F"
            pid = resolve_name(text)
            if pid:
                g = kb.get_gender(pid)
                if g and g != expected_gender:
                    return False, (f"{kb.display_name(pid)} is "
                                    f"{'male' if g == 'M' else 'female'}, so can't be a {field}.")
            else:
                pid, _ = resolve_or_create(text)
                kb.set_gender(pid, expected_gender)
            gap_ok, gap_reason = kb.check_parent_gap(pid, self.answers.get("age"))
            if not gap_ok:
                return False, gap_reason
            return True, pid

        if field in ("grandfather", "grandmother"):
            if low in ("none", "n/a", "unknown", "-"):
                return True, None
            expected_gender = "M" if field == "grandfather" else "F"
            pid = resolve_name(text)
            if pid:
                g = kb.get_gender(pid)
                if g and g != expected_gender:
                    return False, (f"{kb.display_name(pid)} is "
                                    f"{'male' if g == 'M' else 'female'}, so can't be a {field}.")
            else:
                pid, _ = resolve_or_create(text)
                kb.set_gender(pid, expected_gender)
            gap_ok, gap_reason = kb.check_grandparent_gap(pid, self.answers.get("age"))
            if not gap_ok:
                return False, gap_reason
            return True, pid

        if field in ("siblings", "grandchildren", "children"):
            names = kb.parse_list(text)
            resolved = []
            for n in names:
                p, _ = resolve_or_create(n, strict=True)
                resolved.append(p)
            if field == "children":
                for p in resolved:
                    gap_ok, gap_reason = kb.check_child_gap(self.answers.get("age"), p)
                    if not gap_ok:
                        return False, gap_reason
            return True, resolved

        if field == "spouse":
            if low in ("none", "n/a", "unknown", "-"):
                return True, None
            pid, _ = resolve_or_create(text)
            ok, reason = kb.can_marry(self.pid, pid)
            if not ok:
                return False, reason
            return True, pid

        return True, text

    # -- committing to the KB --------------------------------------------

    def _commit(self, field, value):
        note = ""
        if field == "gender":
            kb.set_gender(self.pid, value)

        elif field == "dob":
            age = kb.set_dob(self.pid, value)
            self.answers["age"] = age
            note = f"Got it -- that makes {self.display} {age} years old.\n"
            if age >= 18:
                self.fields = self.fields + self.ADULT_FIELDS
            else:
                note += "(Under 18, so I'll skip spouse/children questions.)\n"

        elif field in ("father", "mother"):
            self.answers[field] = value
            if value:
                kb.add_parent(value, self.pid)

        elif field in ("grandfather", "grandmother"):
            self.answers[field] = value
            if value:
                anchor = self.answers.get("father") or self.answers.get("mother")
                if anchor:
                    kb.add_parent(value, anchor)
                else:
                    note = (f"(Recorded {kb.display_name(value)}, but couldn't link them as "
                             f"a grandparent since neither parent is known yet.)\n")

        elif field == "siblings":
            self.answers["siblings"] = value
            father, mother = self.answers.get("father"), self.answers.get("mother")
            for sib in value:
                if father:
                    kb.add_parent(father, sib)
                if mother:
                    kb.add_parent(mother, sib)

        elif field == "grandchildren":
            self.answers["grandchildren"] = value
            if value:
                note = "(Recorded, but not auto-linked -- add their parent separately with 'X is child of ...'.)\n"

        elif field == "spouse":
            self.answers["spouse"] = value
            if value:
                kb.set_spouse(self.pid, value)

        elif field == "children":
            self.answers["children"] = value
            for child in value:
                kb.add_parent(self.pid, child)

        global ALL_NAMES
        ALL_NAMES = sorted(kb.PEOPLE)
        return note


def resolve_name(fragment):
    """Fuzzy-match free text to a known person id, or None."""
    if not fragment or not fragment.strip():
        return None
    match = fz.best_name_in_text(fragment, ALL_NAMES)
    if match:
        return match
    return None


def resolve_or_create(fragment, strict=False):
    """
    Fuzzy-match to an existing person, or create a bare stub.
    Returns (pid, was_created).

    strict=True skips the typo-tolerant fuzzy matcher and only reuses an
    existing person on an exact id match. Used for list fields
    (siblings/children/grandchildren) where the names are far more
    likely to be brand-new people than existing ones, and a loose fuzzy
    match (e.g. "hamza" ~ "ahmad") would silently corrupt the KB by
    attaching the wrong person.
    """
    if strict:
        pid = kb.sanitize_id(fragment)
        if pid in kb.PEOPLE:
            return pid, False
    else:
        pid = resolve_name(fragment)
        if pid:
            return pid, False
    pid = kb.ensure_person(fragment)
    global ALL_NAMES
    ALL_NAMES = sorted(kb.PEOPLE)
    return pid, True


def unknown_person_reply(fragment):
    guess = fragment.strip().title() if fragment and fragment.strip() else "that person"
    return (f"I don't know \"{guess}\". {guess} is not in my family knowledge base. "
            f"Type 'show all names' to see everyone I do know about.")


def format_list(names):
    return ", ".join(n for n in names if n) if names else "none"


def build_kernel():
    kernel = aiml.Kernel()
    kernel.learn(AIML_FILE)
    kernel.learn(REGISTRATION_AIML_FILE)
    kernel.learn(FACTS_AIML_FILE)
    return kernel


# ---------------------------------------------------------------------
# Handlers for each AIML template command
# ---------------------------------------------------------------------

def handle_profile(pid, memory):
    memory.set_last_person(pid)
    p = kb.get_profile(pid)
    lines = [f"Here's everything I know about {p['name']}:"]
    lines.append(f"  - Gender: {p['gender']}")
    lines.append(f"  - Age: {p['age'] if p['age'] is not None else 'not yet known'}")
    lines.append(f"  - DOB: {p['dob'] or 'not yet known'}")
    lines.append(f"  - Father: {p['father'] or 'not in database'}")
    lines.append(f"  - Mother: {p['mother'] or 'not in database'}")
    lines.append(f"  - Spouse: {p['spouse'] or 'none recorded'}")
    lines.append(f"  - Siblings: {format_list(p['siblings'])}")
    lines.append(f"  - Children: {format_list(p['children'])}")
    lines.append(f"  - Grandparents: {format_list(p['grandparents'])}")
    lines.append(f"  - Grandchildren: {format_list(p['grandchildren'])}")
    return "\n".join(lines)


def handle_command(command, args, memory, wizard=None):
    """command is the AIML template's first word (e.g. PROFILE, AGE, FATHER...)."""
    global ALL_NAMES

    # ---- registration wizard commands ----
    if command == "REGISTER_START":
        return wizard.start(" ".join(args))
    if command == "REGISTER_ANSWER":
        reply = wizard.answer(" ".join(args))
        if not wizard.active and _KERNEL is not None:
            _KERNEL.setPredicate("topic", "NOSTATE")
        return reply
    if command == "REGISTER_CANCEL":
        reply = wizard.cancel()
        if _KERNEL is not None:
            _KERNEL.setPredicate("topic", "NOSTATE")
        return reply

    # ---- free-text fact statements ("X is married to Y", etc.) ----
    if command == "ADD_MARRIAGE":
        text = " ".join(args)
        parts = re.split(r"\band\b", text, flags=re.IGNORECASE)
        if len(parts) < 2:
            return "Tell me like: 'Ruqia is married to Mudassar'."
        a_pid, a_new = resolve_or_create(parts[0])
        b_pid, b_new = resolve_or_create(parts[1])
        try:
            kb.add_marriage(a_pid, b_pid)
        except ValueError as e:
            return f"Couldn't record that marriage: {e}"
        ALL_NAMES = sorted(kb.PEOPLE)
        memory.set_last_person(b_pid)
        added = [kb.display_name(p) for p, is_new in ((a_pid, a_new), (b_pid, b_new)) if is_new]
        note = f" (added {format_list(added)} as new)" if added else ""
        return (f"Got it -- {kb.display_name(a_pid)} and {kb.display_name(b_pid)} "
                f"are now recorded as married.{note}")

    if command == "ADD_CHILD":
        text = " ".join(args)
        m = re.match(r"(.+?)\s+OF\s+(.+?)\s+AND\s+(.+)", text, re.IGNORECASE)
        if not m:
            return "Tell me like: 'Yaqoub is child of Mudassar and Ruqia'."
        child_raw, p1_raw, p2_raw = m.groups()
        child_pid, _ = resolve_or_create(child_raw)
        p1_pid, _ = resolve_or_create(p1_raw)
        p2_pid, _ = resolve_or_create(p2_raw)
        kb.add_parent(p1_pid, child_pid)
        kb.add_parent(p2_pid, child_pid)
        ALL_NAMES = sorted(kb.PEOPLE)
        memory.set_last_person(child_pid)
        return (f"Got it -- {kb.display_name(child_pid)} is now recorded as a child of "
                f"{kb.display_name(p1_pid)} and {kb.display_name(p2_pid)}.")

    if command == "SET_GENDER":
        text = " ".join(args)
        m = re.match(r"(.+?)\s+IS\s+(MALE|FEMALE|M|F)$", text, re.IGNORECASE)
        if not m:
            return "Tell me like: 'Yaqoub gender is male'."
        name_raw, g = m.groups()
        pid, _ = resolve_or_create(name_raw)
        gender = "M" if g.upper() in ("MALE", "M") else "F"
        try:
            kb.set_gender(pid, gender)
        except ValueError as e:
            return str(e)
        ALL_NAMES = sorted(kb.PEOPLE)
        memory.set_last_person(pid)
        return f"Got it -- {kb.display_name(pid)} is now recorded as {'Male' if gender == 'M' else 'Female'}."

    if command == "DELETE_PERSON":
        frag = " ".join(args)
        pid = resolve_name(frag) or kb.sanitize_id(frag)
        if pid not in kb.PEOPLE:
            return unknown_person_reply(frag)
        name = kb.display_name(pid)
        try:
            kb.delete_person(pid)
        except ValueError as e:
            return str(e)
        ALL_NAMES = sorted(kb.PEOPLE)
        if memory.get_last_person() == pid:
            memory.set_last_person(None)
        return f"{name} has been removed from the family tree."

    # ---- commands that need one resolved name ----
    NEEDS_NAME = {
        "PROFILE", "AGE", "DOB", "GENDER", "CHECK_MALE", "CHECK_FEMALE",
        "KNOW_PERSON", "FATHER", "MOTHER", "PARENTS", "CHILDREN", "SONS",
        "DAUGHTERS", "WIFE", "HUSBAND", "SPOUSE", "SIBLINGS", "BROTHERS",
        "SISTERS", "GRANDPARENTS", "GRANDFATHER", "GRANDMOTHER",
        "GRANDCHILDREN", "GRANDSON", "GRANDDAUGHTER", "UNCLES", "AUNTS",
        "UNCLE", "AUNT", "COUSINS", "NEPHEWS", "NIECES", "OLDER_THAN",
        "YOUNGER_THAN", "GENERATION",
    }

    if command in NEEDS_NAME:
        frag = " ".join(args)
        pid = resolve_name(frag)
        if not pid:
            return unknown_person_reply(frag)
        name = kb.display_name(pid)

        if command == "PROFILE":
            return handle_profile(pid, memory)
        memory.set_last_person(pid)

        if command == "AGE":
            age = kb.get_age(pid)
            return f"{name} is {age} years old." if age is not None else f"I don't have an age for {name}."
        if command == "DOB":
            dob = kb.get_dob(pid)
            return f"{name} was born on {dob}." if dob else f"I don't have a DOB for {name}."
        if command == "GENDER":
            return f"{name} is {'Male' if kb.get_gender(pid) == 'M' else 'Female'}."
        if command == "CHECK_MALE":
            return f"Yes, {name} is male." if kb.get_gender(pid) == "M" else f"No, {name} is not male."
        if command == "CHECK_FEMALE":
            return f"Yes, {name} is female." if kb.get_gender(pid) == "F" else f"No, {name} is not female."
        if command == "KNOW_PERSON":
            return f"Yes, I know {name}."
        if command == "FATHER":
            f = kb.get_father(pid)
            return f"{name}'s father is {kb.display_name(f)}." if f else f"{name}'s father is not in my database."
        if command == "MOTHER":
            m = kb.get_mother(pid)
            return f"{name}'s mother is {kb.display_name(m)}." if m else f"{name}'s mother is not in my database."
        if command == "PARENTS":
            names = [kb.display_name(p) for p in kb.get_parents(pid)]
            return f"{name}'s parents: {format_list(names)}" if names else f"{name}'s parents are not in my database."
        if command == "CHILDREN":
            names = [kb.display_name(c) for c in kb.get_children(pid)]
            return f"{name}'s children: {format_list(names)}" if names else f"{name} has no children recorded."
        if command == "SONS":
            names = [kb.display_name(c) for c in kb.get_children(pid) if kb.get_gender(c) == "M"]
            return f"{name}'s sons: {format_list(names)}" if names else f"{name} has no sons recorded."
        if command == "DAUGHTERS":
            names = [kb.display_name(c) for c in kb.get_children(pid) if kb.get_gender(c) == "F"]
            return f"{name}'s daughters: {format_list(names)}" if names else f"{name} has no daughters recorded."
        if command == "WIFE":
            sp = kb.get_spouse(pid)
            if sp and kb.get_gender(sp) == "F":
                return f"{name}'s wife is {kb.display_name(sp)}."
            return f"{name} has no wife recorded."
        if command == "HUSBAND":
            sp = kb.get_spouse(pid)
            if sp and kb.get_gender(sp) == "M":
                return f"{name}'s husband is {kb.display_name(sp)}."
            return f"{name} has no husband recorded."
        if command == "SPOUSE":
            sp = kb.get_spouse(pid)
            return f"{name}'s spouse is {kb.display_name(sp)}." if sp else f"{name} has no spouse recorded."
        if command == "SIBLINGS":
            names = [kb.display_name(s) for s in kb.get_siblings(pid)]
            return f"{name}'s siblings: {format_list(names)}" if names else f"{name} has no siblings recorded."
        if command == "BROTHERS":
            names = [kb.display_name(s) for s in kb.get_siblings(pid) if kb.get_gender(s) == "M"]
            return f"{name}'s brothers: {format_list(names)}" if names else f"{name} has no brothers recorded."
        if command == "SISTERS":
            names = [kb.display_name(s) for s in kb.get_siblings(pid) if kb.get_gender(s) == "F"]
            return f"{name}'s sisters: {format_list(names)}" if names else f"{name} has no sisters recorded."
        if command == "GRANDPARENTS":
            names = [kb.display_name(g) for g in kb.get_grandparents(pid)]
            return f"{name}'s grandparents: {format_list(names)}" if names else f"{name}'s grandparents are not in my database."
        if command == "GRANDFATHER":
            names = [kb.display_name(g) for g in kb.get_grandparents(pid) if kb.get_gender(g) == "M"]
            return f"{name}'s grandfather(s): {format_list(names)}" if names else f"{name} has no grandfather recorded."
        if command == "GRANDMOTHER":
            names = [kb.display_name(g) for g in kb.get_grandparents(pid) if kb.get_gender(g) == "F"]
            return f"{name}'s grandmother(s): {format_list(names)}" if names else f"{name} has no grandmother recorded."
        if command == "GRANDCHILDREN":
            names = [kb.display_name(g) for g in kb.get_grandchildren(pid)]
            return f"{name}'s grandchildren: {format_list(names)}" if names else f"{name} has no grandchildren recorded."
        if command == "GRANDSON":
            names = [kb.display_name(g) for g in kb.get_grandchildren(pid) if kb.get_gender(g) == "M"]
            return f"{name}'s grandson(s): {format_list(names)}" if names else f"{name} has no grandsons recorded."
        if command == "GRANDDAUGHTER":
            names = [kb.display_name(g) for g in kb.get_grandchildren(pid) if kb.get_gender(g) == "F"]
            return f"{name}'s granddaughter(s): {format_list(names)}" if names else f"{name} has no granddaughters recorded."
        if command in ("UNCLES", "UNCLE"):
            names = [kb.display_name(u) for u in kb.get_uncles_aunts(pid) if kb.get_gender(u) == "M"]
            return f"{name}'s uncle(s): {format_list(names)}" if names else f"{name} has no uncles recorded."
        if command in ("AUNTS", "AUNT"):
            names = [kb.display_name(u) for u in kb.get_uncles_aunts(pid) if kb.get_gender(u) == "F"]
            return f"{name}'s aunt(s): {format_list(names)}" if names else f"{name} has no aunts recorded."
        if command == "COUSINS":
            names = [kb.display_name(c) for c in kb.get_cousins(pid)]
            return f"{name}'s cousins: {format_list(names)}" if names else f"{name} has no cousins recorded."
        if command == "NEPHEWS":
            names = [kb.display_name(n) for n in kb.get_nephews_nieces(pid) if kb.get_gender(n) == "M"]
            return f"{name}'s nephew(s): {format_list(names)}" if names else f"{name} has no nephews recorded."
        if command == "NIECES":
            names = [kb.display_name(n) for n in kb.get_nephews_nieces(pid) if kb.get_gender(n) == "F"]
            return f"{name}'s niece(s): {format_list(names)}" if names else f"{name} has no nieces recorded."
        if command == "OLDER_THAN":
            ids = kb.people_older_than(pid)
            names = [kb.display_name(p) for p in ids]
            return f"People older than {name}: {format_list(names)}"
        if command == "YOUNGER_THAN":
            ids = kb.people_younger_than(pid)
            names = [kb.display_name(p) for p in ids]
            return f"People younger than {name}: {format_list(names)}"
        if command == "GENERATION":
            return f"{name} is in generation {kb.generation(pid)}."

    # ---- commands that need TWO resolved names ----
    if command in ("RELATIONSHIP", "PATH"):
        text = " ".join(args)
        a = resolve_name_first(text)
        b = resolve_name_second(text, a)
        if not a or not b:
            return "Tell me two names, e.g. 'relationship between Ahmad and Ali'."
        memory.set_last_person(b)
        return rel.describe_relationship(a, b)

    # ---- commands needing no name ----
    if command == "SHOW_ALL_NAMES":
        return f"I know about {len(ALL_NAMES)} people:\n{format_list(ALL_NAMES)}"
    if command == "SHOW_TREE":
        return ("The family tree now lives in Neo4j. Open Neo4j Browser "
                "(or Neo4j Bloom) and run this Cypher query to see/explore "
                "it visually:\n"
                "MATCH (p:Person) OPTIONAL MATCH (p)-[r]-(q) RETURN p,r,q")
    if command == "OLDEST_PERSON":
        pid = kb.oldest_person()
        return f"The oldest person is {kb.display_name(pid)}, age {kb.get_age(pid)}."
    if command == "YOUNGEST_PERSON":
        pid = kb.youngest_person()
        return f"The youngest person is {kb.display_name(pid)}, age {kb.get_age(pid)}."
    if command == "MARRIED_PERSONS":
        names = [kb.display_name(p) for p in kb.all_married()]
        return f"Married: {format_list(names)}"
    if command == "UNMARRIED_PERSONS":
        names = [kb.display_name(p) for p in kb.all_unmarried()]
        return f"Unmarried: {format_list(names)}"
    if command == "HAS_CHILDREN":
        names = [kb.display_name(p) for p in kb.all_with_children()]
        return f"Have children: {format_list(names)}"
    if command == "NO_CHILDREN":
        names = [kb.display_name(p) for p in kb.all_without_children()]
        return f"No children: {format_list(names)}"
    if command == "FAMILY_STATS":
        return (f"Total persons: {len(kb.PEOPLE)}\n"
                f"Males: {len(kb.all_males())}\n"
                f"Females: {len(kb.all_females())}\n"
                f"Married: {len(kb.all_married())}")
    if command == "COUNT_PERSONS":
        return f"There are {len(kb.PEOPLE)} people in the knowledge base."
    if command == "COUNT_MALES":
        return f"There are {len(kb.all_males())} males."
    if command == "COUNT_FEMALES":
        return f"There are {len(kb.all_females())} females."
    if command == "LIST_MALES":
        return f"Males: {format_list([kb.display_name(p) for p in kb.all_males()])}"
    if command == "LIST_FEMALES":
        return f"Females: {format_list([kb.display_name(p) for p in kb.all_females()])}"

    if command in ("LAST_PROFILE", "LAST_FATHER", "LAST_MOTHER", "LAST_WIFE",
                   "LAST_HUSBAND", "LAST_CHILDREN", "LAST_AGE"):
        pid = memory.get_last_person()
        if not pid:
            return "I'm not sure who you mean yet -- please mention a name first."
        mapping = {
            "LAST_PROFILE": "PROFILE", "LAST_FATHER": "FATHER", "LAST_MOTHER": "MOTHER",
            "LAST_WIFE": "WIFE", "LAST_HUSBAND": "HUSBAND", "LAST_CHILDREN": "CHILDREN",
            "LAST_AGE": "AGE",
        }
        return handle_command(mapping[command], [kb.display_name(pid)], memory)

    if command == "SHOW_HISTORY":
        return memory.transcript() or "No history yet."
    if command == "CLEAR_HISTORY":
        memory.history.clear()
        return "History cleared."
    if command == "REPEAT_LAST":
        for ts, role, text in reversed(memory.history):
            if role == "bot":
                return text
        return "I haven't said anything yet."

    return "Sorry, I didn't quite understand that. Try 'help' for examples."


def resolve_name_first(text):
    parts = text.split(" AND ") if " AND " in text.upper() else text.split(" and ")
    return resolve_name(parts[0]) if parts else None


def resolve_name_second(text, first_pid):
    parts = text.upper().split(" AND ")
    if len(parts) < 2:
        return None
    # re-split original (non-upper) text at the same point for cleaner fuzzy input
    orig_parts = re.split(r"\band\b", text, flags=re.IGNORECASE)
    if len(orig_parts) < 2:
        return None
    return resolve_name(orig_parts[1])


# ---------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------

def main():
    print("=" * 60)
    print(" Family Tree Chatbot (AIML + kb_engine + fuzzy + memory)")
    print(" Type 'help' for examples, 'bye' / 'exit' to quit.")
    print("=" * 60)

    global _KERNEL
    kernel = build_kernel()
    _KERNEL = kernel
    memory = mem.ConversationMemory()
    wizard = RegistrationWizard()

    while True:
        try:
            user_input = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBot: Goodbye!")
            break

        if not user_input:
            continue

        memory.add("user", user_input)

        try:
            normalized = user_input.replace("'s", "").replace("’s", "").replace("'", "")
            raw_response = kernel.respond(normalized.upper())
            tokens = raw_response.strip().split()

            if tokens and tokens[0].isupper() and (
                tokens[0] in (
                    "PROFILE", "AGE", "DOB", "GENDER", "CHECK_MALE", "CHECK_FEMALE",
                    "KNOW_PERSON", "SHOW_ALL_NAMES", "SHOW_TREE", "OLDEST_PERSON",
                    "YOUNGEST_PERSON", "FATHER", "MOTHER", "PARENTS", "CHILDREN",
                    "SONS", "DAUGHTERS", "WIFE", "HUSBAND", "SPOUSE", "SIBLINGS",
                    "BROTHERS", "SISTERS", "GRANDPARENTS", "GRANDFATHER",
                    "GRANDMOTHER", "GRANDCHILDREN", "GRANDSON", "GRANDDAUGHTER",
                    "UNCLES", "AUNTS", "UNCLE", "AUNT", "COUSINS", "NEPHEWS",
                    "NIECES", "RELATIONSHIP", "OLDER_THAN", "YOUNGER_THAN",
                    "MARRIED_PERSONS", "UNMARRIED_PERSONS", "HAS_CHILDREN",
                    "NO_CHILDREN", "FAMILY_STATS", "COUNT_PERSONS", "COUNT_MALES",
                    "COUNT_FEMALES", "LIST_MALES", "LIST_FEMALES", "GENERATION",
                    "PATH", "LAST_PROFILE", "LAST_FATHER", "LAST_MOTHER",
                    "LAST_WIFE", "LAST_HUSBAND", "LAST_CHILDREN", "LAST_AGE",
                    "SHOW_HISTORY", "CLEAR_HISTORY", "REPEAT_LAST",
                    "REGISTER_START", "REGISTER_ANSWER", "REGISTER_CANCEL",
                    "ADD_MARRIAGE", "ADD_CHILD", "SET_GENDER", "DELETE_PERSON",
                )
            ):
                answer = handle_command(tokens[0], tokens[1:], memory, wizard)
            else:
                answer = raw_response
        except KBConnectionError as e:
            answer = f"I can't reach the Neo4j database right now: {e}"
        except Exception as e:
            answer = f"Oops, something went wrong handling that ({e}). Let's try something else."

        memory.add("bot", answer)
        print(f"Bot: {answer}")

        if user_input.strip().lower() in ("bye", "exit", "goodbye", "quit"):
            break


if __name__ == "__main__":
    sys.exit(main() or 0)