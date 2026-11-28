"""Initialise the database and the kb_status table. Run: python seed.py"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
os.chdir(ROOT)


def main():
    from app import store, kbscan, retrieve

    store.init_db()
    kb = retrieve.load_kb(os.path.join("config", "kb.json"))
    flags = kbscan.scan_all(kb)
    for art in kb:
        store.upsert_kb_status(art["id"], art.get("status", "unknown"),
                               flags.get(art["id"], []), art.get("approved_excerpt"))
    print(f"Initialised DB; seeded {len(kb)} KB articles.")
    for art in kb:
        print(f"  {art['id']} {art.get('status'):<8} flags={flags.get(art['id'], [])}")


if __name__ == "__main__":
    main()
