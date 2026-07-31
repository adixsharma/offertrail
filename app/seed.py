"""Seed the database with demo data so the app is instantly explorable.

Run: python -m app.seed
"""

from __future__ import annotations

from datetime import date, timedelta

from app.database import Base, SessionLocal, engine
from app.domain.stages import Stage
from app.models import Application
from app.schemas import ApplicationCreate
from app.services import applications as svc

SEED = [
    ("Stripe", "https://stripe.com", "SF Bay Area", "Backend Engineer, New Grad",
     [Stage.APPLIED], 140_000, 180_000),
    ("Anduril", "https://anduril.com", "Costa Mesa, CA", "Embedded Software Engineer",
     [Stage.APPLIED, Stage.OA], 130_000, 170_000),
    ("Datadog", "https://datadoghq.com", "NYC", "Software Engineer, Early Career",
     [Stage.APPLIED, Stage.PHONE], 135_000, 165_000),
    ("Samsara", "https://samsara.com", "SF Bay Area", "Full Stack Engineer I",
     [], 125_000, 155_000),
    ("Boston Dynamics", "https://bostondynamics.com", "Waltham, MA", "Robotics Software Engineer",
     [Stage.APPLIED, Stage.OA, Stage.PHONE], 120_000, 160_000),
]


def seed() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        if db.query(Application).count():
            print("Database already has applications; skipping seed.")
            return
        for name, website, location, role, stages, smin, smax in SEED:
            company = svc.create_company(db, name=name, website=website, location=location)
            app_row = svc.create_application(
                db,
                ApplicationCreate(
                    company_id=company.id,
                    role_title=role,
                    job_url=website + "/careers",
                    salary_min=smin,
                    salary_max=smax,
                    notes="Seed data — replace with your real pipeline.",
                ),
            )
            for stage in stages:
                svc.transition_application(db, app_row.id, stage)
            svc.add_followup(
                db,
                app_row.id,
                date.today() + timedelta(days=len(stages) * 3 - 2),
                f"Follow up with {name} recruiter.",
            )
        print(f"Seeded {len(SEED)} companies + applications.")
    finally:
        db.close()


if __name__ == "__main__":
    seed()
