"""Visual review proposals retain types, provenance and the published-data gate."""

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from contextlib import contextmanager

from research_workspace.features.valuation.domain.review_tables import review_value_issues, tables_for_stage, validate_review_values
from research_workspace.features.valuation.domain.stage_evidence import forecast
from research_workspace.features.valuation.domain.stages import StageWorkflow
from research_workspace.features.valuation.domain.workspace import Workspace
from research_workspace.features.valuation.domain.stage_evidence import digest
from research_workspace.features.valuation.paths import RESOURCE_ROOT
from research_workspace.features.valuation.tests.fixtures import incomplete_forecast, saved_company, service_output


@contextmanager
def local_workflow():
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary).resolve()
        saved_company(root)
        workspace = Workspace(root)
        record = workspace.create("EXAMPLE")
        yield root, workspace, record, StageWorkflow(workspace)


def stage(service="companyMetaService", sid="company_metadata", data=None, submitted=None):
    return {"id": sid, "service": service, "review": {"customization": {}, "selections": {}},
            "forecast": None, "output": {"data": {"data": data or {}}},
            "input": {"data": submitted} if submitted else None}


def forecast_stage():
    result = stage("forecastService", "forecasts")
    result["forecast"] = {"periods": [{"id": "FY2027"}], "candidates": [], "suggestions": [
        {"id": "actual-derived-point", "period": "FY2027", "metric": "eps", "numericValue": 5.5,
         "origin": "derived", "eligible": False}
    ]}
    result["reviewTables"] = []
    return result


