"""Writer pour t6: écrit 12 nœuds Live en 12s (laisse le temps de lire en parallèle)."""
import relate, time
db = relate.connect(r"D:\Venkai\hackathons\cairn\spike-store3")
for i in range(12):
    db.execute("CREATE (:Live {i: $i})", {"i": i})
    time.sleep(1)
print("12 writes done")
