"""
memory.py
---------
Keeps track of the running conversation so the bot can resolve
follow-ups like:

    You: tell me about ahmad junaid
    Bot: ...
    You: who is his father?      <-- "his" = Ahmad Junaid, remembered here
"""

from datetime import datetime


class ConversationMemory:
    def __init__(self):
        self.history = []          # list of (timestamp, role, text)
        self.last_person_id = None  # id of the most recently discussed person

    def add(self, role, text):
        self.history.append((datetime.now(), role, text))

    def set_last_person(self, person_id):
        self.last_person_id = person_id

    def get_last_person(self):
        return self.last_person_id

    def recent_history(self, n=10):
        return self.history[-n:]

    def transcript(self):
        lines = []
        for ts, role, text in self.history:
            lines.append(f"[{ts.strftime('%H:%M:%S')}] {role}: {text}")
        return "\n".join(lines)