import json
import sys

from claims_core.logging import configure

from . import gateway

if __name__ == "__main__":
    configure("intake")
    if "--once" in sys.argv[1:]:
        print(json.dumps(gateway.run_once(gateway.build_sources())))
    else:
        gateway.main()
