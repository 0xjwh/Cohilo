"""Exercise the same local JSON commands used by the chat agent."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


from research_workspace.paths import ROOT
from research_workspace.features.hub.domain.taxonomy import LEVELS, display_label, make_path, normalize_groups
from research_workspace.features.hub.domain.library import Library, item_id


APP = Path(__file__).resolve().parents[1]
EXAMPLE = APP / "examples" / "capture.json"


class HubWorkflowTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = self.root / "library"
        self.inbox = self.root / "inbox"
        self.inbox.mkdir()

    def capture_input(self, slug=None, tags=None):
        capture = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        if slug is not None:
            capture["source"]["url"] = f"https://example.org/items/{slug}"
        if tags is not None:
            capture["suggested_tags"] = tags
        return capture

    def invoke(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "research_workspace.features.hub.tools.hub", "--store", str(self.store),
             *map(str, args)],
            cwd=self.root,
            env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"},
            capture_output=True, encoding="utf-8",
        )

    def write_request(self, payload, filename="request.json"):
        request = self.inbox / filename
        request.write_text(json.dumps(payload), encoding="utf-8")
        return request

    def command(self, action, payload, *args, reject=False):
        result = self.invoke(action, self.write_request(payload), *args)
        if reject:
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue((result.stderr + result.stdout).strip(), "expected a diagnostic")
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def review(self, item, **changes):
        return self.command("review", {
            "id": item["id"], "expected_revision": item["revision"], **changes,
        })

    def test_attachment_and_unreviewed_metadata_travel_with_record(self):
        capture = self.capture_input()
        attachment = self.inbox / "source-notes.txt"
        content = b"Notes supplied with this synthetic source.\n"
        attachment.write_bytes(content)
        capture["attachments"].append({
            "name": attachment.name, "kind": "document", "url": None,
            "local_file": attachment.name, "status": "available", "note": None,
        })
        record = self.command("capture", capture)
        attachment.unlink()

        self.assertIsNone(record["reviewed_tags"])
        self.assertIsNone(record["weight"])
        self.assertIsNone(record["weight_reason"])
        self.assertEqual(record["source"]["text"], capture["source"]["text"])
        self.assertEqual(record["suggested_tags"], normalize_groups(capture["suggested_tags"]))
        self.assertEqual(record["summary"], capture["summary"])
        stored = next(a for a in record["attachments"] if a["name"] == attachment.name)
        self.assertNotIn("local_file", stored)
        blob = Path(stored["blob_path"])
        self.assertFalse(blob.is_absolute())
        self.assertEqual((self.store / blob).read_bytes(), content)
        self.assertEqual(stored["sha256"], hashlib.sha256(content).hexdigest())
        for linked in capture["attachments"][:-1]:
            with self.subTest(name=linked["name"]):
                saved = next(a for a in record["attachments"] if a["name"] == linked["name"])
                self.assertEqual(saved["url"], linked["url"])
                self.assertEqual(saved["note"], linked["note"])
                self.assertIsNone(saved["blob_path"])
        self.store = self.store.rename(self.root / "relocated-library")
        found = self.command("search", {"tags": [record["suggested_tags"]["domain"][0].swapcase()]})
        self.assertEqual(found["items"], [record])
        self.assertEqual((self.store / blob).read_bytes(), content)
        self.assertEqual(self.command("search", {"reviewed_only": True})["count"], 0)
        other = self.capture_input("unrelated", ["Sport", "Swimming", "Pool", "Sprints", "Starts"])
        attachment.write_text("Private notes on a different topic.", encoding="utf-8")
        other["attachments"] = [capture["attachments"][-1]]
        unrelated = self.command("capture", other)
        query = self.write_request({"tags": record["suggested_tags"]["domain"]})
        export = self.root / "delivery"
        result = self.invoke("export", query, export)
        self.assertEqual(result.returncode, 0, result.stderr)
        export = export.rename(self.root / "moved-delivery")
        bundle = json.loads((export / "bundle.json").read_text(encoding="utf-8"))
        self.assertEqual(bundle["items"], [record])
        self.assertEqual((export / blob).read_bytes(), content)
        self.assertFalse((export / unrelated["attachments"][0]["blob_path"]).exists())

    def test_review_edits_survive_duplicate_capture_and_stale_review(self):
        capture = self.capture_input()
        item = self.command("capture", capture)
        self.assertEqual(self.command("capture", capture), item)
        accepted = self.review(item, tags="accept", weight=2, reason="Matches my experience.")
        self.assertEqual(accepted["reviewed_tags"], normalize_groups(capture["suggested_tags"]))
        self.assertEqual((accepted["weight"], accepted["weight_reason"]), (2, "Matches my experience."))
        self.assertEqual(accepted["revision"], item["revision"] + 1)
        edited_tags = {**capture["suggested_tags"], "focus": ["My edited focus"]}
        edited = self.review(accepted, tags=edited_tags, weight=-2, reason="I now disagree.")
        self.assertEqual(edited["suggested_tags"], normalize_groups(capture["suggested_tags"]))
        self.assertEqual(edited["reviewed_tags"], normalize_groups(edited_tags))
        self.assertEqual(edited["weight"], -2)
        self.command("review", {"id": item["id"], "expected_revision": accepted["revision"],
                                "weight": 1}, reject=True)
        self.assertEqual(self.command("capture", capture), edited)
        later_visit = {**capture, "source": {**capture["source"], "accessed_at": "2026-11-29T10:28:11Z"}}
        self.assertEqual(self.command("capture", later_visit), edited)
        changed_capture = {**capture, "source": {**capture["source"], "text": "Changed source text."}}
        self.command("capture", changed_capture, reject=True)
        self.assertEqual(self.command("search", {"tags": edited_tags["focus"], "reviewed_only": True})["items"], [edited])
        self.assertEqual(self.command("search", {"tags": capture["suggested_tags"]["focus"]})["count"], 0)
        cleared = self.review(edited, weight=None)
        self.assertIsNone(cleared["weight"])
        self.assertIsNone(cleared["weight_reason"])
        self.assertEqual(cleared["reviewed_tags"], normalize_groups(edited_tags))

    def test_explicit_source_update_preserves_the_reviewed_original(self):
        capture = self.capture_input()
        original_file = self.inbox / "notes.txt"
        original_file.write_bytes(b"Initial notes")
        capture["attachments"].append({
            "name": "Initial notes", "kind": "document", "url": None,
            "local_file": original_file.name, "status": "available", "note": None,
        })
        initial = self.command("capture", capture)
        reviewed = self.review(initial, tags="accept", weight=2, reason="My initial assessment.")
        revision = reviewed["revision"]
        original_file.unlink()

        tally = self.inbox / "weekly-tally.txt"
        tally.write_bytes(b"Corrected total: 40 packets")
        capture["attachments"] = [{
            **capture["attachments"][0], "status": "available", "local_file": tally.name, "note": None,
        }]
        capture["source"].update(text="Our corrected tally is 40 packets.", limitations=[])
        capture["summary"] = "The library now reports 40 packets."
        updated = self.command("capture", capture, "--update-revision", revision)
        self.assertEqual((updated["id"], updated["revision"]), (initial["id"], revision + 1))
        self.assertEqual(updated["source"], capture["source"])
        self.assertEqual(updated["summary"], capture["summary"])
        for key in ("reviewed_tags", "weight", "weight_reason"):
            self.assertIsNone(updated[key])
        self.assertEqual((self.store / updated["attachments"][0]["blob_path"]).read_bytes(), tally.read_bytes())
        self.assertEqual((self.store / reviewed["attachments"][-1]["blob_path"]).read_bytes(), b"Initial notes")
        historic = self.store / "records" / reviewed["id"] / f"{revision}.json"
        self.assertEqual(json.loads(historic.read_text(encoding="utf-8")), reviewed)
        self.command("capture", capture, "--update-revision", revision, reject=True)
        self.assertEqual(self.command("capture", capture, "--update-revision", updated["revision"]), updated)
        self.assertEqual(self.command("search", {})["items"], [updated])

    def test_failed_capture_leaves_no_searchable_item(self):
        base = self.capture_input()
        cases = [
            {"suggested_tags": [base["suggested_tags"][level][0] for level in LEVELS][:4]},
            {"suggested_tags": [*[base["suggested_tags"][level][0] for level in LEVELS], "Another level"]},
            {"suggested_tags": ["  ", *[base["suggested_tags"][level][0] for level in LEVELS][1:]]},
            {"suggested_tags": {"domain": {"label": "A", "subject": {"label": "Skipped field"}}}},
            {"suggested_tags": {**base["suggested_tags"], "unexpected": "value"}},
            {"source": {**base["source"], "text": "  \n "}},
            {"source": {**base["source"], "coverage": "partial", "limitations": []}},
            {"source": {**base["source"], "accessed_at": "yesterday"}},
            {"source": {**base["source"], "url": "not a link"}},
            {"attachments": [{"name": "missing.txt", "kind": "document", "url": None,
                              "local_file": "missing.txt", "status": "available", "note": None}]},
        ]
        for change in cases:
            with self.subTest(change=change):
                self.command("capture", {**base, **change}, reject=True)
        self.assertEqual(self.command("search", {})["items"], [])
        partial = {**base["source"], "coverage": "partial",
                   "limitations": ["User supplied only the opening section."]}
        saved = self.command("capture", {**base, "source": partial})
        self.assertEqual(saved["source"]["limitations"], partial["limitations"])

    def test_invalid_reviews_do_not_change_record(self):
        item = self.command("capture", self.capture_input())
        for update in ({}, {"reason": "No weight supplied"}, {"weight": True},
                       {"weight": 3}, {"tags": ["Only one level"]}):
            with self.subTest(update=update):
                self.command("review", {"id": item["id"], "expected_revision": item["revision"],
                                        **update}, reject=True)
        self.assertEqual(self.command("search", {})["items"], [item])

    def test_concurrent_reviews_require_current_revision(self):
        item = self.command("capture", self.capture_input())
        reviews = [
            self.write_request(
                {"id": item["id"], "expected_revision": item["revision"], "weight": weight},
                f"review-{weight}.json",
            )
            for weight in [-2, 2]
        ]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda request: self.invoke("review", request), reviews))
        successes = [result for result in results if result.returncode == 0]
        self.assertEqual(len(successes), 1, [result.stderr for result in results])
        winner = json.loads(successes[0].stdout)
        self.assertEqual(winner["revision"], item["revision"] + 1)
        self.assertEqual(self.command("search", {})["items"], [winner])

    def test_search_orders_by_label_matches_then_weight(self):
        tags = ["Science", "Ecology", "Coasts", "Birds", "Nest counts"]
        related = ["Science", "Astronomy", "Planets", "Mars", "Polar ice"]
        high = self.review(self.command("capture", self.capture_input("high", tags)), weight=2)
        low = self.review(self.command("capture", self.capture_input("low", tags)), weight=-2)
        broad = self.review(self.command("capture", self.capture_input("broad", related)), weight=1)
        query = {"tags": ["science", "NEST COUNTS"]}
        self.assertEqual(self.command("search", query)["items"], [high, low])
        any_match = self.command("search", {**query, "match": "any"})
        self.assertEqual(any_match["items"], [high, low, broad])
        self.assertEqual(any_match["count"], 3)
        self.assertEqual(self.command("search", {"tags": ["count"]})["items"], [])
        self.assertEqual(self.command("search", {"reviewed_only": True})["items"], [])

    def test_search_returns_all_matching_items(self):
        expected = []
        for index in range(26):
            capture = self.capture_input(f"page-{index}")
            expected.append(self.command("capture", capture)["id"])
        bundle = self.command("search", {"tags": capture["suggested_tags"]["domain"]})
        self.assertEqual(bundle["count"], len(expected))
        self.assertEqual([item["id"] for item in bundle["items"]], sorted(expected))

    def test_level_catalog_counts_and_compatible_positional_filters(self):
        library = Library(self.store)
        initial = library.tags()
        self.assertEqual(initial["levels"], list(LEVELS))
        self.assertEqual(initial["tags_by_level"], {level: [] for level in LEVELS})
        left = ["Science", "Water", "Rivers", "Flows", "Seasonality"]
        right = ["Finance", "Water", "Markets", "Price", "Seasonality"]
        a = self.command("capture", self.capture_input("river", left))
        b = self.command("capture", self.capture_input("market", make_path(right)))
        self.assertEqual(a["schema_version"], "4.0")
        self.assertEqual(a["suggested_tags"], make_path(left))
        self.assertEqual(self.command("search", {"tags": ["Water", "Seasonality"]})["count"], 2)
        prefix = {"path": [" SCIENCE ", "water"], "tags": ["Seasonality"]}
        self.assertEqual(self.command("search", prefix)["items"], [a])
        self.assertEqual(self.command("search", {"path": ["Water"]})["count"], 0)
        edited = self.review(a, tags=right)
        self.assertEqual(edited["reviewed_tags"], make_path(right))
        self.assertEqual(edited["suggested_tags"], make_path(left))
        self.assertEqual(self.command("search", prefix)["count"], 0)
        catalog = library.tags()["tags_by_level"]
        for level, label in zip(LEVELS, right):
            self.assertEqual(catalog[level], [{"label": label.upper(), "count": 2}])
        found = self.command("search", {"path": right, "reviewed_only": True})
        self.assertEqual(found["items"], [edited])
        self.assertEqual(self.command("search", {"path": right})["count"], 2)
        self.assertIsNone(b["reviewed_tags"])

    def test_legacy_files_validate_migrate_and_retain_their_original_bytes(self):
        library = Library(self.store)
        payload = self.capture_input()
        original_path = [payload["suggested_tags"][level][0] for level in LEVELS]
        reviewed_path = [*original_path[:4], "Packets taken"]
        identity = item_id(payload["source"]["url"])
        directory = self.store / "records" / identity
        directory.mkdir(parents=True)
        v1 = {**payload, "id": identity, "schema_version": "1.0", "revision": 1,
              "suggested_tags": original_path, "reviewed_tags": reviewed_path,
              "weight": 1, "weight_reason": "Plausible", "attachments": []}
        original = directory / "1.json"
        first_bytes = json.dumps(v1, indent=4).encode()
        original.write_bytes(first_bytes)
        normalized = library.revision(identity, 1)
        self.assertEqual(normalized["suggested_tags"], make_path(original_path))
        self.assertEqual(normalized["reviewed_tags"], make_path(reviewed_path))
        self.assertEqual(normalized["schema_version"], "4.0")
        self.assertEqual(library.search({"path": reviewed_path})["items"], [normalized])
        self.assertFalse((directory / "2.json").exists())
        upgraded = library.upgrade(identity)
        self.assertEqual(upgraded, {**normalized, "revision": 2})
        self.assertEqual(library.upgrade(identity), upgraded)
        self.assertEqual(json.loads((directory / "2.json").read_text()), upgraded)
        self.assertFalse((directory / "3.json").exists())
        self.assertEqual(original.read_bytes(), first_bytes)
        self.assertEqual(library.revision(identity, 1), normalized)
        corrupt = {**v1, "reviewed_tags": reviewed_path[:-1]}
        original.write_text(json.dumps(corrupt))
        with self.assertRaisesRegex(ValueError, "Invalid v1/record"):
            library.revision(identity, 1)

    def test_multiple_independent_values_at_all_levels_and_filter_logic(self):
        groups = {
            "domain": ["Finance", "Technology"],
            "field": ["Digital assets", "Computing"],
            "subject": ["Bitcoin", "Protocols"],
            "topic": ["On-chain analysis", "Consensus"],
            "focus": ["Realized price crossovers", "Fees"],
        }
        library = Library(self.store)
        item = library.capture(self.capture_input("groups", groups), self.inbox)
        self.assertEqual(item["suggested_tags"], normalize_groups(groups))
        filters = {"domain": ["Technology", "Arts"], "subject": ["Bitcoin"], "topic": ["Consensus"]}
        self.assertEqual(library.search({"level_tags": filters})["items"], [item])
        self.assertEqual(library.search({"level_tags": {**filters, "field": ["Biology"]}})["items"], [])
        self.assertEqual(library.search({"level_tags": {"subject": ["Fees"]}})["items"], [])
        self.assertEqual(library.search({"path": ["Technology", "Digital assets"],
                                         "tags": ["Fees", "Bitcoin"]})["items"], [item])
        self.assertEqual(library.search({"path": ["Technology"], "level_tags": {"domain": ["Arts"]}})["items"], [])
        self.assertEqual(library.search({"level_tags": {"domain": []}})["items"], [item])
        catalog = library.tags()
        self.assertEqual(set(catalog), {"levels", "tags_by_level", "all_tags"})
        for level, labels in groups.items():
            counts = {entry["label"]: entry["count"] for entry in catalog["tags_by_level"][level]}
            for label in labels:
                self.assertEqual(counts[label.upper()], 1)
        reviewed = self.review(item, tags="accept", weight=-1)
        self.assertEqual(reviewed["reviewed_tags"], normalize_groups(groups))
        edited_groups = {**groups, "field": ["Ecology"], "focus": ["Seed collection", "Planting"]}
        edited = self.review(reviewed, tags=edited_groups)
        self.assertEqual(edited["reviewed_tags"], normalize_groups(edited_groups))
        self.assertEqual(edited["suggested_tags"], normalize_groups(groups))
        self.assertEqual(edited["weight"], -1)
        self.assertEqual(library.search({"tags": ["Fees"]})["items"], [])
        self.assertEqual(library.search({"level_tags": {"focus": ["Planting"], "topic": ["Consensus"]}})["items"], [edited])

    def test_rejects_blank_missing_and_duplicate_tags_within_a_level(self):
        library = Library(self.store)
        base = make_path(["Finance", "Energy costs", "Oil", "Transport", "Rail"])
        repeated = {**base, "field": ["Energy costs", " energy   COSTS "]}
        missing = {key: value for key, value in base.items() if key != "topic"}
        for malformed in (repeated, missing, {**base, "domain": []}, {**base, "topic": ["  "]}):
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                library.capture(self.capture_input("invalid", malformed), self.inbox)
        original = library.capture(self.capture_input("spaces", {**base, "field": [" Energy   costs "]}), self.inbox)
        self.assertEqual(original["suggested_tags"], base)
        with self.assertRaises(ValueError):
            library.review({"id": original["id"], "expected_revision": 1, "tags": repeated})
        self.assertEqual(library.latest(original["id"]), original)
        for bad in ({"tags": ["Foo", " foo "]}, {"level_tags": {"field": ["Foo", "foo"]}},
                    {"level_tags": {"author": ["Someone"]}}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                library.search(bad)

    def test_all_tags_lists_only_active_usage_and_counts_distinct_records(self):
        lib = Library(self.store)
        self.assertEqual(lib.tags()["all_tags"], [])
        def save(key, values):
            return lib.capture(self.capture_input(key, make_path(values)), self.inbox)

        first = save("first", ["Finance", "Markets", "Bitcoin", "bitcoin", "Costs"])
        second = save("second", ["Finance", "bitcoin", "Ethereum", "Fees", "Costs"])
        self.assertEqual(first["suggested_tags"]["subject"], ["BITCOIN"])
        inventory = lib.tags()["all_tags"]
        self.assertEqual([t["label"] for t in inventory], sorted(t["label"] for t in inventory))
        actual = {t["label"]: t for t in inventory}
        self.assertEqual(actual["BITCOIN"], {"label": "BITCOIN", "levels": ["field", "subject", "topic"], "count": 2})
        self.assertNotIn("TRANSACTION FEES", actual)
        revised = self.review(second, tags={**second["suggested_tags"], "field": ["power systems"]})
        listed = {t["label"]: t for t in lib.tags()["all_tags"]}
        self.assertEqual(listed["BITCOIN"], {"label": "BITCOIN", "levels": ["subject", "topic"], "count": 1})
        self.assertEqual(listed["POWER SYSTEMS"], {"label": "POWER SYSTEMS", "levels": ["field"], "count": 1})
        self.assertEqual(revised["reviewed_tags"]["field"], ["POWER SYSTEMS"])

    def test_case_normalization_in_old_views_and_new_revisions_preserves_source(self):
        lib = Library(self.store)
        raw = self.capture_input("spelling")
        raw["suggested_tags"]["subject"] = ["große Straße", "比特币", "cafe\u0301", "I\u0307zmir"]
        subjects = ["GROSSE STRASSE", "比特币", "CAFÉ", "İZMIR"]
        self.assertEqual([display_label(label) for label in subjects], subjects)
        published = lib.capture(raw, self.inbox)
        record_path = self.store / "records" / published["id"] / "1.json"
        written = json.loads(record_path.read_bytes())
        self.assertEqual(written["suggested_tags"]["subject"], subjects)
        legacy = {**written, "suggested_tags": raw["suggested_tags"], "reviewed_tags": None}
        original = json.dumps(legacy, ensure_ascii=False).encode("utf-8")
        record_path.write_bytes(original)

        current = lib.latest(published["id"])
        self.assertEqual(current, written)
        self.assertEqual(current["source"], raw["source"])
        for query in ({"tags": ["große straße", "İzmir", "café"]},
                      {"level_tags": {"subject": ["GROẞE STRAẞE"]}},
                      {"tags": ["I\u0307zmir", "CAFE\u0301"]}):
            self.assertEqual(lib.search(query)["items"], [current])
        self.assertEqual(record_path.read_bytes(), original)
        self.assertFalse(record_path.with_name("2.json").exists())
        revised = self.review(current, tags={**raw["suggested_tags"], "focus": ["Stückzahl"]}, weight=1)
        saved = json.loads(record_path.with_name("2.json").read_bytes())
        self.assertEqual(saved, revised)
        self.assertEqual(saved["reviewed_tags"]["focus"], ["STÜCKZAHL"])
        self.assertEqual(saved["suggested_tags"]["subject"], subjects)
        self.assertEqual(saved["source"], raw["source"])
        self.assertEqual(record_path.read_bytes(), original)

    def test_v2_record_capture_and_review_become_grouped_tags(self):
        library = Library(self.store)
        capture = self.capture_input("v2")
        labels = [capture["suggested_tags"][level][0] for level in LEVELS]
        single = {}
        for level, label in reversed(list(zip(LEVELS, labels))):
            single = {level: {"label": label, **single}}
        capture["suggested_tags"] = single
        record = library.capture(capture, self.inbox)
        self.assertEqual(record["suggested_tags"], make_path(labels))
        review = library.review({"id": record["id"], "expected_revision": 1, "tags": single})
        self.assertEqual(review["reviewed_tags"], make_path(labels))
        folder = self.store / "records" / record["id"]
        old = folder / "3.json"
        prior = {**review, "revision": 3, "schema_version": "2.0", "suggested_tags": single,
                 "reviewed_tags": single, "weight": 1, "weight_reason": "My assessment."}
        original_bytes = json.dumps(prior, indent=4).encode()
        old.write_bytes(original_bytes)
        upgraded = library.upgrade(record["id"])
        self.assertEqual(upgraded["revision"], 4)
        self.assertEqual(upgraded["schema_version"], "4.0")
        self.assertEqual(upgraded["weight_reason"], prior["weight_reason"])
        self.assertEqual(upgraded["reviewed_tags"], make_path(labels))
        self.assertEqual(library.upgrade(record["id"]), upgraded)
        self.assertEqual(old.read_bytes(), original_bytes)

    def test_v3_records_and_inputs_merge_repeated_tags_by_level_in_original_order(self):
        def branch(domain, field, subject, topic, focus):
            child = {}
            for level, label in reversed(list(zip(LEVELS, (domain, field, subject, topic, focus)))):
                child = {level: [{"label": label, **child}]}
            return child["domain"][0]

        v3 = {"domain": [
            branch("Technology", "Computing", "Protocols", "Fees", "Fee schedules"),
            branch("Finance", "Digital assets", "Bitcoin", "FEES", "Fee schedules"),
        ]}
        expected = {
            "domain": ["Technology", "Finance"], "field": ["Computing", "Digital assets"],
            "subject": ["Protocols", "Bitcoin"], "topic": ["Fees"], "focus": ["Fee schedules"],
        }
        library = Library(self.store)
        item = library.capture(self.capture_input("v3", v3), self.inbox)
        self.assertEqual(item["suggested_tags"], normalize_groups(expected))
        reviewed = self.review(item, tags=v3, weight=2, reason="My view.")
        self.assertEqual(reviewed["reviewed_tags"], normalize_groups(expected))
        folder = self.store / "records" / item["id"]
        original = folder / "3.json"
        legacy = {**reviewed, "revision": 3, "schema_version": "3.0", "suggested_tags": v3,
                  "reviewed_tags": {"domain": [v3["domain"][1]]}}
        original_bytes = json.dumps(legacy, indent=4).encode()
        original.write_bytes(original_bytes)
        current = library.latest(item["id"])
        self.assertEqual(current["suggested_tags"], normalize_groups(expected))
        self.assertEqual(current["reviewed_tags"]["domain"], ["FINANCE"])
        self.assertEqual(current["reviewed_tags"]["topic"], ["FEES"])
        self.assertEqual(current["weight_reason"], "My view.")
        self.assertEqual(current["source"], item["source"])
        self.assertEqual(library.search({"level_tags": {"subject": ["Bitcoin"]}})["items"], [current])
        self.assertEqual(library.search({"level_tags": {"subject": ["Protocols"]}})["items"], [])
        upgraded = library.upgrade(item["id"])
        self.assertEqual(upgraded, {**current, "revision": 4})
        self.assertEqual(library.upgrade(item["id"]), upgraded)
        self.assertEqual(original.read_bytes(), original_bytes)
        self.assertEqual(json.loads((folder / "4.json").read_text()), upgraded)
        invalid = {**legacy, "suggested_tags": {"domain": [*v3["domain"], v3["domain"][0]]}}
        original.write_text(json.dumps(invalid))
        with self.assertRaisesRegex(ValueError, "Invalid v3/record"):
            library.revision(item["id"], 3)


if __name__ == "__main__":
    unittest.main()
