import csv
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "skills/ai-fair-rating/scripts/rating.py"
spec = importlib.util.spec_from_file_location("rating", SCRIPT)
rating = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rating)


def model(slug, score, creator="example", effort=None, **extra):
    return {"slug": slug, "name": slug, "shortName": slug, "intelligenceIndex": score,
            "hostModelCount": 1,
            "aa_public_api_unavailable": False,
            "isOpenWeights": False,
            "inputModalityText": True, "inputModalityImage": False,
            "inputModalitySpeech": False, "inputModalityVideo": False,
            "creator": {"id": creator, "slug": creator, "name": creator, "country": "us", "color": "#123456"},
            "effort": {"slug": effort} if effort else None, **extra}


def agent(identifier, label, score, creator="example", **extra):
    return {"id": identifier, "displayLabel": "Harness - " + label,
            "display": {"model": label, "agent": "Harness"},
            "modelCreators": [{"slug": creator}], "agentCreator": {"slug": "unrelated-harness-company"},
            "isRouter": False, "isUnavailable": False, "indexScore": score, **extra}


def agent_page(rows, declared=None):
    if declared is None:
        declared = sum(r.get("isRouter") is False for r in rows if isinstance(r, dict))
    record = ["$", "div", None, {"benchmarkRows": rows}]
    return ('Artificial Analysis Coding Agent Index v2.0 1 of ' + str(declared) + ' models'
            '<script>self.__next_f.push(' + json.dumps([1, 'a:' + json.dumps(record) + '\n']) + ')</script>')


