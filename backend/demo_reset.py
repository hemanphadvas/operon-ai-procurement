"""One command to reset the demo:   OPERON_DEMO_MODE=true python demo_reset.py --yes"""
import asyncio
import os
import sys

from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient
from pathlib import Path

load_dotenv(Path(__file__).parent / ".env")


async def main() -> int:
    if os.environ.get("OPERON_DEMO_MODE", "false").lower() != "true":
        print("Refusing: OPERON_DEMO_MODE is not 'true'. This command deletes requests, bids and non-seed users.")
        return 2
    db_name = os.environ.get("DB_NAME", "operon")
    if "--yes" not in sys.argv:
        print(f"This will wipe demo data in database '{db_name}'. Re-run with --yes to confirm.")
        return 2
    import demo
    client = AsyncIOMotorClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
    res = await demo.reset_demo(client[db_name])
    print("Demo reset done.")
    for k, v in res["deleted"].items():
        print(f"  deleted {k}: {v}")
    print(f"  seed suppliers: {res['seed_suppliers']} ({res['seed_suppliers_inserted']} inserted)")
    for b in res["buyers"]:
        print(f"  buyer: {b['name']} <{b['email']}>")
    print("  " + res["note"])
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
