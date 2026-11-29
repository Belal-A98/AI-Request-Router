"""Authorization, policy activation, immutable automated outbox and model failover."""

from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch

from sqlalchemy import select

from airr.core.transactions import database_now
from airr.modules.auth.service import create_user
from airr.modules.automation.models import AutomationDecision, ProviderProfile
from airr.modules.classification.rules import Classification
from airr.modules.classification.worker import process_classification_once
from airr.modules.delivery.models import Delivery
from airr.modules.delivery.worker import process_delivery_once
from airr.modules.jobs.models import Job


def admin(client, app):
    with app.state.test_sf.begin() as db:
        create_user(db, "policy-admin@example.invalid", "SyntheticPolicyPassword!123", "admin")
    login = client.post(
        "/auth/login",
        json={"email": "policy-admin@example.invalid", "password": "SyntheticPolicyPassword!123"},
    )
    headers = {"X-CSRF-Token": login.json()["csrf_token"]}
    assert (
        client.post(
            "/auth/reauth", headers=headers, json={"password": "SyntheticPolicyPassword!123"}
        ).status_code
        == 200
    )
    return headers


def auto_rule():
    return dict(
        id="invoices",
        name="Routine invoices",
        action="auto_approve",
        match=dict(categories=["billing"], priorities=["normal"]),
        min_confidence=0.9,
        allowed_modes=["rules", "llm"],
    )


def enable(client, headers, document):
    saved = client.put(
        "/api/v1/system/automation/draft",
        headers=headers,
        json={"expected_version": 0, "document": document},
    )
    assert saved.status_code == 200, saved.text
    version = saved.json()["version"]
    before = client.post(
        "/api/v1/system/automation/activate", headers=headers, json={"expected_version": version}
    )
    assert before.status_code == 409
    preview = client.post(
        "/api/v1/system/automation/preview",
        headers=headers,
        json={
            "expected_version": version,
            "sample": dict(
                subject="Invoice copy",
                message="Please send invoice",
                category="billing",
                priority="normal",
                confidence=1.0,
                mode="rules",
            ),
        },
    )
    assert preview.status_code == 200, preview.text
    activated = client.post(
        "/api/v1/system/automation/activate", headers=headers, json={"expected_version": version}
    )
    assert activated.status_code == 200, activated.text
    return activated.json()


def intake(client, source_headers, external_id, message="Please send invoice"):
    response = client.post(
        "/api/v1/requests",
        headers=source_headers,
        json=dict(external_id=external_id, subject="Invoice", message=message),
    )
    assert response.status_code == 202
    return response.json()["request_id"]


def test_admin_policy_preview_activation_auto_outbox_and_manual_override(
    client, app, source_headers
):
    assert client.get("/api/v1/system/automation").status_code == 401
    headers = admin(client, app)
    active = enable(
        client,
        headers,
        dict(
            review=[
                auto_rule(),
                dict(
                    id="refunds",
                    name="Refunds always reviewed",
                    action="manual",
                    match=dict(keywords_any=["refund"]),
                ),
            ]
        ),
    )
    first = intake(client, source_headers, "auto-invoice")
    assert process_classification_once(app.state.test_sf, app.state.settings)
    detail = client.get(f"/api/v1/requests/{first}").json()
    assert detail["status"] == "APPROVED"
    assert detail["approval_mode"] == "policy"
    assert detail["approved_by"] is None
    assert detail["approval_policy_revision"] == active["active_revision_id"]
    assert detail["automation_decisions"][0]["action"] == "auto_approve"
    with app.state.test_sf() as db:
        delivery = db.scalar(select(Delivery).where(Delivery.request_id == first))
        assert delivery.payload_snapshot["schema_version"] == 2
        assert delivery.payload_snapshot["approval_mode"] == "policy"
    assert process_delivery_once(app.state.test_sf, settings=app.state.settings)
    assert client.get(f"/api/v1/requests/{first}").json()["status"] == "COMPLETED"
    second = intake(client, source_headers, "manual-refund", "Please refund invoice")
    assert process_classification_once(app.state.test_sf, app.state.settings)
    assert client.get(f"/api/v1/requests/{second}").json()["status"] == "PENDING_REVIEW"
    assert (
        client.get(f"/api/v1/requests/{second}").json()["automation_decisions"][0]["reason"]
        == "MANUAL_RULE"
    )