class ReviewTableTests(unittest.TestCase):
    def test_identity_is_visible_but_not_editable_and_defaults_are_labelled(self):
        document = service_output("companyMetaService")
        view = stage(data=document["data"])
        view["reviewTables"] = tables_for_stage(RESOURCE_ROOT, view)
        rows = {row["id"]: row for table in view["reviewTables"] for row in table["rows"]}
        self.assertEqual(rows["output:/data/security/ticker"]["original"], "EXAMPLE")
        self.assertFalse(rows["output:/data/security/ticker"]["editable"])
        control = rows["input:/options/forecast_fiscal_years"]
        self.assertEqual(control["original"], 5)
        self.assertEqual(control["originalOrigin"], "Service default")
        self.assertEqual(control["constraints"]["maximum"], 5)
        with self.assertRaisesRegex(ValueError, "read-only"):
            validate_review_values(view, {"review_values": {"output:/data/security/ticker": {"mode": "manual", "value": "OTHER"}}})

    def test_input_contracts_reject_wrong_types_ranges_and_unexpected_rows(self):
        view = stage()
        view["reviewTables"] = tables_for_stage(RESOURCE_ROOT, view)
        for row_id, value in [("input:/options/forecast_fiscal_years", True),
                              ("input:/options/forecast_fiscal_years", 6),
                              ("input:/options/include_business_profile", "true"),
                              ("input:/options/credential_file_path", ".env.local")]:
            with self.subTest(row_id=row_id, value=value), self.assertRaises(ValueError):
                validate_review_values(view, {"review_values": {row_id: {"mode": "manual", "value": value}}})
        validate_review_values(view, {"review_values": {"input:/options/include_business_profile": {"mode": "manual", "value": False}}})

    def test_dates_are_checked_against_the_calendar(self):
        data = {"fiscal_calendar": {"future_fiscal_years": [{"id": "FY2027", "end_date": "2027-09-02"}]}}
        view = stage(data=data)
        view["reviewTables"] = tables_for_stage(RESOURCE_ROOT, view)
        row = next(row for table in view["reviewTables"] for row in table["rows"] if row["path"].endswith("/end_date"))
        for value in ["2027-02-30", "2027-13-01", "September 2"]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_review_values(view, {"review_values": {row["id"]: {"mode": "manual", "value": value}}})
        validate_review_values(view, {"review_values": {row["id"]: {"mode": "manual", "value": "2027-09-01"}}})

    def test_manual_forecast_types_and_conflicts_do_not_create_published_coverage(self):
        view = forecast_stage()
        eps = {"review_values": {"forecast:FY2027:eps": {"mode": "manual", "value": -2.5}}}
        validate_review_values(view, eps)
        view["review"]["customization"] = eps
        self.assertTrue(any("published" in issue for issue in review_value_issues(view)))
        for metric, value in [("eps", float("inf")), ("eps", "5"), ("eps", True), ("revenue", -1)]:
            with self.subTest(metric=metric, value=value), self.assertRaises(ValueError):
                validate_review_values(view, {"review_values": {"forecast:FY2027:" + metric: {"mode": "manual", "value": value}}})
        with self.assertRaisesRegex(ValueError, "not both"):
            validate_review_values(view, eps, selections={"FY2027": {"eps": "published-point"}})
        validate_review_values(view, eps, selections={})

    def test_suggestions_must_match_an_existing_point_and_never_become_published(self):
        view = forecast_stage()
        proposal = {"mode": "suggested", "value": 5.5, "option_id": "actual-derived-point"}
        custom = {"review_values": {"forecast:FY2027:eps": proposal}}
        validate_review_values(view, custom)
        for change in [{"value": 999}, {"option_id": "made-up-point"}]:
            invalid = copy.deepcopy(custom)
            invalid["review_values"]["forecast:FY2027:eps"].update(change)
            with self.assertRaises(ValueError):
                validate_review_values(view, invalid)
        view["review"]["customization"] = custom
        self.assertTrue(review_value_issues(view))

    def test_rerun_can_resolve_a_proposal_without_overwriting_original_evidence(self):
        view = stage(data={"fiscal_calendar": {"year_end_rule": "Original rule"}})
        view["reviewTables"] = tables_for_stage(RESOURCE_ROOT, view)
        key = "output:/data/fiscal_calendar/year_end_rule"
        view["review"]["customization"] = {"review_values": {key: {"mode": "manual", "value": "Corrected rule"}}}
        self.assertTrue(review_value_issues(view))
        self.assertEqual(view["output"]["data"]["data"]["fiscal_calendar"]["year_end_rule"], "Original rule")
        revised = copy.deepcopy(view)
        revised["output"]["data"]["data"]["fiscal_calendar"]["year_end_rule"] = "Corrected rule"
        revised["reviewTables"] = tables_for_stage(RESOURCE_ROOT, revised)
        self.assertEqual(review_value_issues(revised), [])
        self.assertEqual(view["output"]["data"]["data"]["fiscal_calendar"]["year_end_rule"], "Original rule")

    def test_projection_preserves_raw_numeric_units_scale_and_source_times(self):
        point = {"id": "published", "metric": "revenue", "value": 12.5, "scale": 1000000000,
                 "unit": "currency", "currency": "USD", "period_id": "FY2027", "origin": "published_estimate",
                 "status": "available", "source_ids": ["source"], "security_id": "security"}
        artifact = {"data": {"data": {"security_id": "security", "points": [point], "periods": [],
                    "provider_audit": [{"provider_id": "provider", "source_ids": ["source"]}], "coverage": {}},
                    "sources": [{"id": "source", "provider": "Publisher", "accessed_at": "2026-12-01T10:00:00Z"}]}}
        projected = forecast(artifact, {"providerMatrix": []})["candidates"][0]
        self.assertEqual(projected["numericValue"], 12.5)
        self.assertEqual(projected["scale"], 1000000000)
        self.assertEqual(projected["currency"], "USD")
        self.assertEqual(projected["providerIds"], ["provider"])
        self.assertEqual(projected["asOf"], "2026-12-01T10:00:00Z")

    def test_calculated_suggestions_keep_the_original_formula_and_inputs(self):
        point = {"id": "calculated", "metric": "eps", "value": 7.5, "unit": "currency_per_share",
                 "currency": "USD", "period_id": "FY2029", "origin": "derived", "status": "available",
                 "source_ids": [], "security_id": "security", "formula_id": "eps_from_net_income",
                 "input_ids": ["net_income", "diluted_shares"], "rationale": "Saved model calculation."}
        artifact = {"data": {"data": {"security_id": "security", "points": [point], "periods": [], "coverage": {}}, "sources": []}}
        projected = forecast(artifact, {"providerMatrix": []})
        self.assertEqual(projected["candidates"], [])
        suggestion = projected["suggestions"][0]
        self.assertFalse(suggestion["eligible"])
        self.assertEqual(suggestion["formulaId"], "eps_from_net_income")
        self.assertEqual(suggestion["inputIds"], ["net_income", "diluted_shares"])
        self.assertEqual(suggestion["rationale"], "Saved model calculation.")

    def test_malformed_proposals_are_rejected_before_review_state_is_written(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            (root / "StockValution").mkdir()
            workspace = Workspace(root)
            record = workspace.create("EXAMPLE")
            flow = StageWorkflow(workspace)
            initial = flow.snapshot(record["id"])
            with self.assertRaises(ValueError):
                flow.update(record["id"], "company_metadata", "save", initial["revision"],
                            customization={"review_values": {"input:/options/include_business_profile": {"mode": "manual", "value": "bad"}}})
            current = flow.snapshot(record["id"])
            self.assertEqual(current["revision"], initial["revision"])
            self.assertFalse((flow.directory(record) / "state.json").exists())

    def test_new_forecast_result_accepts_post_result_source_selection_and_manual_revert(self):
        with local_workflow() as (root, workspace, record, flow):
            def current(sid):
                return next(item for item in flow.snapshot(record["id"])["stages"] if item["id"] == sid)
            def update(sid, action, **values):
                return flow.update(record["id"], sid, action, flow.snapshot(record["id"])["revision"], **values)
            update("company_metadata", "approve")
            update("forecasts", "run")
            job = current("forecasts")["job"]
            folder = (root / job["path"]).parent
            metadata = root / current("company_metadata")["output"]["path"]
            request = json.loads((RESOURCE_ROOT / "services/forecastService/examples/input.json").read_text())
            request.update(run_id=job["run_id"], as_of=job["as_of"])
            request["inputs"]["company_metadata"].update(path=os.path.relpath(metadata, folder), content_hash=digest(metadata))
            result = incomplete_forecast()
            result.update(run_id=job["run_id"], as_of=job["as_of"], artifacts=[])
            (folder / "input.json").write_text(json.dumps(request))
            (folder / "output.json").write_text(json.dumps(result))
            before = current("forecasts")
            self.assertEqual(before["job"]["status"], "completed")
            selected = next(point for point in before["forecast"]["candidates"] if point["period"] == "FY2027" and point["metric"] == "eps" and point["eligible"])
            choices = {"FY2027": {"eps": selected["id"]}}
            update("forecasts", "save", selections=choices)
            self.assertEqual(current("forecasts")["job"]["status"], "completed")
            update("forecasts", "save", selections={}, customization={"review_values": {"forecast:FY2027:eps": {"mode": "manual", "value": 8}}})
            self.assertTrue(current("forecasts")["review"]["invalidated"])
            update("forecasts", "save", selections=choices, customization={})
            restored = current("forecasts")
            self.assertEqual(restored["job"]["status"], "completed")
            self.assertFalse(restored["review"]["invalidated"])
            self.assertEqual(restored["output"]["hash"], before["output"]["hash"])
            self.assertFalse(restored["canApprove"], "Other missing future published cells still block approval.")

    def test_clearing_proposal_restores_cached_evidence_without_clearing_raw_invalidation(self):
        with local_workflow() as (root, workspace, record, flow):
            def update(customization):
                return flow.update(record["id"], "company_metadata", "save", flow.snapshot(record["id"])["revision"], customization=customization)
            proposal = {"review_values": {"output:/data/fiscal_calendar/year_end_rule": {"mode": "manual", "value": "Please verify this replacement."}}}
            update(proposal)
            restored = update({})
            company = next(item for item in restored["stages"] if item["id"] == "company_metadata")
            self.assertFalse(company["review"]["invalidated"])
            self.assertTrue(company["canApprove"])
            update(proposal)
            update({**proposal, "extra_research": "Check another official source."})
            changed = update({"extra_research": "Check another official source."})
            company = next(item for item in changed["stages"] if item["id"] == "company_metadata")
            self.assertTrue(company["review"]["invalidated"])
            self.assertFalse(company["canApprove"])


if __name__ == "__main__":
    unittest.main()
