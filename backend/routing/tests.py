from datetime import datetime, timedelta, timezone

from django.test import SimpleTestCase

from . import planner, risk


class RiskTests(SimpleTestCase):
    def test_wind_edges(self):
        got = [risk.wind_level(w) for w in (24.9, 25, 34.9, 35, 44.9, 45, 54.9, 55, 80)]
        self.assertEqual(got, [0, 1, 1, 2, 2, 3, 3, 4, 4])

    def test_rain_edges(self):
        got = [risk.rain_level(r) for r in (0.09, 0.10, 0.25, 0.26, 0.50, 0.51, 1.00, 1.01)]
        self.assertEqual(got, [0, 1, 1, 2, 2, 3, 3, 4])

    def test_snow_edges(self):
        got = [risk.snow_level(s) for s in (0.4, 0.5, 1.0, 1.1, 2.0, 2.1, 3.0, 3.1)]
        self.assertEqual(got, [0, 1, 1, 2, 2, 3, 3, 4])

    def test_overall_is_worst_component(self):
        self.assertEqual(risk.assess(10, 0.3, 0.6, 10000)["level"], risk.HIGH)

    def test_wind_55_is_no_travel_for_any_load(self):
        self.assertEqual(risk.assess(55, 0, 0, 0)["level"], risk.NO_TRAVEL)

    def test_wind_45_54_no_travel_only_above_30000(self):
        self.assertEqual(risk.assess(50, 0, 0, 30001)["level"], risk.NO_TRAVEL)
        self.assertEqual(risk.assess(50, 0, 0, 30000)["level"], risk.SEVERE)

    def test_wind_35_44_severe_only_above_40000(self):
        self.assertEqual(risk.assess(40, 0, 0, 40001)["level"], risk.SEVERE)
        self.assertEqual(risk.assess(40, 0, 0, 40000)["level"], risk.HIGH)

    def test_load_rule_never_lowers_risk(self):
        self.assertEqual(risk.assess(40, 0.7, 0, 45000)["level"], risk.SEVERE)
        self.assertEqual(risk.assess(40, 2, 0, 45000)["level"], risk.NO_TRAVEL)


class CheckpointTests(SimpleTestCase):
    def test_segments_cover_whole_route(self):
        coords = [[0, 0], [1, 0], [2, 0]]
        points, total = planner.sample_checkpoints(coords, 25)
        self.assertEqual(points[0]["mile"], 0)
        self.assertAlmostEqual(points[-1]["mile"], total)
        self.assertAlmostEqual(sum(p["segment_miles"] for p in points), total)
        self.assertEqual([round(p["mile"]) for p in points[:3]], [0, 25, 50])

    def test_same_place_is_rejected(self):
        with self.assertRaises(planner.ValidationError):
            planner.sample_checkpoints([[0, 0], [0, 0]], 10)


def summary(no_travel=0, severe=0, high=0, avg=0.0, hours=5.0):
    return {"no_travel_miles": no_travel, "severe_miles": severe, "high_miles": high,
            "avg_risk": avg, "duration_h": hours}


class RankingTests(SimpleTestCase):
    def rank(self, *items):
        return sorted(range(len(items)), key=lambda i: planner.sort_key(items[i]))

    def test_severe_miles_beat_everything_below(self):
        self.assertEqual(self.rank(summary(severe=10, hours=1), summary(severe=0, high=90, avg=3, hours=9)), [1, 0])

    def test_high_miles_next(self):
        self.assertEqual(self.rank(summary(high=30), summary(high=5, avg=2, hours=9)), [1, 0])

    def test_avg_risk_then_time(self):
        self.assertEqual(self.rank(summary(avg=1.2, hours=3), summary(avg=0.8, hours=9)), [1, 0])
        self.assertEqual(self.rank(summary(avg=1.0, hours=9), summary(avg=1.0, hours=3)), [1, 0])

    def test_no_travel_is_worst(self):
        self.assertEqual(self.rank(summary(no_travel=5), summary(severe=200)), [1, 0])


class PipelineTests(SimpleTestCase):
    """Whole flow with fake geocoder / router / weather (no network)."""

    NOW = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)

    def run_plan(self, load):
        def router(o, d):  # A: calm but slow. B: fast but crosses a windy band.
            line = lambda lat: [[0, lat], [1, lat], [2, lat]]
            return [{"coords": line(0), "distance_mi": 138, "duration_s": 3 * 3600},
                    {"coords": line(1), "distance_mi": 138, "duration_s": 2 * 3600}]

        def weather(points):
            start = int(self.NOW.timestamp()) - 24 * 3600
            return [{"start": start, "wind": [38 if lat > 0.5 else 5] * 300, "rain": [0] * 300,
                     "snow": [0] * 300, "temp": [40] * 300} for lat, _ in points]

        geo = lambda q: {"name": q, "lat": 0, "lon": 0}
        return planner.plan_trip("A", "B", self.NOW + timedelta(hours=2), load, 25, now=self.NOW,
                                 geocoder=geo, router=router, weather=weather)

    def test_heavy_load_avoids_windy_route(self):
        result = self.run_plan(45000)
        self.assertEqual(result["recommended_id"], "route-1")
        windy = result["routes"][1]["summary"]
        self.assertGreater(windy["severe_miles"], 0)
        self.assertEqual(len(result["routes"][0]["checkpoints"][0]["forecast"]), 49)

    def test_light_load_prefers_faster_route(self):
        result = self.run_plan(20000)  # 38 mph is only High for a light load; both routes tie on severe
        self.assertEqual(result["recommended_id"], "route-1")  # fewer High miles
        self.assertEqual(result["routes"][0]["summary"]["high_miles"], 0)