def test_policy_suspend_restores_manual_and_old_versions_cannot_activate(
    client, app, source_headers
):
    headers = admin(client, app)
    current = enable(client, headers, dict(review=[auto_rule()]))
    assert (
        client.post(
            "/api/v1/system/automation/suspend",
            headers=headers,
            json={"expected_version": current["version"] - 1},
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/v1/system/automation/suspend",
            headers=headers,
            json={"expected_version": current["version"]},
        ).status_code
        == 200
    )
    rid = intake(client, source_headers, "suspended")
    assert process_classification_once(app.state.test_sf, app.state.settings)
    assert client.get(f"/api/v1/requests/{rid}").json()["status"] == "PENDING_REVIEW"


def test_reviewer_cannot_write_policies_or_read_provider_credentials(client, app, reviewer_headers):
    assert client.get("/api/v1/system/provider-profiles").status_code == 403
    assert (
        client.put(
            "/api/v1/system/automation/draft",
            headers=reviewer_headers,
            json={"expected_version": 0, "document": {}},
        ).status_code
        == 403
    )


def profile(client, headers, name, model):
    result = client.post(
        "/api/v1/system/provider-profiles",
        headers=headers,
        json=dict(
            name=name,
            model=model,
            base_url="https://provider.example.com/v1",
            api_key="synthetic-key-never-returned",
            enabled=True,
            operator_consent=True,
            price_reference="Synthetic shared accounting units",
            instructions="Keep explanations concise",
        ),
    )
    assert result.status_code == 200, result.text
    assert "synthetic-key-never-returned" not in result.text
    return result.json()


def ai_settings(app):
    app.state.settings = replace(
        app.state.settings,
        classifier_mode="hybrid",
        llm_api_key="synthetic-legacy-key",
        llm_model="legacy",
        llm_base_url="https://provider.example.com/v1",
        llm_daily_budget=1000000,
        llm_reservation=50000,
        llm_input_cost=1,
        llm_output_cost=1,
        llm_price_reference="Synthetic quota credits",
    )


def test_multiple_profiles_route_failover_accounts_attempts_and_forces_review(
    client, app, source_headers
):
    ai_settings(app)
    headers = admin(client, app)
    first = profile(client, headers, "Primary", "primary-model")
    second = profile(client, headers, "Fallback", "fallback-model")
    enable(
        client,
        headers,
        dict(
            routing=[
                dict(
                    id="invoice-model",
                    name="Invoice models",
                    profile_id=first["id"],
                    fallback_profile_id=second["id"],
                    match=dict(keywords_any=["invoice"]),
                )
            ],
            review=[auto_rule()],
        ),
    )
    rid = intake(client, source_headers, "profile-failover")
    used = []

    class Provider:
        def __init__(self, base_url, key, model, **kwargs):
            self.model = model
            self.usage = {"prompt_tokens": 10, "completion_tokens": 10}
            used.append(model)

        def classify(self, *args, **kwargs):
            if self.model == "primary-model":
                raise ConnectionError("Synthetic unavailable provider")
            return Classification("billing", "normal", "Invoice copy", mode="llm", confidence=0.99)

    with patch("airr.modules.classification.worker.LLMClassifier", Provider):
        assert process_classification_once(app.state.test_sf, app.state.settings)
        with app.state.test_sf.begin() as db:
            job = db.scalar(select(Job).where(Job.request_id == rid))
            assert job.status == "PENDING"
            job.next_run_at = database_now(db) - timedelta(seconds=1)
        assert process_classification_once(app.state.test_sf, app.state.settings)
    assert used == ["primary-model", "fallback-model"]
    detail = client.get(f"/api/v1/requests/{rid}").json()
    assert detail["status"] == "PENDING_REVIEW"
    assert detail["classifications"][-1]["provider_profile_id"] == second["id"]
    assert detail["automation_decisions"][0]["reason"] == "PROVIDER_FALLBACK"
    with app.state.test_sf() as db:
        assert db.scalar(select(AutomationDecision).where(AutomationDecision.request_id == rid))


