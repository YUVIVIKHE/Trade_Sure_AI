"""python -m app.cli create-admin | seed-demo | seed-knowledge-demo | evaluate-knowledge | benchmark | recover-stale"""
import getpass
import os
import sys

from .core.config import get_settings
from .core.db import SessionLocal
from .models import Broker
from .services import audit, auth, reconciliation


def main(command: str) -> None:
    with SessionLocal() as db:
        auth.seed_roles(db)
        reconciliation.active_rules(db)
        if command == "create-admin":
            email = os.environ.get("ADMIN_EMAIL") or input("Email: ")
            password = os.environ.get("ADMIN_PASSWORD") or getpass.getpass("Password: ")
            user = auth.create_user(db, email, "Administrator", password, "ADMIN")
            audit.record(db, None, "user.create", "user", user.id, email=user.email, via="cli")
            print(f"Created administrator {user.email}")
        elif command == "seed-demo":
            if get_settings().environment == "production":
                sys.exit("Demo users are not allowed in production")
            password = os.environ.get("DEMO_PASSWORD")
            if not password:
                sys.exit("Set DEMO_PASSWORD (at least 12 characters)")
            from sqlalchemy import select

            from .models import User

            for role, name in (("ADMIN", "Demo Admin"), ("OPERATIONS", "Demo Operations"),
                               ("APPROVER", "Demo Approver"), ("AUDITOR", "Demo Auditor")):
                email = f"{role.lower()}@tradesure.example"
                if not db.scalar(select(User).where(User.email == email)):
                    auth.create_user(db, email, name, password, role)
                    print("created", email)
            if not db.scalar(select(Broker).where(Broker.name == "Sample Broker Alpha")):
                db.add(Broker(name="Sample Broker Alpha", email="confirm@broker.example", aliases=[]))
        elif command == "seed-knowledge-demo":
            if get_settings().environment == "production":
                sys.exit("Fictional demo knowledge is not allowed in production")
            from .knowledge_demo import seed

            print(seed(db))
        elif command == "evaluate-knowledge":
            import json

            from .rag_evaluation import evaluate

            print(json.dumps(evaluate(db), indent=2))
        elif command == "benchmark":
            import json

            from .benchmark import run_benchmarks

            print(json.dumps(run_benchmarks(), indent=2))
        elif command == "recover-stale":
            import json

            from .services import batch_jobs

            print(json.dumps(batch_jobs.recover_stale_jobs(db), indent=2))
        elif command != "init":
            sys.exit(__doc__)
        db.commit()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
