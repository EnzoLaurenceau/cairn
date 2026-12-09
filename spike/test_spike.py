"""Spike Cairn — tests Relate (plan §3, Day 0 18:30). Un test par bloc, résultats dans SPIKE.md."""
import json, os, shutil, sys, threading, traceback

OUT = {}
def rec(name, fn):
    try:
        OUT[name] = fn()
    except Exception as e:
        OUT[name] = f"FAIL: {type(e).__name__}: {e}"
    print(f"=== {name} ===\n{OUT[name]}\n")

STORE = os.path.join(os.path.dirname(__file__), "..", "spike-store")

# 1. CRUD Cypher en Python avec paramètres
def t1():
    import relate
    db = relate.connect(":memory:")
    db.execute("CREATE (p:Person {name: $name, age: $age})", {"name": "Alice", "age": 30})
    db.execute("CREATE (p:Person {name: $name})", {"name": "Bob"})
    db.execute("MATCH (a:Person {name:'Alice'}),(b:Person {name:'Bob'}) CREATE (a)-[:KNOWS]->(b)")
    rows = list(db.execute("MATCH (p:Person)-[:KNOWS]->(f) RETURN p.name AS n, f.name AS f"))
    return f"rows={rows}"
rec("t1_crud_params", t1)

# 2. Persistance : ecrire, fermer, rouvrir
def t2():
    import relate
    shutil.rmtree(STORE, ignore_errors=True)
    db = relate.connect(STORE)
    db.execute("CREATE (:Task {id:'T1', status:'todo'})")
    del db
    db2 = relate.connect(STORE)
    rows = list(db2.execute("MATCH (t:Task) RETURN t.id AS id, t.status AS s"))
    return f"reopen rows={rows}"
rec("t2_persist_reopen", t2)

# 3. Index vectoriel + recherche
def t3():
    import relate, math
    db = relate.connect(":memory:")
    attempts = []
    for stmt in [
        "CREATE VECTOR INDEX FOR (d:Decision) ON (d.emb)",
        "CREATE VECTOR INDEX decision_emb ON (d:Decision) OPTIONS {indexConfig: {`vector.dimensions`: 64, `vector.similarity_function`: 'cosine'}}",
        "CREATE VECTOR INDEX decision_emb FOR (d:Decision) ON (d.emb)",
    ]:
        try:
            db.execute(stmt)
            attempts.append(f"OK: {stmt}")
            break
        except Exception as e:
            attempts.append(f"no: {stmt[:60]} -> {str(e)[:120]}")
    # insérer des vecteurs et chercher
    vec = [1.0] + [0.0] * 63
    q = [1.0] + [0.0] * 63
    try:
        db.execute("CREATE (:Decision {summary:'a', emb: $e})", {"e": vec})
        db.execute("CREATE (:Decision {summary:'b', emb: $e})", {"e": [0.0] * 64})
    except Exception as e:
        attempts.append(f"insert vec FAIL: {str(e)[:150]}")
    for q_stmt in [
        "CALL db.index.vector.queryNodes('decision_emb', 2, $q) YIELD node, score RETURN node.summary, score",
        "MATCH (d:Decision) WHERE d.emb IS NOT NULL RETURN d.summary",
    ]:
        try:
            rows = list(db.execute(q_stmt, {"q": q}))
            attempts.append(f"query OK: {q_stmt[:60]} -> {rows}")
            break
        except Exception as e:
            attempts.append(f"query no: {q_stmt[:60]} -> {str(e)[:120]}")
    return "\n".join(attempts)
rec("t3_vector", t3)

# 4. Concurrence : 20 threads se disputent la meme tache
def t4():
    import relate
    shutil.rmtree(STORE + "-race", ignore_errors=True)
    db = relate.connect(STORE + "-race")
    db.execute("CREATE (:Task {id:'T1', status:'todo', version:0})")
    winners, errors = [], {}
    lock = threading.Lock()
    def claim(i):
        try:
            rows = list(db.execute(
                "MATCH (t:Task {id:'T1'}) WHERE t.status='todo' SET t.status='claimed', t.version=t.version+1 RETURN t.id"))
            with lock:
                winners.append((i, rows))
        except Exception as e:
            with lock:
                errors.setdefault(f"{type(e).__name__}: {str(e)[:100]}", 0)
                errors[f"{type(e).__name__}: {str(e)[:100]}"] += 1
    threads = [threading.Thread(target=claim, args=(i,)) for i in range(20)]
    for t in threads: t.start()
    for t in threads: t.join()
    # verif finale
    final = list(db.execute("MATCH (t:Task {id:'T1'}) RETURN t.status, t.version"))
    return f"gagnants={len(winners)} (détail: {winners[:3]}) erreurs={errors} etat_final={final}"
rec("t4_race_shared_conn", t4)

# 4b. Concurrence avec une connexion par thread (meme store)
def t4b():
    import relate
    shutil.rmtree(STORE + "-race2", ignore_errors=True)
    db = relate.connect(STORE + "-race2")
    db.execute("CREATE (:Task {id:'T1', status:'todo', version:0})")
    del db
    winners, errors = [], {}
    lock = threading.Lock()
    def claim(i):
        try:
            d = relate.connect(STORE + "-race2")
            rows = list(d.execute(
                "MATCH (t:Task {id:'T1'}) WHERE t.status='todo' SET t.status='claimed', t.version=t.version+1 RETURN t.id"))
            with lock:
                winners.append((i, rows))
        except Exception as e:
            with lock:
                key = f"{type(e).__name__}: {str(e)[:120]}"
                errors[key] = errors.get(key, 0) + 1
    threads = [threading.Thread(target=claim, args=(i,)) for i in range(20)]
    for t in threads: t.start()
    for t in threads: t.join()
    d2 = relate.connect(STORE + "-race2")
    final = list(d2.execute("MATCH (t:Task {id:'T1'}) RETURN t.status, t.version"))
    return f"gagnants={len(winners)} erreurs={errors} etat_final={final}"
rec("t4b_race_conn_per_thread", t4b)

# 5. Transaction explicite
def t5():
    import relate
    db = relate.connect(":memory:")
    out = []
    for stmt in ["BEGIN", "START TRANSACTION"]:
        try:
            db.execute(stmt)
            out.append(f"OK: {stmt}")
            break
        except Exception as e:
            out.append(f"no: {stmt} -> {str(e)[:100]}")
    # API python ?
    for attr in ["begin", "commit", "rollback", "transaction", "tx"]:
        if hasattr(db, attr):
            out.append(f"API: db.{attr} existe")
    try:
        db.execute("CREATE (:X {v:1})")
        db.execute("ROLLBACK")
        rows = list(db.execute("MATCH (x:X) RETURN count(x) AS n"))
        out.append(f"apres ROLLBACK: {rows}")
    except Exception as e:
        out.append(f"ROLLBACK: {str(e)[:120]}")
    return "\n".join(out)
rec("t5_explicit_tx", t5)

print("=== JSON ===")
print(json.dumps(OUT, indent=1, default=str))
