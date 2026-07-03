# Connecting the Chatbot to Neo4j — Step by Step

## 1. Create a database in Neo4j Desktop
1. Open **Neo4j Desktop**.
2. Click **New** → **Create project** (or use an existing project).
3. Inside the project, click **Add** → **Local DBMS**.
4. Give it a name (e.g. `FamilyKB`), set a **password** (remember it!), leave the version as default.
5. Click **Create**, then click the green **Start** button next to it. Wait until the status dot turns green ("Active").
6. Click **Open** (or the "..." → **Terminal/Browser**) to confirm it opens Neo4j Browser at `http://localhost:7474`. Log in with user `neo4j` and the password you set.

Note the connection details (visible in the DBMS details panel):
- Bolt URI: usually `bolt://localhost:7687`
- Username: `neo4j`
- Password: whatever you set in step 4

## 2. Install the Python driver
In your project's terminal / virtualenv:
```
pip install neo4j
```
(already added to `requirements.txt` — `pip install -r requirements.txt` also works)

## 3. Tell the code your password
Open `neo4j_client.py` and either:
- **Option A (quick):** edit the three `DEFAULT_URI` / `DEFAULT_USER` / `DEFAULT_PASSWORD` constants at the top to match your DBMS, OR
- **Option B (recommended):** set environment variables before running, so you never hardcode a password in code:
```
export NEO4J_URI=bolt://localhost:7687
export NEO4J_USER=neo4j
export NEO4J_PASSWORD=your_real_password
```
(On Windows PowerShell: `$env:NEO4J_PASSWORD="your_real_password"` etc.)

## 4. Load the starter family (25 people)
With the Neo4j DBMS running:
```
python seed_neo4j.py
```
You should see `Done. 25 Person nodes now in the database.` This is safe to re-run any time — it uses `MERGE`, so it won't create duplicates.

## 5. Run the chatbot
```
python main.py
```
Try things like:
- `who is ali`
- `who is the father of ali`
- `tell me about hassan`
- `how are ahmad and usman related`
- `show me the family tree` → the bot will point you to a Cypher query to visualize it in Neo4j Browser.

## 6. Proving it's really live (do this to test yourself)
**Test 1 — delete someone directly in Neo4j Browser:**
1. Open Neo4j Browser (`http://localhost:7474`).
2. Run:
   ```cypher
   MATCH (p:Person {id:"ahmad"}) DETACH DELETE p
   ```
3. Go back to the chatbot and ask `tell me about ahmad`.
4. It should now say Ahmad is not in the database — because the chatbot re-queries Neo4j on every single question, it never uses a cached/stale copy.

**Test 2 — add someone directly in Neo4j Browser:**
1. In Neo4j Browser, run:
   ```cypher
   MERGE (p:Person {id:"zara", name:"Zara", gender:"F", dob:"01-01-2000", age:26})
   ```
2. Ask the chatbot `tell me about zara`.
3. It should now know Zara immediately — no restart needed.

## 7. Visualizing the graph
In Neo4j Browser, run:
```cypher
MATCH (p:Person) OPTIONAL MATCH (p)-[r]-(q) RETURN p, r, q
```
This draws the whole family graph natively (this is what replaced `family_graph.py`'s matplotlib PNG).

## 8. Troubleshooting
| Problem | Fix |
|---|---|
| `Could not reach Neo4j at bolt://localhost:7687` | Make sure the DBMS is **Started** (green dot) in Neo4j Desktop. |
| `Could not log in to Neo4j ... with user 'neo4j'` | Password in `neo4j_client.py` / env var doesn't match what you set in Neo4j Desktop. |
| Chatbot says a known person "is not in my database" | Someone deleted them in Neo4j Browser, or `seed_neo4j.py` was never run — re-run it. |
| Duplicate people after re-running seed | Shouldn't happen — the script uses `MERGE`, not `CREATE`. If you manually used `CREATE` in the Browser, that can duplicate; prefer `MERGE` for your own test queries too. |