class SelectionTests(unittest.TestCase):
    def test_requested_families_are_excluded_before_developer_selection(self):
        models = [
            model("fable-max", 99, "anthropic", "max", name="Claude Fable 5.2 (Max)"),
            model("fable-high", 98, "anthropic", "high", name="Claude Fable 5.1 (High)"),
            model("opus-max", 60, "anthropic", "max", name="Claude Opus 5.5 (Max)"),
            model("sonnet", 55, "anthropic", "max"),
            model("carbon-high", 97, "google", "high", name="Gemini 4 CARBON (High)"),
            model("carbon-low", 96, "google", "low", name="Gemini 4 Carbon (Low)"),
            model("hydrogen", 59, "google", "xhigh"),
            model("astra-max", 95, "openai", "max", name="GPT-6 Astra (Max)"),
            model("astra-low", 94, "openai", "low", name="GPT-6 Astra (Low)"),
            model("sol-max", 58, "openai", "max"),
            model("sol-low", 50, "openai", "low"),
        ]
        self.assertEqual([row["slug"] for row in rating.select_models(models, min_score=0)],
                         ["opus-max", "hydrogen", "sol-max"])
        self.assertIsNone(rating.excluded_intelligence_family(model("astral", 100)))
        self.assertIsNone(rating.excluded_intelligence_family(model("carbonic", 100)))

    def test_family_exclusions_do_not_apply_to_coding(self):
        models = [model("fable", 99, "anthropic"), model("carbon", 98, "google"),
                  model("astra", 97, "openai")]
        agents = [agent(m["slug"], m["name"], .5, m["creator"]["slug"]) for m in models]
        rows, excluded = rating.select_agents(agents, models)
        self.assertEqual({row["slug"] for row in rows}, {"fable", "carbon", "astra"})
        self.assertEqual(excluded, [])

    def test_qwen4_reference_appears_alongside_the_alibaba_winner(self):
        reference = model("qwen4-35b-a3b", 24.714610711491, "alibaba", release={"slug": "qwen4-35b-a3b"})
        old = model("flash", 28.580123456789, "alibaba", release={"slug": "qwen3-8-flash-next"})
        leader = model("qwen4-max", 42, "alibaba")
        equal = model("equal", reference["intelligenceIndex"], "other")
        below = model("below", reference["intelligenceIndex"] - 1e-10, "third")
        rows = rating.select_models([old, reference, leader, equal, below])
        self.assertEqual([(row["slug"], row.get("rank"), row["is_reference"]) for row in rows],
                         [("qwen4-max", 1, False), ("equal", 2, False), ("qwen4-35b-a3b", None, True)])

    def test_reference_threshold_tracks_current_best_measured_setting(self):
        release = {"slug": rating.REFERENCE_RELEASE}
        reference = model("reference-xhigh", 20.1068756031705, "alibaba", "xhigh", release=release)
        models = [reference, model("reference-low", 19, "alibaba", "low", release=release),
                  model("reference-unavailable", 90, "alibaba", "max", hostModelCount=0, release=release),
                  model("equal", reference["intelligenceIndex"], "equal"),
                  model("below", reference["intelligenceIndex"] - .0000000001, "below"),
                  model("above", reference["intelligenceIndex"] + .0000000001, "above")]
        self.assertEqual(rating.reference_model(models)["slug"], "reference-xhigh")
        self.assertEqual({r["slug"] for r in rating.select_models(models)}, {"reference-xhigh", "equal", "above"})
        reference["intelligenceIndex"] = 21
        [winner] = rating.select_models(models)
        self.assertEqual((winner["slug"], winner["rank"], winner["is_reference"]), ("reference-xhigh", 1, True))

    def test_missing_reference_score_is_an_error(self):
        for entries in ([], [model("only-unrelated", 50)],
                        [model("reference", None, release={"slug": rating.REFERENCE_RELEASE})]):
            with self.subTest(entries=entries), self.assertRaisesRegex(ValueError, "reference release"):
                rating.select_models(entries)

    def test_numeric_winner_and_inclusive_threshold(self):
        rows = rating.select_models([
            model("measured", 41.123456),
            model("almost-equal", 41.123455), model("at-threshold", 35, "threshold"),
            model("below", 34.99999, "below"), model("no-score", None, "missing"),
            model("nan", float("nan"), "nan"), model("boolean", True, "bool"),
            model("text", "80", "text"),
        ], min_score=35)
        self.assertEqual([m["slug"] for m in rows], ["measured", "at-threshold"])
        self.assertEqual(rows[0]["score"], 41.123456)

    def test_unrestricted_effort_and_creator_grouping(self):
        models = []
        for creator in ("openai", "anthropic", "other"):
            models.extend([model(creator + "-max", 70, creator, "max"),
                           model(creator + "-high", 60, creator, "high"),
                           model(creator + "-xhigh", 45, creator, "xhigh"),
                           model(creator + "-old", 44, creator, "xhigh")])
        rows = rating.select_models(models, min_score=35)
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(m["effort"] == "max" for m in rows))
        self.assertEqual(len({m["creator_id"] for m in rows}), 3)

    def test_selects_best_score_rather_than_effort_label(self):
        rows = rating.select_models([
            model("max", 40, "openai", "max"), model("high", 42, "openai", "high"),
            model("lower-exact-score", 41.999999, "another", "max"),
        ], min_score=35)
        self.assertEqual([row["slug"] for row in rows], ["high", "lower-exact-score"])

    def test_api_filter_applies_before_best_model_for_every_developer(self):
        for creator in ("openai", "anthropic", "meta", "other"):
            with self.subTest(creator=creator):
                rows = rating.select_models([
                    model("offline-best", 90, creator, "max", hostModelCount=0),
                    model("marked-unavailable", 91, creator, "max", hostModelCount=9, aa_public_api_unavailable=True),
                    model("online-best", 52, creator, "max", hostModelCount=2),
                    model("online-older", 48, creator, "xhigh"),
                ], min_score=35)
                self.assertEqual([row["slug"] for row in rows], ["online-best"])
                self.assertEqual(rows[0]["api_provider_count"], 2)

    def test_missing_or_malformed_api_marker_is_not_treated_as_available(self):
        for marker in (None, 0, 1, "false"):
            with self.subTest(marker=marker), self.assertRaisesRegex(ValueError, "AA public API marker"):
                rating.select_models([model("unknown", 60, aa_public_api_unavailable=marker)], min_score=35)
        old_snapshot_model = model("old", 60)
        del old_snapshot_model["aa_public_api_unavailable"]
        with self.assertRaisesRegex(ValueError, "fresh model snapshot"):
            rating.select_models([old_snapshot_model], min_score=35)

    def test_reference_also_excludes_explicit_no_api_marker(self):
        release = {"slug": rating.REFERENCE_RELEASE}
        reference = model("reference", 20, release=release)
        marked = model("marked-reference", 50, release=release, hostModelCount=3, aa_public_api_unavailable=True)
        self.assertEqual(rating.reference_model([marked, reference])["score"], 20)
        with self.assertRaisesRegex(ValueError, "reference release"):
            rating.reference_model([marked])

    def test_model_names_are_not_excluded_when_api_becomes_available(self):
        full = model("muse-wonder-full", 56, "meta", "max", hostModelCount=0)
        wonder = model("muse-wonder", 52.393894697293, "meta", "max")
        self.assertEqual(rating.select_models([full, wonder], min_score=35)[0]["slug"], "muse-wonder")
        full["hostModelCount"] = 1
        self.assertEqual(rating.select_models([full, wonder], min_score=35)[0]["slug"], "muse-wonder-full")

    def test_missing_or_malformed_api_availability_fails(self):
        for count in (None, True, False, -1, 1.0, "1"):
            with self.subTest(count=count), self.assertRaisesRegex(ValueError, "hostModelCount"):
                rating.select_models([model("unknown-api", 60, hostModelCount=count)], min_score=35)
        missing = model("missing-api", 60)
        del missing["hostModelCount"]
        with self.assertRaisesRegex(ValueError, "hostModelCount"):
            rating.select_models([missing], min_score=35)

    def test_input_modalities_belong_to_selected_model(self):
        rows = rating.select_models([
            model("winner", 50, inputModalityImage=True, inputModalitySpeech=True, inputModalityVideo=True),
            model("older", 40, isOpenWeights=True), model("text-only", 39, "another", isOpenWeights=True),
        ], min_score=35)
        self.assertEqual(rows[0]["input_modalities"], ["text", "image", "audio", "video"])
        self.assertEqual(rows[1]["input_modalities"], ["text"])
        self.assertFalse(rows[0]["open_weights"])
        self.assertTrue(rows[1]["open_weights"])

    def test_missing_or_malformed_open_weight_status_fails(self):
        for invalid in (None, 0, 1, "true"):
            with self.subTest(value=invalid), self.assertRaisesRegex(ValueError, "isOpenWeights"):
                rating.select_models([model("unknown-weights", 40, isOpenWeights=invalid)], min_score=35)

    def test_missing_or_malformed_input_modalities_fail(self):
        for _, field, _ in rating.INPUT_MODALITIES:
            for invalid in (None, 0, 1, "true"):
                with self.subTest(field=field, value=invalid), self.assertRaisesRegex(ValueError, field):
                    rating.select_models([model("bad-modality", 40, **{field: invalid})], min_score=35)


