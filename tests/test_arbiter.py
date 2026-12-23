from __future__ import annotations

import math
import unittest

from chassis_arbiter.arbiter import ArbiterConfig, ChassisArbiter


class FakeClock:
    def __init__(self, t: float = 100.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, dt: float) -> None:
        self.t += dt


def make(clock: FakeClock, **kw) -> ChassisArbiter:
    cfg = ArbiterConfig(owner_timeout_s=0.5, zero_epsilon=0.005, **kw)
    return ChassisArbiter(cfg, clock=clock)


class ArbiterTests(unittest.TestCase):
    def test_idle_zero_is_ignored_and_first_nonzero_acquires(self) -> None:
        clock = FakeClock()
        arb = make(clock)
        self.assertFalse(arb.offer("nav2", 0.0, 0.0))
        self.assertEqual(arb.output(), (0.0, 0.0, None))
        self.assertTrue(arb.offer("nav2", 0.1, 0.0))
        self.assertEqual(arb.output(), (0.1, 0.0, "nav2"))

    def test_non_owner_is_dropped_and_not_queued(self) -> None:
        clock = FakeClock()
        arb = make(clock)
        self.assertTrue(arb.offer("nav2", 0.1, 0.0))
        self.assertFalse(arb.offer("vln", 0.2, 0.0))
        self.assertEqual(arb.output(), (0.1, 0.0, "nav2"))
        self.assertEqual(arb.snapshot()["dropped"].get("vln"), 1)
        # owner stops sending non-zero; after expiry the old dropped vln
        # command must NOT appear; a fresh vln command acquires.
        clock.advance(0.6)
        self.assertEqual(arb.output(), (0.0, 0.0, None))
        self.assertTrue(arb.offer("vln", 0.2, 0.0))
        self.assertEqual(arb.output(), (0.2, 0.0, "vln"))

    def test_owner_zero_stops_out_put_but_does_not_release_immediately(self) -> None:
        clock = FakeClock()
        arb = make(clock)
        self.assertTrue(arb.offer("nav2", 0.1, 0.0))
        clock.advance(0.2)
        self.assertTrue(arb.offer("nav2", 0.0, 0.0))
        self.assertEqual(arb.output(), (0.0, 0.0, "nav2"))
        # still owned: another source cannot steal within the lease
        self.assertFalse(arb.offer("vln", 0.2, 0.0))
        clock.advance(0.4)  # 0.6s since last non-zero -> released
        self.assertEqual(arb.output(), (0.0, 0.0, None))

    def test_owner_resumes_nonzero_within_lease_keeps_ownership(self) -> None:
        clock = FakeClock()
        arb = make(clock)
        arb.offer("nav2", 0.1, 0.0)
        clock.advance(0.3)
        arb.offer("nav2", 0.0, 0.0)
        clock.advance(0.1)
        self.assertTrue(arb.offer("nav2", 0.1, 0.0))
        clock.advance(0.3)
        self.assertEqual(arb.output(), (0.1, 0.0, "nav2"))

    def test_expiry_returns_zero_and_records_release(self) -> None:
        clock = FakeClock()
        arb = make(clock)
        arb.offer("vln", 0.0, 0.2)
        clock.advance(0.6)
        self.assertEqual(arb.output(), (0.0, 0.0, None))
        self.assertEqual(arb.snapshot()["last_release"]["owner"], "vln")

    def test_non_finite_is_dropped(self) -> None:
        clock = FakeClock()
        arb = make(clock)
        self.assertFalse(arb.offer("nav2", float("nan"), 0.0))
        self.assertFalse(arb.offer("nav2", 0.1, float("inf")))
        self.assertEqual(arb.output(), (0.0, 0.0, None))
        self.assertEqual(arb.snapshot()["dropped"].get("nav2"), 2)

    def test_rotation_only_counts_as_active(self) -> None:
        clock = FakeClock()
        arb = make(clock)
        self.assertTrue(arb.offer("vln", 0.0, 0.2))
        self.assertEqual(arb.output(), (0.0, 0.2, "vln"))
        clock.advance(0.6)
        self.assertEqual(arb.output(), (0.0, 0.0, None))

    def test_source_for_topic(self) -> None:
        arb = make(FakeClock())
        self.assertEqual(arb.source_for_topic("/chassis/request/nav2"), "nav2")
        self.assertEqual(arb.source_for_topic("/chassis/request/vln"), "vln")
        self.assertIsNone(arb.source_for_topic("/cmd_vel"))
        self.assertIsNone(arb.source_for_topic("/chassis/request/"))


class ConfiguredSourceTests(unittest.TestCase):
    def test_configured_sources_map_names_and_topics(self) -> None:
        cfg = ArbiterConfig.from_mapping({
            "sources": {
                "nav2": "/chassis/request/nav2",
                "vln": "/chassis/request/vln",
            }
        })
        self.assertEqual(cfg.sources, {
            "nav2": "/chassis/request/nav2",
            "vln": "/chassis/request/vln",
        })
        arb = ChassisArbiter(cfg)
        self.assertEqual(arb.source_for_topic("/chassis/request/nav2"), "nav2")
        self.assertEqual(arb.source_for_topic("/chassis/request/vln"), "vln")
        # Explicit sources are an allowlist: an unconfigured request topic is
        # not watched even though it sits under request_prefix.
        self.assertIsNone(arb.source_for_topic("/chassis/request/other"))
        self.assertIsNone(arb.source_for_topic("/cmd_vel"))

    def test_configured_sources_accept_list_form(self) -> None:
        cfg = ArbiterConfig.from_mapping({
            "sources": [
                {"name": "nav2", "topic": "/chassis/request/nav2"},
                {"name": "vln", "topic": "/chassis/request/vln"},
            ]
        })
        self.assertEqual(cfg.sources, {
            "nav2": "/chassis/request/nav2",
            "vln": "/chassis/request/vln",
        })

    def test_empty_sources_keep_prefix_discovery(self) -> None:
        cfg = ArbiterConfig.from_mapping({"request_prefix": "/chassis/request/"})
        self.assertEqual(cfg.sources, {})
        arb = ChassisArbiter(cfg)
        self.assertEqual(arb.source_for_topic("/chassis/request/nav2"), "nav2")

    def test_invalid_sources_are_rejected(self) -> None:
        for raw in (
            "not-a-mapping",
            {"": "/chassis/request/nav2"},
            {"nav2": "relative/topic"},
            {"nav2": "/chassis/request/nav2", "vln": "/chassis/request/nav2"},
            [{"name": "nav2"}],
        ):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    ArbiterConfig.from_mapping({"sources": raw})

    def test_snapshot_reports_configured_sources(self) -> None:
        cfg = ArbiterConfig.from_mapping({
            "sources": {"nav2": "/chassis/request/nav2", "vln": "/chassis/request/vln"}
        })
        snap = ChassisArbiter(cfg).snapshot()
        self.assertEqual(snap["config"]["sources"], {
            "nav2": "/chassis/request/nav2",
            "vln": "/chassis/request/vln",
        })


if __name__ == "__main__":
    unittest.main()
