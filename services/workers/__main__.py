import importlib
import sys

from claims_core.logging import configure

WORKERS = {
    "relay": "workers.relay",
    "change-feed": "workers.change_feed",
    "indexer": "workers.indexer",
    "extractor": "workers.extractor",
    "orchestrator": "workers.orchestrator",
    "writeback": "workers.writeback",
}

if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else ""
    if name not in WORKERS:
        sys.exit(f"usage: python -m workers [{'|'.join(WORKERS)}]")
    configure(f"worker-{name}")
    importlib.import_module(WORKERS[name]).main()