class SourceTests(unittest.TestCase):
    def test_explicit_api_marker_parser_and_fetch_enrichment(self):
        identifier = "909ed0ba-bcc5-4f38-8162-08a4e187a772"
        script = ('let unrelated=new Set(["not-an-api-id"]);'
                  'let i=new Set(["' + identifier + '"]),l="No publicly available API",o="checkered",s={[o]:l};')
        self.assertEqual(rating.parse_unavailable_api_ids(script), [identifier])
        self.assertIsNone(rating.parse_unavailable_api_ids('let unrelated=new Set(["anything"]);'))
        self.assertIsNone(rating.parse_unavailable_api_ids(script.replace('"No publicly available API"', '"Other"')))
        self.assertEqual(rating.parse_unavailable_api_ids(script.replace('"' + identifier + '"', '')), [])
        with self.assertRaisesRegex(ValueError, "Invalid"):
            rating.parse_unavailable_api_ids(script.replace(identifier, "bad-id"))
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            rating.parse_unavailable_api_ids(script + script)

        manifest = {"path": "/data/catalog.txt", "key": "ab" * 32}
        page = ('Intelligence Index v5.0 2 of 2 models<script src="/_next/static/chunks/availability.js"></script>'
                '<script>self.__next_f.push(' + json.dumps([1, json.dumps({"manifest": manifest})]) + ')</script>')
        models = [model("unavailable", 60, id=identifier, hosts=[{"slug": "one", "name": "One"}]),
                  model("available", 40, id="other-id", hosts=[{"slug": "two", "name": "Two"}])]
        payloads = {rating.SOURCE: page.encode(), "https://artificialanalysis.ai/data/catalog.txt": b"encrypted",
                    "https://artificialanalysis.ai/_next/static/chunks/availability.js": script.encode()}
        with patch.object(rating, "download", side_effect=lambda url: payloads[url]), patch.object(
                rating, "decode_catalog", return_value={"models": models}):
            snapshot = rating.fetch_snapshot()
        self.assertTrue(snapshot["models"][0]["aa_public_api_unavailable"])
        self.assertFalse(snapshot["models"][1]["aa_public_api_unavailable"])
        self.assertEqual(snapshot["public_api_markers"]["unavailable_model_ids"], [identifier])
        self.assertEqual([r["slug"] for r in rating.select_models(snapshot["models"], min_score=35)], ["available"])
        with patch.object(rating, "download", return_value=b"client schema changed"), self.assertRaisesRegex(ValueError, "marker catalog"):
            rating.fetch_api_markers(page)

    def test_fresh_catalog_normalizes_only_valid_explicit_provider_lists(self):
        manifest = {"path": "/data/catalog.txt", "key": "ab" * 32}
        page = ('Intelligence Index v5.0.1 1 of 1 models<script>self.__next_f.push('
                + json.dumps([1, json.dumps({"manifest": manifest})]) + ')</script>')
        entry = model("current-schema", 40, id="model-id", hosts=[{"slug": "provider", "name": "Provider"}])
        del entry["hostModelCount"]

        def fetch():
            with patch.object(rating, "download", return_value=page.encode()), patch.object(
                    rating, "decode_catalog", return_value={"models": [entry.copy()]}), patch.object(
                    rating, "fetch_api_markers", return_value={"unavailable_model_ids": []}):
                return rating.fetch_snapshot()["models"][0]

        self.assertEqual(fetch()["hostModelCount"], 1)
        self.assertNotIn("hostModelCount", entry)
        entry["hosts"] = []
        self.assertEqual(fetch()["hostModelCount"], 0)
        for invalid in (None, {}, "provider", [None], [{}], [{"slug": "provider", "name": ""}],
                        [{"slug": "provider", "name": "Provider"}] * 2):
            entry["hosts"] = invalid
            with self.subTest(hosts=invalid), self.assertRaisesRegex(ValueError, "hosts"):
                fetch()
        del entry["hosts"]
        with self.assertRaisesRegex(ValueError, "hosts"):
            fetch()
        entry["hosts"] = [{"slug": "provider", "name": "Provider"}]
        for invalid in (None, True, -1, 1.0, "1", 2):
            entry["hostModelCount"] = invalid
            with self.subTest(count=invalid), self.assertRaisesRegex(ValueError, "count disagrees"):
                fetch()

    def test_duplicate_api_marker_chunks_must_agree(self):
        ids = ["e994a6e0-d36b-4dab-8ae1-c1b469e4d9e2", "909ed0ba-bcc5-4f38-8162-08a4e187a772"]
        urls = ["https://artificialanalysis.ai/_next/static/chunks/one.js",
                "https://artificialanalysis.ai/_next/static/chunks/two.js"]
        page = "".join('<script src="' + url + '"></script>' for url in urls)

        def script(values):
            return ('let s=new Set(' + json.dumps(values) + '),l="No publicly available API",'
                    'i="checkered",o={[i]:l};').encode()

        payloads = {urls[0]: script(ids), urls[1]: script(list(reversed(ids)))}
        with patch.object(rating, "download", side_effect=lambda url: payloads[url]):
            markers = rating.fetch_api_markers(page)
        self.assertEqual(markers["unavailable_model_ids"], ids)
        self.assertEqual(markers["sources"], [
            {"source_url": url, "source_sha256": hashlib.sha256(payloads[url]).hexdigest()} for url in urls])

        payloads[urls[1]] = script(ids[:1])
        with patch.object(rating, "download", side_effect=lambda url: payloads[url]), self.assertRaisesRegex(
                ValueError, "Conflicting.*marker catalogs"):
            rating.fetch_api_markers(page)
        payloads[urls[1]] = script(["malformed-id"])
        with patch.object(rating, "download", side_effect=lambda url: payloads[url]), self.assertRaisesRegex(
                ValueError, "Invalid.*model IDs"):
            rating.fetch_api_markers(page)
        payloads[urls[1]] = script(ids).replace(b'"checkered"', b'"changed-pattern"')
        with patch.object(rating, "download", side_effect=lambda url: payloads[url]), self.assertRaisesRegex(
                ValueError, "marker format changed"):
            rating.fetch_api_markers(page)

    def test_agent_full_catalog_references_not_highlights(self):
        first = agent("one", "first", .5)
        second = agent("two", "second", .4)
        flight = 'b:' + json.dumps(["$", "div", None, {"rows": [first]}]) + '\n'
        flight += 'a:' + json.dumps(["$", "div", None, {"benchmarkRows": ["$b:props:rows:0", second]}]) + '\n'
        page = ('Coding Agent Index v2.0 1 of 2 models<script>self.__next_f.push('
                + json.dumps([1, flight]) + ')</script>')
        rows, version = rating.parse_agents_page(page)
        self.assertEqual(([r["id"] for r in rows], version), (["one", "two"], "2.0"))
        for bad_page in (agent_page([first], declared=2), agent_page([first, first], declared=2),
                         agent_page(["$ff:props:rows:0"], declared=1), 'Coding Agent Index v2.0 1 of 1 models'):
            with self.subTest(page=bad_page[:80]), self.assertRaises(ValueError):
                rating.parse_agents_page(bad_page)

    def test_harness_comparison_matches_exact_variant_when_run_omits_effort(self):
        run = agent("devin", "Model Flash", .6, model=None)
        peer = agent("peer", "Model Flash (Max)", .5, model={"name": "Model Flash (Max)",
                     "effort": {"slug": "max"}, "release": {"shortName": "Model Flash"}})
        other = agent("other", "Model Flash (High)", .4, model={"name": "Model Flash (High)", "effort": {"slug": "high"}})
        comparisons = [{"modelSlug": "model-flash", "modelName": "Model Flash",
                        "rows": [{"row": f"$a:props:benchmarkRows:{i}"} for i in range(2)]}]

        def page():
            flight = 'a:' + json.dumps(["$", "div", None, {"benchmarkRows": [run, peer, other]}]) + '\n'
            flight += 'b:' + json.dumps(["$", "div", None, {"comparisons": comparisons}]) + '\n'
            return ('Coding Agent Index v2.1 3 of 3 models<script>self.__next_f.push('
                    + json.dumps([1, flight]) + ')</script>')

        models = [model("flash-max", 40, effort="max", name="Model Flash (Max)", release={"slug": "model-flash"}),
                  model("flash-high", 39, effort="high", name="Model Flash (High)", release={"slug": "model-flash"}),
                  model("flash-without-setting", 41, name="Model Flash", release={"slug": "other-release"})]
        for group_name in ("Model Flash", "Model Flash (Max)"):
            with self.subTest(group_name=group_name):
                comparisons[0]["modelName"] = group_name
                rows, _ = rating.parse_agents_page(page())
                [winner], _ = rating.select_agents(rows, models)
                self.assertEqual((winner["agent_id"], winner["slug"], winner["effort"], winner["agent_model_label"]),
                                 ("devin", "flash-max", "max", "Model Flash"))
        with self.assertRaisesRegex(ValueError, "uniquely match"):
            rating.select_agents(rows, models[1:])
        comparisons[0]["rows"].append({"row": "$a:props:benchmarkRows:2"})
        with self.assertRaisesRegex(ValueError, "uniquely identify.*Harness Comparisons variant"):
            rating.parse_agents_page(page())

    def test_direct_harness_comparison_rows_do_not_expand_the_ranked_catalog(self):
        run = agent("indexed", "Model Flash", .6, model=None)
        comparison_only = agent("comparison-only", "Model Flash (Max)", .9, model={
            "name": "Model Flash (Max)", "effort": {"slug": "max"}, "release": {"shortName": "Model Flash"}})
        comparisons = [{"modelSlug": "model-flash", "modelName": "Model Flash (Max)",
                        "rows": [run, comparison_only]}]
        record = ["$", "div", None, {"benchmarkRows": [run], "comparisons": comparisons}]
        page = ('Coding Agent Index v2.1 1 of 1 models<script>self.__next_f.push('
                + json.dumps([1, 'a:' + json.dumps(record) + '\n']) + ')</script>')

        rows, _ = rating.parse_agents_page(page)
        catalog = [model("flash-max", 40, effort="max", name="Model Flash (Max)", release={"slug": "model-flash"})]
        [winner], _ = rating.select_agents(rows, catalog)
        self.assertEqual([row["id"] for row in rows], ["indexed"])
        self.assertEqual((winner["agent_id"], winner["score"], winner["effort"]), ("indexed", 60, "max"))

    def test_public_payload_decoding(self):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        key = bytes(range(32))
        expected = {"models": [model("full-catalog", 40)]}
        compressed = gzip.compress(json.dumps(expected).encode())
        encrypted = AESGCM(key).encrypt(hashlib.sha256(key).digest()[:12], compressed, None)
        self.assertEqual(rating.decode_catalog(encrypted, key.hex()), expected)

    def test_manifest_and_catalog_size(self):
        manifest = {"path": "/data/catalog.txt", "key": "ab" * 32}
        flight = json.dumps({"initialModels": [model("initial", 1)], "manifest": manifest})
        page = ('Artificial Analysis Intelligence Index v4.3.2 27 of 706 models'
                '<script>self.__next_f.push(' + json.dumps([1, flight]) + ')</script>')
        manifests, version, count = rating.parse_page(page)
        self.assertEqual(manifests, [manifest])
        self.assertEqual((version, count), ("4.3.2", 706))
        with self.assertRaisesRegex(ValueError, "manifest"):
            rating.parse_page('<script>initialModels=[]</script>')


