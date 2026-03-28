import os
import unittest

from src.utils.data_collector import DataCollector
import requests


class TestLiveEndpoints(unittest.TestCase):
    """Live endpoint sanity checks. Skipped unless RUN_LIVE_TESTS=1."""

    def setUp(self):
        if os.environ.get("RUN_LIVE_TESTS") != "1":
            self.skipTest("Set RUN_LIVE_TESTS=1 to enable live tests")

    def test_gamma_condition_end_date(self):
        collector = DataCollector()

        # Known conditionId from Polymarket gamma API example
        cid = "0xe3b423dfad8c22ff75c9899c4e8176f628cf4ad4caa00481764d320e7415f7a9"
        meta = collector.get_market_metadata_by_condition_ids([cid])
        self.assertIn(cid, meta)
        self.assertTrue(meta[cid]["end_ts"] > 0)
        self.assertTrue(len(meta[cid]["question"]) > 0)

    def test_positions_token_mapping(self):
        # Token id from same market
        token_id = "53135072462907880191400140706440867753044989936304433583131786753949599718775"
        url = "https://api.goldsky.com/api/public/project_cl6mb8i9h0003e201j6li0diw/subgraphs/positions-subgraph/0.0.7/gn"
        resp = requests.post(
            url,
            json={
                "query": "query($id:ID!){ tokenIdCondition(id:$id){ id outcomeIndex condition { id } complement } }",
                "variables": {"id": token_id},
            },
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        self.assertNotIn("errors", data)
        tc = data["data"]["tokenIdCondition"]
        self.assertEqual(tc["id"], token_id)
        self.assertIsNotNone(tc.get("condition", {}).get("id"))


if __name__ == "__main__":
    unittest.main()