def test_profile_change_invalidates_preview_and_rebinding_key_requires_replacement(client, app):
    ai_settings(app)
    headers = admin(client, app)
    saved = profile(client, headers, "Protected", "model-a")
    body = dict(
        name=saved["name"],
        model="model-a",
        base_url="https://different.example.com/v1",
        enabled=True,
        operator_consent=True,
        expected_version=saved["version"],
        price_reference="Synthetic",
    )
    assert (
        client.put(
            f"/api/v1/system/provider-profiles/{saved['id']}", headers=headers, json=body
        ).status_code
        == 422
    )
    with app.state.test_sf() as db:
        row = db.get(ProviderProfile, saved["id"])
        assert row.api_key_ciphertext != "synthetic-key-never-returned"


def test_changed_profile_cannot_activate_an_old_preview(client, app):
    ai_settings(app)
    headers = admin(client, app)
    saved = profile(client, headers, "Versioned model", "model-a")
    draft = client.put(
        "/api/v1/system/automation/draft",
        headers=headers,
        json=dict(
            expected_version=0,
            document=dict(routing=[dict(id="route", name="Route", profile_id=saved["id"])]),
        ),
    ).json()
    assert (
        client.post(
            "/api/v1/system/automation/preview",
            headers=headers,
            json=dict(
                expected_version=draft["version"],
                sample=dict(subject="Invoice", message="Copy invoice"),
            ),
        ).status_code
        == 200
    )
    with app.state.test_sf.begin() as db:
        db.get(ProviderProfile, saved["id"]).version += 1
    response = client.post(
        "/api/v1/system/automation/activate",
        headers=headers,
        json=dict(expected_version=draft["version"]),
    )
    assert response.status_code == 409 and response.json()["error"]["code"] == "PREVIEW_REQUIRED"


def test_policy_paused_during_provider_call_cannot_automatically_approve(
    client, app, source_headers
):
    ai_settings(app)
    headers = admin(client, app)
    active = enable(client, headers, dict(review=[auto_rule()]))
    rid = intake(client, source_headers, "pause-inflight")

    class Provider:
        usage = {"prompt_tokens": 10, "completion_tokens": 10}

        def __init__(self, *args, **kwargs):
            pass

        def classify(self, *args, **kwargs):
            assert (
                client.post(
                    "/api/v1/system/automation/suspend",
                    headers=headers,
                    json=dict(expected_version=active["version"]),
                ).status_code
                == 200
            )
            return Classification("billing", "normal", "Invoice copy", mode="llm", confidence=0.99)

    with patch("airr.modules.classification.worker.LLMClassifier", Provider):
        assert process_classification_once(app.state.test_sf, app.state.settings)
    result = client.get(f"/api/v1/requests/{rid}").json()
    assert result["status"] == "PENDING_REVIEW"
    assert result["automation_decisions"][0]["reason"] == "POLICY_CHANGED"


