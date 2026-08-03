#!/usr/bin/env python3
"""
VERIFICATION 1/4 — FalkorDB

Proves a real connection to FalkorDB at redis://localhost:6379:
connect -> write -> query -> read back -> clean up.

Run:  python3 scripts/test_falkordb.py

Uses only APIs confirmed to exist in falkordb 1.6.2:
  FalkorDB.from_url(url) / FalkorDB(host=, port=)
  db.select_graph(name) -> Graph
  Graph.query(cypher, params=dict)
  Graph.delete()
"""
import os
import sys

from falkordb import FalkorDB

URL = os.environ.get("FALKORDB_URL", "redis://localhost:6379")
PROBE_GRAPH = "mr_connection_probe"


def main() -> int:
    print(f"[1/5] Connecting to {URL} ...")
    try:
        db = FalkorDB.from_url(URL)
    except Exception as e:
        print(f"  FAIL: could not construct client: {type(e).__name__}: {e}")
        return 1

    try:
        graphs = db.list_graphs()
    except Exception as e:
        print(f"  FAIL: server not reachable: {type(e).__name__}: {e}")
        print("\n  Is the container running?")
        print("    docker run -p 6379:6379 -p 3000:3000 -it --rm falkordb/falkordb:latest")
        return 1
    print(f"  OK — server responded. Existing graphs: {graphs or '(none)'}")

    g = db.select_graph(PROBE_GRAPH)

    print("[2/5] Writing a node and a relationship ...")
    try:
        res = g.query(
            """
            CREATE (r:Restaurant {id: $rid, name: $rname})
                   -[:HAS_CAMPAIGN]->
                   (c:Campaign {id: $cid, discount_percent: $disc})
            """,
            params={"rid": "PROBE", "rname": "Probe Diner", "cid": "PROBE-1", "disc": 15},
        )
    except Exception as e:
        print(f"  FAIL: write rejected: {type(e).__name__}: {e}")
        return 1
    print(f"  OK — nodes created: {res.nodes_created}, relationships: {res.relationships_created}")

    print("[3/5] Querying it back with a parameterised MATCH ...")
    try:
        res = g.query(
            """
            MATCH (r:Restaurant {id: $rid})-[:HAS_CAMPAIGN]->(c:Campaign)
            RETURN r.name, c.id, c.discount_percent
            """,
            params={"rid": "PROBE"},
        )
    except Exception as e:
        print(f"  FAIL: query rejected: {type(e).__name__}: {e}")
        return 1

    if not res.result_set:
        print("  FAIL: wrote a node but read back zero rows. Something is wrong with the graph.")
        return 1
    name, cid, disc = res.result_set[0]
    print(f"  OK — read back: {name!r} -> campaign {cid!r} at {disc}% discount")

    if (name, cid, disc) != ("Probe Diner", "PROBE-1", 15):
        print("  FAIL: data round-tripped incorrectly.")
        return 1

    print("[4/5] Verifying round-trip integrity ... OK")

    print("[5/5] Cleaning up probe graph ...")
    try:
        g.delete()
        print("  OK — probe graph deleted")
    except Exception as e:
        print(f"  WARN: cleanup failed ({e}). Harmless — drop {PROBE_GRAPH!r} manually if it bothers you.")

    print("\n  FALKORDB VERIFIED — connect, write, query, and read-back all work.")
    print("  Graph browser UI: http://localhost:3000")
    return 0


if __name__ == "__main__":
    sys.exit(main())
