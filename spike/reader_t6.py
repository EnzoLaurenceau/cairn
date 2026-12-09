"""Reader pour t6: ouvre le store en --read-only=live via le CLI pendant que writer_t6 écrit.

Usage: python spike/reader_t6.py  (lance le CLI relate en boucle de lecture)
"""
import subprocess, time, os

REL = r"C:\Users\Enzo\AppData\Local\Programs\relate\relate.exe"
STORE = r"D:\Venkai\hackathons\cairn\spike-store3"

for attempt in range(4):
    time.sleep(2)
    r = subprocess.run([REL, "-d", STORE, "--read-only=live",
                        "MATCH (l:Live) RETURN count(l) AS n"],
                       capture_output=True, text=True, timeout=30)
    line = [x.strip() for x in r.stdout.splitlines() if x.strip() and not x.startswith(("timings", "{", "planCache", "rows"))]
    print(f"t{attempt}: rc={r.returncode} out={line[:4]} err={r.stderr[:120]}")