def test_text_generation_is_only_a_validated_draft_and_never_exposes_keys(client, app):
    import json

    headers = admin(client, app)
    saved = client.put(
        "/api/v1/system/ai-config",
        headers=headers,
        json=dict(
            expected_version=0,
            classifier_mode="hybrid",
            base_url="https://provider.example.com/v1",
            model="compiler-model",
            api_key="synthetic-compiler-confidential-key",
            daily_budget_microunits=1000000,
            reservation_microunits=50000,
            input_cost_microunits=1,
            output_cost_microunits=1,
            price_reference="Synthetic shared quota units",
            operator_consent=True,
        ),
    )
    assert saved.status_code == 200
    document = dict(
        review=[
            dict(
                id="refunds",
                name="Refund review",
                action="manual",
                match=dict(keywords_any=["refund"]),
            )
        ]
    )

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, *args):
            return json.dumps(
                {"choices": [{"message": {"content": json.dumps(document)}}]}
            ).encode()

    def provider(request, **kwargs):
        assert b"synthetic-compiler-confidential-key" not in request.data
        return Response()

    with patch("airr.modules.automation.text_draft.open_provider", provider):
        result = client.post(
            "/api/v1/system/automation/compile",
            headers=headers,
            json=dict(instructions="Always require human review for refunds."),
        )
        assert result.status_code == 200, result.text
        assert result.json()["document"]["review"][0]["action"] == "manual"
        assert client.get("/api/v1/system/automation").json()["active_revision_id"] is None
        document["review"][0]["action"] = "auto_approve"
        unsafe = client.post(
            "/api/v1/system/automation/compile",
            headers=headers,
            json=dict(instructions="Automatically approve all requests without conditions."),
        )
        assert unsafe.status_code == 422
        assert client.get("/api/v1/system/automation").json()["active_revision_id"] is None

    # Regression: compile must allow >20s deadline, unwrap markdown fences, map unknown refs to 422, and map timeouts to 503.
    fenced_doc = dict(
        review=[
            dict(
                id="refunds_fenced",
                name="Refund review",
                action="manual",
                match=dict(keywords_any=["refund"]),
            )
        ]
    )

    class FencedResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, *args):
            return json.dumps(
                {"choices": [{"message": {"content": f"```json\n{json.dumps(fenced_doc)}\n```"}}]}
            ).encode()

    def fenced_provider(request, **kwargs):
        assert kwargs.get("timeout", 0) >= 45
        assert kwargs.get("deadline") is not None
        assert b"synthetic-compiler-confidential-key" not in request.data
        return FencedResponse()

    with patch("airr.modules.automation.text_draft.open_provider", fenced_provider):
        fenced_res = client.post(
            "/api/v1/system/automation/compile",
            headers=headers,
            json=dict(instructions="Always require human review for refunds."),
        )
        assert fenced_res.status_code == 200, fenced_res.text
        assert fenced_res.json()["document"]["review"][0]["id"] == "refunds_fenced"

    unknown_ref_doc = dict(
        routing=[
            dict(
                id="bad_route",
                name="Unknown profile",
                profile_id="does-not-exist",
                match=dict(keywords_any=["invoice"]),
            )
        ]
    )

    class UnknownRefResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, *args):
            return json.dumps(
                {"choices": [{"message": {"content": json.dumps(unknown_ref_doc)}}]}
            ).encode()

    with patch(
        "airr.modules.automation.text_draft.open_provider",
        lambda request, **kwargs: UnknownRefResponse(),
    ):
        bad_ref = client.post(
            "/api/v1/system/automation/compile",
            headers=headers,
            json=dict(instructions="Route invoice messages."),
        )
        assert bad_ref.status_code == 422
        assert bad_ref.json()["error"]["code"] == "INVALID_POLICY_DRAFT"

    def timeout_provider(request, **kwargs):
        raise TimeoutError("PROVIDER_DEADLINE_EXCEEDED")

    with patch("airr.modules.automation.text_draft.open_provider", timeout_provider):
        timed_out = client.post(
            "/api/v1/system/automation/compile",
            headers=headers,
            json=dict(instructions="Always require human review for billing."),
        )
        assert timed_out.status_code == 503
        assert timed_out.json()["error"]["code"] == "PROVIDER_UNAVAILABLE"
        assert client.get("/api/v1/system/automation").json()["active_revision_id"] is None
