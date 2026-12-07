import unittest

from research_workspace.features.valuation.domain.stage_selection import forecast_selection_issues


def point(name, *, metric="eps", period="FY2027", parents=(), status="available"):
    return {"id": name, "period_id": period, "metric": metric, "value": 1,
            "status": status, "input_ids": list(parents)}


class ForecastSelectionTests(unittest.TestCase):
    def setUp(self):
        self.selected = {"FY2027": {"eps": "published"}}
        self.normalized = {"points": [point("comparable")], "transformations": [
            {"output_point_id": "comparable", "input_point_ids": ["intermediate"]},
            {"output_point_id": "intermediate", "input_point_ids": ["published"]},
        ]}

    def scenario(self, anchors):
        return {"scenario_paths": [{"scenario": "base", "forecasts": [
            {"period_id": "FY2027", "metric": "eps", "source_anchor_ids": anchors}
        ]}]}

    def test_normalization_preserves_direct_and_transformed_source_ids(self):
        self.assertEqual(forecast_selection_issues("normalized_data", self.normalized, self.selected, None), [])
        direct = {"points": [point("published")]}
        self.assertEqual(forecast_selection_issues("normalized_data", direct, self.selected, None), [])
        linked = {"points": [point("comparable", parents=["published"])]}
        self.assertEqual(forecast_selection_issues("normalized_data", linked, self.selected, None), [])

    def test_matching_id_cannot_hide_wrong_period_metric_or_unavailable_value(self):
        for change in ({"period": "FY2028"}, {"metric": "revenue"}, {"status": "missing"}):
            with self.subTest(change=change):
                broken = {"points": [point("published", **change)]}
                self.assertTrue(forecast_selection_issues("normalized_data", broken, self.selected, None))
        self.normalized["points"][0]["value"] = None
        self.assertTrue(forecast_selection_issues("normalized_data", self.normalized, self.selected, None))

    def test_assumptions_accept_original_or_verified_comparable_anchors(self):
        for anchor in ("published", "comparable"):
            with self.subTest(anchor=anchor):
                self.assertEqual(forecast_selection_issues("assumptions", self.scenario([anchor]), self.selected, self.normalized), [])

    def test_changed_source_missing_anchor_or_missing_forecast_blocks_assumptions(self):
        for data in (self.scenario(["other-provider"]), self.scenario([]), {"scenario_paths": []},
                     {"scenario_paths": [{"scenario": "base", "forecasts": []}]}):
            with self.subTest(data=data):
                self.assertTrue(forecast_selection_issues("assumptions", data, self.selected, self.normalized))

    def test_each_scenario_is_checked_and_cycles_cannot_establish_a_link(self):
        data = self.scenario(["comparable"])
        data["scenario_paths"].append({"scenario": "bull", "forecasts": [
            {"period_id": "FY2027", "metric": "eps", "source_anchor_ids": ["other-provider"]}]})
        self.assertIn("bull", forecast_selection_issues("assumptions", data, self.selected, self.normalized)[0])
        self.normalized["transformations"][1]["input_point_ids"] = ["comparable"]
        self.assertTrue(forecast_selection_issues("normalized_data", self.normalized, self.selected, None))
        self.assertTrue(forecast_selection_issues("assumptions", self.scenario(["comparable"]), self.selected, self.normalized))


if __name__ == "__main__":
    unittest.main()
