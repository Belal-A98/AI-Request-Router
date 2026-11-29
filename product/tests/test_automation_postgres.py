"""Real restricted-role policy execution on a newly created disposable database."""

import importlib.util
import os
import secrets
from pathlib import Path
from unittest.mock import patch

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select, text
from sqlalchemy.engine import make_url

from airr.config import Settings
from airr.db import make_engine, make_session_factory
from airr.modules.auth.service import create_user
from airr.modules.automation import profiles, service
from airr.modules.automation.schemas import ProfileInput, Sample
from airr.modules.classification.config_service import save_ai_config
from airr.modules.classification.rules import Classification
from airr.modules.classification.worker import process_classification_once
from airr.modules.delivery.models import Delivery
from airr.modules.requests.schemas import Intake
from airr.modules.requests.service import create_request


@pytest.mark.skipif(not os.environ.get("AIRR_PG_TEST_URL"), reason="Requires disposable PostgreSQL")
def test_restricted_roles_can_route_auto_approve_and_charge_profile_probe(monkeypatch):
    import psycopg
    from psycopg import sql
    from sqlalchemy.exc import DBAPIError

    base = make_url(os.environ["AIRR_PG_TEST_URL"])
    assert base.host in {"127.0.0.1", "localhost"} and base.database == "airr_test"
    assert os.environ.get("AIRR_ALLOW_TEST_DB_RESET") == "yes"
    suffix = secrets.token_hex(5)
    name = "airr_test_automation_" + suffix
    url = base.set(database=name)
    credentials = {
        kind: ("airr_policy_" + kind + "_" + suffix, secrets.token_hex(24))
        for kind in ("api", "worker", "retention")
    }
    admin = psycopg.connect(
        base.set(database="postgres", drivername="postgresql").render_as_string(
            hide_password=False
        ),
        autocommit=True,
    )
    engines = []
    created = False
    try:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        created = True
        monkeypatch.setenv("DATABASE_URL", url.render_as_string(hide_password=False))
        product = Path(__file__).resolve().parents[1]
        config = Config(str(product / "alembic.ini"))
        config.set_main_option("script_location", str(product / "alembic"))
        command.upgrade(config, "head")
        spec = importlib.util.spec_from_file_location(
            "policy_provision", product / "scripts/provision_db_roles.py"
        )
        provisioner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(provisioner)
        with psycopg.connect(
            url.set(drivername="postgresql").render_as_string(hide_password=False)
        ) as db:
            provisioner.provision(db, credentials)
        factories = {}
        for kind in ("owner", "api", "worker"):
            role_url = (
                url
                if kind == "owner"
                else url.set(username=credentials[kind][0], password=credentials[kind][1])
            )
            engine = make_engine(role_url.render_as_string(hide_password=False))
            engines.append(engine)
            factories[kind] = make_session_factory(engine)
        settings = Settings(
            source_key="synthetic-policy-source-0123456789",
            reviewer_key="synthetic-policy-review-9876543210",
            db_url=url.render_as_string(hide_password=False),
            environment="test",
            cookie_secure=False,
        )
        with factories["owner"].begin() as db:
            owner = create_user(db, "owner@policy.invalid", "SyntheticOwnerPassword123!", "admin")
            owner_id = owner.id
        save_ai_config(
            factories["owner"],
            settings,
            expected_version=0,
            classifier_mode="hybrid",
            base_url="https://provider.example.com/v1",
            model="legacy",
            allow_private_endpoint=False,
            api_key="synthetic-global-key",
            clear_api_key=False,
            daily_budget_microunits=100000,
            reservation_microunits=50000,
            input_cost_microunits=1,
            output_cost_microunits=1,
            price_reference="Synthetic credits",
            operator_consent=True,
            actor_id=owner_id,
            trace_id=None,
        )
        profile = profiles.save_profile(
            factories["api"],
            settings,
            ProfileInput(
                name="Restricted profile",
                model="profile-model",
                base_url="https://provider.example.com/v1",
                enabled=True,
                operator_consent=True,
                api_key="synthetic-profile-key",
                price_reference="Synthetic credits",
            ),
            owner_id,
        )
        draft = service.save(
            factories["api"],
            settings,
            0,
            dict(
                routing=[dict(id="default-model", name="Default", profile_id=profile["id"])],
                review=[
                    dict(
                        id="routine",
                        name="Routine",
                        action="auto_approve",
                        match=dict(categories=["billing"], priorities=["normal"]),
                    )
                ],
            ),
            owner_id,
        )
        service.preview(
            factories["api"],
            settings,
            draft["version"],
            Sample(
                subject="Invoice",
                message="Copy invoice",
                category="billing",
                priority="normal",
                confidence=0.99,
            ),
            owner_id,
        )
        service.activate(factories["api"], settings, draft["version"], owner_id)
        request = create_request(
            factories["owner"],
            Intake(external_id="restricted-auto", subject="Invoice", message="Copy invoice"),
            dedupe_key=settings.dedupe_key,
        )

        class Provider:
            usage = {"prompt_tokens": 10, "completion_tokens": 10}

            def __init__(self, *args, **kwargs):
                pass

            def classify(self, *args, **kwargs):
                return Classification(
                    "billing", "normal", "Invoice request", mode="llm", confidence=0.99
                )

        with patch("airr.modules.classification.worker.LLMClassifier", Provider):
            assert process_classification_once(factories["worker"], settings)
        with factories["owner"]() as db:
            delivery = db.scalar(
                select(Delivery).where(Delivery.request_id == request["request_id"])
            )
            assert delivery is not None and delivery.payload_snapshot["approval_mode"] == "policy"
        with factories["api"].begin() as db:
            assert (
                db.scalar(
                    text("SELECT public.airr_charge_profile_probe(:id,:version,1)"),
                    dict(id=profile["id"], version=profile["version"]),
                )
                == 1
            )
            assert (
                db.scalar(
                    text("SELECT public.airr_charge_profile_probe(:id,:version,1)"),
                    dict(id=profile["id"], version=profile["version"]),
                )
                == 0
            )
        for kind, statement in [
            ("worker", "UPDATE automation_config SET version=version+1"),
            ("worker", "UPDATE provider_profiles SET enabled=false"),
            ("api", "UPDATE policy_revisions SET actor_id='forged'"),
            ("api", "UPDATE provider_budget_buckets SET used_microunits=0"),
        ]:
            with pytest.raises(DBAPIError), factories[kind].begin() as db:
                db.execute(text(statement))
    finally:
        for engine in engines:
            engine.dispose()
        if created:
            assert name.startswith("airr_test_automation_") and name != base.database
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
        for role, _ in credentials.values():
            if admin.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone():
                admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
        admin.close()
