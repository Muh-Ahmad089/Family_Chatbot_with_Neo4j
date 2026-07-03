"""
relationship.py
----------------
Figures out how two people in the family are related to each other,
e.g. "Ahmad Junaid is the nephew of Imran Rehman" or
"Ali Imran and Ahmad Junaid are cousins".

Falls back to a generic shortest-path description if the relation
doesn't match one of the common named categories.

Dynamically-added people can have an unknown gender (e.g. a sibling
added by name only, with no gender question asked). Rather than
guessing or crashing, `_gendered_word` returns a dual-possibility
phrase like "aunt or uncle" whenever the gender isn't on file yet.
"""

import kb_engine as kb


def _gendered_word(pid, male_word, female_word):
    g = kb.get_gender(pid)
    if g == "M":
        return male_word
    if g == "F":
        return female_word
    return f"{male_word} or {female_word}"


def describe_relationship(id_a, id_b):
    """Return a human-readable sentence describing how id_b relates to id_a."""
    if id_a == id_b:
        return "That's the same person!"

    name_a = kb.display_name(id_a)
    name_b = kb.display_name(id_b)

    # Spouse
    if kb.get_spouse(id_a) == id_b:
        word = _gendered_word(id_b, "husband", "wife")
        return f"{name_b} is {name_a}'s {word}."

    # Parent
    if id_b in kb.get_parents(id_a):
        word = _gendered_word(id_b, "father", "mother")
        return f"{name_b} is {name_a}'s {word}."

    # Child
    if id_b in kb.get_children(id_a):
        word = _gendered_word(id_b, "son", "daughter")
        return f"{name_b} is {name_a}'s {word}."

    # Sibling
    if id_b in kb.get_siblings(id_a):
        word = _gendered_word(id_b, "brother", "sister")
        return f"{name_b} is {name_a}'s {word}."

    # Grandparent
    if id_b in kb.get_grandparents(id_a):
        word = _gendered_word(id_b, "grandfather", "grandmother")
        return f"{name_b} is {name_a}'s {word}."

    # Grandchild
    if id_b in kb.get_grandchildren(id_a):
        word = _gendered_word(id_b, "grandson", "granddaughter")
        return f"{name_b} is {name_a}'s {word}."

    # Uncle / Aunt
    if id_b in kb.get_uncles_aunts(id_a):
        word = _gendered_word(id_b, "uncle", "aunt")
        return f"{name_b} is {name_a}'s {word}."

    # Nephew / Niece
    if id_b in kb.get_nephews_nieces(id_a):
        word = _gendered_word(id_b, "nephew", "niece")
        return f"{name_b} is {name_a}'s {word}."

    # Cousin
    if id_b in kb.get_cousins(id_a):
        return f"{name_b} is {name_a}'s cousin."

    # Fallback: find a connecting path through parent/spouse edges
    path = _shortest_path(id_a, id_b)
    if path:
        readable = " -> ".join(kb.display_name(p) for p in path)
        return (f"{name_a} and {name_b} are related, but not through a "
                f"common short-name relation. Connection path: {readable}.")

    return f"{name_a} and {name_b} do not appear to be related in the family database."


def _shortest_path(id_a, id_b):
    """Simple BFS over parent + spouse edges to find any connection."""
    from collections import deque

    def neighbors(pid):
        n = set(kb.get_parents(pid)) | set(kb.get_children(pid))
        spouse = kb.get_spouse(pid)
        if spouse:
            n.add(spouse)
        return n

    visited = {id_a}
    queue = deque([[id_a]])
    while queue:
        path = queue.popleft()
        current = path[-1]
        if current == id_b:
            return path
        for nxt in neighbors(current):
            if nxt not in visited:
                visited.add(nxt)
                queue.append(path + [nxt])
    return None