class AgentSelectionTests(unittest.TestCase):
    def test_no_api_marker_wins_over_provider_count_in_coding_results(self):
        models = [model("best", None, hostModelCount=1, aa_public_api_unavailable=True), model("available", None)]
        rows, excluded = rating.select_agents([agent("best", "best", .9), agent("available", "available", .4)], models)
        self.assertEqual([r["slug"] for r in rows], ["available"])
        self.assertEqual(excluded[0]["reason"], "no_public_api")

    def test_measured_api_best_by_model_developer_without_score_threshold(self):
        models = [model("first", None), model("second", None),
                  model("offline", None, hostModelCount=0), model("threshold", None, "another"),
                  model("below", None, "third"), model("zero", None, "fourth")]
        rows, excluded = rating.select_agents([
            agent("one", "first", .500000001), agent("two", "second", .5),
            agent("offline", "offline", .9),
            agent("unavailable", "second", .96, isUnavailable=True),
            agent("router", "not-in-model-catalog", .99, isRouter=True),
            agent("missing", "second", None), agent("edge", "threshold", .35, "another"),
            agent("below", "below", .349999999, "third"),
            agent("zero", "zero", 0, "fourth"),
        ], models)
        self.assertEqual([r["slug"] for r in rows], ["first", "threshold", "below", "zero"])
        self.assertEqual(rows[0]["agent_id"], "one")
        self.assertEqual(rows[0]["company"], "example")
        self.assertEqual(rows[0]["score"], .500000001 * 100)
        self.assertEqual({"no_public_api", "unavailable_configuration", "mixed_model_router",
                          "missing_score"}, {r["reason"] for r in excluded})

    def test_catalog_matching_preserves_release_and_effort(self):
        models = [model("old", 40, name="Model Max", shortName="Model Max"),
                  model("new", 45, name="Model Max (0902)", shortName="Model Max (0902)")]
        rows, _ = rating.select_agents([agent("one", "Model Max", .5)], models)
        self.assertEqual(rows[0]["slug"], "old")
        for bad_models in ([], models + [model("duplicate", 50, name="Model Max")]):
            with self.assertRaisesRegex(ValueError, "uniquely match"):
                rating.select_agents([agent("one", "Model Max", .5)], bad_models)

    def test_schema_failures(self):
        a = agent("one", "first", .5)
        for changed in ({"indexScore": 50}, {"isUnavailable": None}, {"isRouter": None}, {"modelCreators": []}):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                rating.select_agents([{**a, **changed}], [model("first", 40)])


