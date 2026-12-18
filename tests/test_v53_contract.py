"""Declared continuity across edits, intercuts and independent timelines."""
import unittest

from scripts.continuity_contract import check_contract


def production(*contracts):
    return {"shots": [{"id": f"s{i}", "post": {"continuity": c}}
                      for i, c in enumerate(contracts, 1)]}


class ContractTest(unittest.TestCase):
    def test_legacy_shots_do_not_require_annotations(self):
        self.assertEqual(check_contract({"shots": [{"id": "s1"}, {"post": {}}]}), ([], []))

    def test_intercut_rejoins_last_state_even_after_other_changes(self):
        m = production(
            {"track": "platform", "start": {"bag": "bench", "door": "open"},
             "end": {"door": "closed"}},
            {"track": "yesterday", "start": {"bag": "train"}},
            {"track": "platform", "start": {"door": "closed"}, "end": {"bag": "porters"}},
            {"track": "platform", "start": {"bag": "porters"}},
        )
        self.assertEqual(check_contract(m), ([], []))
        m["shots"][2]["post"]["continuity"]["start"]["bag"] = "train"
        errors, _ = check_contract(m)
        self.assertTrue(any("s3" in e and "bag" in e and "bench" in e for e in errors))

    def test_global_facts_survive_time_jumps_and_compare_screen_text(self):
        m = production({"facts": {"gates": 6, "station": "Harbor"}},
                       {"track": "earlier", "render": "post", "overlay": {"station": "Harbor"}},
                       {"facts": {"gates": 7}})
        errors, _ = check_contract(m)
        self.assertEqual(len(errors), 1)
        self.assertIn("gates", errors[0])
        m["shots"][1]["post"]["continuity"]["overlay"]["station"] = "Port"
        self.assertEqual(len(check_contract(m)[0]), 2)

    def test_direction_intra_and_inter_shot(self):
        first = {"render": "post", "decreasing": {"clock": [9, 8, 8]}, "increasing": {"points": 1}}
        second = {"render": "post", "decreasing": {"clock": [7.5, 0]}, "increasing": {"points": 2}}
        self.assertEqual(check_contract(production(first, second)), ([], []))
        second.update(decreasing={"clock": [7.5, 8]}, increasing={"points": 0})
        errors, _ = check_contract(production(first, second))
        self.assertEqual(len(errors), 2)
        self.assertTrue(any("clock" in e for e in errors))
        self.assertTrue(any("points" in e for e in errors))

    def test_wrong_direction_rejected_but_new_track_can_restart(self):
        m = production({"render": "post", "increasing": {"lap": 3}},
                       {"render": "post", "decreasing": {"lap": 1}})
        self.assertTrue(check_contract(m)[0])
        m["shots"][1]["post"]["continuity"]["track"] = "round2"
        self.assertEqual(check_contract(m), ([], []))

    def test_screen_data_requires_post(self):
        for data in [{"overlay": {"sign": "Exit"}}, {"increasing": {"lap": 1}}]:
            with self.subTest(data=data):
                self.assertTrue(any("render" in e for e in check_contract(production(data))[0]))

    def test_timeline_order_recut_and_card(self):
        m = production({"render": "post", "decreasing": {"fuel": 30}},
                       {"render": "post", "decreasing": {"fuel": 20}})
        m["timeline"] = [{"id": "s2"}, {"id": "s1"}]
        self.assertTrue(check_contract(m)[0])
        m["timeline"][1]["continuity"] = {
            "render": "post", "decreasing": {"fuel": 15}, "facts": {"speed_limit": 50}}
        self.assertEqual(check_contract(m), ([], []))
        m["timeline"].append({"kind": "card", "id": "close"})
        m["cards"] = [{"id": "close", "post": {"continuity": {"facts": {"speed_limit": 60}}}}]
        self.assertIn("speed_limit", check_contract(m)[0][0])

    def test_bad_types_and_unknown_fields_are_not_silently_ignored(self):
        for c in [None, [], {"track": []}, {"stars": {}}, {"facts": []},
                  {"start": {"": "vacant"}}, {"end": {"name": " "}},
                  *[{"render": "post", "increasing": {"x": n}}
                    for n in [True, "4", [], float("inf"), float("nan"), [{}]]]]:
            with self.subTest(contract=c):
                self.assertTrue(check_contract(production(c))[0])
