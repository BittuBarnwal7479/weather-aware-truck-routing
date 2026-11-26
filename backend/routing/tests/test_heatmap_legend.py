"""Legend is derived from the official threshold tables and agrees with the classifiers (#38)."""

from decimal import Decimal as D
from unittest import TestCase

from routing.heatmap_legend import build_legend
from routing.risk.official_rules import (
    RAIN_THRESHOLDS_IN_HR,
    SNOW_THRESHOLDS_IN_HR,
    WIND_THRESHOLDS_MPH,
    classify_rain,
    classify_snow,
    classify_wind,
    classify_wind_for_load,
)

EPS = D('1E-9')
CASES = (
    ('wind_mph', classify_wind, WIND_THRESHOLDS_MPH),
    ('rain_in_hr', classify_rain, RAIN_THRESHOLDS_IN_HR),
    ('snow_in_hr', classify_snow, SNOW_THRESHOLDS_IN_HR),
)


class LegendMatchesClassifiersTests(TestCase):
    def test_every_band_edge_agrees_with_the_classifier(self):
        legend = build_legend(D(0))
        for key, classify, _ in CASES:
            for band in legend[key]['bands']:
                with self.subTest(variable=key, band=band['text']):
                    lo, hi = band['min'], band['max']
                    inside = []
                    if lo:
                        v = D(lo['value'])
                        inside.append(v if lo['inclusive'] else v + EPS)
                        if lo['inclusive']:
                            self.assertNotEqual(classify(v - EPS).name.lower(), band['base_level'])
                        else:
                            self.assertNotEqual(classify(v).name.lower(), band['base_level'])
                    else:
                        inside.append(D(0))
                    if hi:
                        v = D(hi['value'])
                        inside.append(v if hi['inclusive'] else v - EPS)
                        outside = v + EPS if hi['inclusive'] else v
                        self.assertNotEqual(classify(outside).name.lower(), band['base_level'])
                    for x in inside:
                        self.assertEqual(classify(x).name.lower(), band['base_level'], x)

    def test_bands_come_from_the_tables(self):
        legend = build_legend(D(0))
        for key, _, table in CASES:
            bands = legend[key]['bands']
            self.assertEqual(len(bands), len(table) + 1)
            self.assertEqual([b['min']['value'] for b in bands[1:]], [format(t.value, 'f') for t in table])

    def test_texts_and_units(self):
        legend = build_legend(D(0))
        self.assertEqual([b['text'] for b in legend['wind_mph']['bands']],
                         ['< 25 mph', '≥ 25 and < 35 mph', '≥ 35 and < 45 mph', '≥ 45 and < 55 mph', '≥ 55 mph'])
        self.assertEqual(legend['rain_in_hr']['bands'][3]['text'], '≥ 0.50 and ≤ 1.00 in/hr')
        self.assertEqual(legend['rain_in_hr']['bands'][4]['text'], '> 1.00 in/hr')
        self.assertEqual(legend['snow_in_hr']['bands'][4]['text'], '> 3.0 in/hr')
        self.assertEqual(legend['snow_in_hr']['unit'], 'in/hr')

    def test_wind_levels_follow_the_load_adjusted_classifier(self):
        for load, expected in (
            (D(0), ['low', 'moderate', 'high', 'severe', 'no_travel']),
            (D(30000), ['low', 'moderate', 'high', 'severe', 'no_travel']),
            (D(30001), ['low', 'moderate', 'high', 'no_travel', 'no_travel']),
            (D(40001), ['low', 'moderate', 'severe', 'no_travel', 'no_travel']),
        ):
            with self.subTest(load=load):
                bands = build_legend(load)['wind_mph']['bands']
                self.assertEqual([b['level'] for b in bands], expected)
                for b in bands:
                    probe = D(b['min']['value']) if b['min'] else D(0)
                    self.assertEqual(classify_wind_for_load(probe, load).name.lower(), b['level'])
        self.assertIn('35000 lb', build_legend(D(35000))['wind_mph']['load_note'])

    def test_rain_and_snow_ignore_load(self):
        self.assertEqual(build_legend(D(0))['rain_in_hr'], build_legend(D(80000))['rain_in_hr'])
        self.assertIsNone(build_legend(D(80000))['snow_in_hr']['load_note'])