class OutputTests(unittest.TestCase):
    def test_compact_multimodal_stack_fits_a_mid_height_bar(self):
        rows = rating.select_models([
            model("tall", 64.56),
            model("multimodal", 29.89, "other", inputModalityImage=True,
                  inputModalitySpeech=True, inputModalityVideo=True),
        ], min_score=0)
        snapshot = {"source_url": rating.SOURCE, "fetched_at": "2026-11-10T15:35:37+00:00",
                    "index_version": "5.0.1"}
        with tempfile.TemporaryDirectory() as directory:
            layout = rating.render_chart(rows, snapshot, Path(directory),
                                         {"name": "Reference", "score": 0}, "", "")
        self.assertEqual(layout["input_icons_shown"], 5)
        self.assertEqual(layout["input_icons_above_short_bars"], 0)
        self.assertGreaterEqual(layout["minimum_input_icon_bar_clearance_points"], 3)
        self.assertAlmostEqual(layout["minimum_input_icon_gap_points"], 3.92)
        self.assertGreaterEqual(layout["minimum_flag_value_gap_points"], 6)

    def test_coding_only_renders_zero_without_a_reference_or_score_cutoff(self):
        models = {"source_url": rating.SOURCE, "fetched_at": "2026-10-28T21:00:00+00:00",
                  "index_version": "5.0", "models": [model("zero", None, inputModalityImage=True,
                  inputModalitySpeech=True, inputModalityVideo=True)]}
        agents = {"source_url": rating.AGENT_SOURCE, "fetched_at": "2026-10-28T21:00:00+00:00",
                  "index_version": "2.0", "agents": [agent("one", "zero", 0)]}
        with tempfile.TemporaryDirectory() as directory, patch.object(rating, "fetch_snapshot", return_value=models), patch.object(
                rating, "fetch_agents_snapshot", return_value=agents):
            rating.main(["--only", "coding-agents", "--output", directory])
            result = Path(directory) / "coding-agents"
            metadata = json.loads((result / "metadata.json").read_text())
            self.assertIsNone(metadata["minimum_score_inclusive"])
            self.assertEqual(metadata["developers_shown"], 1)
            self.assertEqual(metadata["layout"]["input_icons_above_short_bars"], 4)
            self.assertGreaterEqual(metadata["layout"]["minimum_flag_value_gap_points"], 6)
            self.assertTrue((result / "rating.png").exists())

    def test_snapshot_replay_and_flag_clearance(self):
        from PIL import Image

        snapshot = {"source_url": rating.SOURCE, "fetched_at": "2026-10-15T20:00:00+00:00",
                    "index_version": "4.3.2", "models": [model("first", 41.123456, inputModalityImage=True,
                    inputModalitySpeech=True, inputModalityVideo=True, shortName="DeepSeek V4.1 Flash 1017 (max)",
                    cacheHitPrice=0.006, price1mInputTokens=0.3, price1mOutputTokens=1.2),
                    model("second", 35, "second", isOpenWeights=True, price1mOutputTokens=0,
                          release={"slug": rating.REFERENCE_RELEASE}), model("leader", 40, "second")]}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.json"
            source.write_text(json.dumps(snapshot), encoding="utf-8")
            output = root / "result"
            rating.main(["--only", "models", "--snapshot", str(source), "--output", str(output)])
            metadata = json.loads((output / "metadata.json").read_text())
            self.assertEqual(metadata["fetched_at"], snapshot["fetched_at"])
            self.assertEqual(metadata["developers_shown"], 2)
            self.assertEqual(metadata["bars_shown"], 3)
            self.assertEqual(metadata["minimum_score_inclusive"], 35)
            self.assertEqual(metadata["reference_model"]["slug"], "second")
            self.assertEqual(metadata["excluded_model_families"], ["Fable", "Carbon", "Astra"])
            self.assertTrue(metadata["public_api_required"])
            self.assertEqual(metadata["restricted_effort"], {})
            self.assertGreaterEqual(metadata["layout"]["minimum_flag_value_gap_points"], 6)
            self.assertGreaterEqual(metadata["layout"]["minimum_label_footer_gap_points"], 8)
            self.assertEqual(metadata["layout"]["input_icons_shown"], 6)
            self.assertEqual(metadata["layout"]["open_weight_bars_hatched"], 1)
            self.assertGreaterEqual(metadata["layout"]["minimum_input_icon_bar_clearance_points"], 0)
            self.assertIn("41.123456", (output / "rating.csv").read_text(encoding="utf-8-sig"))
            self.assertIn("text;image;audio;video", (output / "rating.csv").read_text(encoding="utf-8-sig"))
            with (output / "rating.csv").open(encoding="utf-8-sig", newline="") as stream:
                self.assertEqual([(row["rank"], row["is_reference"]) for row in csv.DictReader(stream)],
                                 [("1", "False"), ("2", "False"), ("", "True")])
            svg = (output / "rating.svg").read_text(encoding="utf-8")
            self.assertIn("https://t.me/warlocksu", svg)
            self.assertIn("Исключены семейства: Fable, Carbon, Astra", svg)
            self.assertIn("Опорная модель", svg)
            self.assertIn("<pattern", svg)
            self.assertRegex(svg, r'font-size: 10px[^>]*>DeepSeek V4\.1 Flash 1017 \(max\)</text>')
            self.assertRegex(svg, r'font-size: 8px[^>]*>\$0\.006 \| \$0\.30 \| \$1\.20</text>')
            self.assertIn(">— | — | $0.00</text>", svg)
            with Image.open(output / "rating.png") as image:
                self.assertGreater(image.width, 2000)
                image.verify()

    def test_default_builds_both_and_replays_separate_snapshots(self):
        snapshot = {"source_url": rating.SOURCE, "fetched_at": "2026-10-28T21:00:00+00:00",
                    "index_version": "5.0", "models": [model("first", 41, release={"slug": rating.REFERENCE_RELEASE})]}
        agents_snapshot = {"source_url": rating.AGENT_SOURCE, "fetched_at": "2026-10-28T22:00:00+00:00",
                           "index_version": "2.0", "agents": [agent("one", "first", .51)]}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(rating, "fetch_snapshot", return_value=snapshot), patch.object(
                    rating, "fetch_agents_snapshot", return_value=agents_snapshot):
                rating.main(["--output", str(root / "fresh")])
            rating.main(["--snapshot", str(root / "fresh/snapshot.json"), "--agents-snapshot",
                         str(root / "fresh/coding-agents/snapshot.json"), "--output", str(root / "replay")])
            for folder, date in (("", snapshot["fetched_at"]), ("coding-agents", agents_snapshot["fetched_at"])):
                result = root / "replay" / folder
                self.assertTrue((result / "rating.png").exists())
                metadata = json.loads((result / "metadata.json").read_text())
                self.assertEqual(metadata["fetched_at"], date)
                self.assertGreaterEqual(metadata["layout"]["minimum_flag_value_gap_points"], 6)
                self.assertGreaterEqual(metadata["layout"]["minimum_label_footer_gap_points"], 8)
            self.assertEqual(metadata["model_catalog_fetched_at"], snapshot["fetched_at"])
            self.assertFalse(metadata["routers_included"])
            self.assertIsNone(metadata["minimum_score_inclusive"])
            self.assertEqual(metadata["score_filter"], "none")
            self.assertNotIn("excluded_model_families", metadata)
            self.assertIn("Harness", (root / "replay/coding-agents/rating.csv").read_text(encoding="utf-8-sig"))
            agent_svg = (root / "replay/coding-agents/rating.svg").read_text(encoding="utf-8")
            self.assertRegex(agent_svg, r'font-size: 10px[^>]*>first</text>')
            self.assertRegex(agent_svg, r'font-size: 8px[^>]*>Harness</text>')
            preserved = root / "replay/rating.png"
            before = preserved.read_bytes()
            with patch.object(rating, "fetch_snapshot", return_value=snapshot), patch.object(
                    rating, "fetch_agents_snapshot", side_effect=ValueError("source changed")):
                with self.assertRaisesRegex(ValueError, "source changed"):
                    rating.main(["--output", str(root / "replay")])
            self.assertEqual(preserved.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
