"""Regression cases for scientific measurements in aligned manuscript blocks."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from measurement_changes import find_measurement_changes


class MeasurementChangeTests(unittest.TestCase):
    def test_value_sign_unit_and_uncertainty(self):
        for before, after in (
            ("15 µm", "3 µm"),
            ("−15.2‰", "+15.2‰"),
            ("15 ppm", "15 ppb"),
            ("15ppm", "15ppb"),
            ("1.5 wt.%", "1.6 wt.%"),
            ("4.9e-4 ppm", "4.9e-3 ppm"),
            ("5 ± 2 ppm", "5 ± 3 ppm"),
            ("5 +/- 2 ppm", "5 +/- 3 ppm"),
            ("120 Ma", "121 Ma"),
            ("5 g / t", "5 mg / g"),
            ("58℃", "65 °C"),
            ("0.25 mL/min", "0.40 mL/min"),
            ("4.15 km/s", "4.62 km/s"),
            ("2.65 g/cm³", "2.71 g/cm³"),
            ("0.42 mD", "0.31 mD"),
            ("1.2e-5 mD", "3.4e-5 mD"),
            ("2.5 mol/L", "3.0 mol/L"),
            ("12 W/m²", "15 W/m²"),
            ("420 J/kg", "460 J/kg"),
            ("1.5 MPa/m", "2.1 MPa/m"),
        ):
            with self.subTest(before=before, after=after):
                self.assertEqual(
                    find_measurement_changes(f"The measured value was {before}.",
                                             f"The measured value was {after}."),
                    [{"before": before, "after": after}],
                )

    def test_bare_cell_and_chinese_prose(self):
        expected = [{"before": "15 µm", "after": "3 µm"}]
        self.assertEqual(find_measurement_changes("15 µm", "3 µm"), expected)
        self.assertEqual(
            find_measurement_changes("由图5可知，平均粒径15微米，矿物面积占比超过2%。",
                                     "由图3可知，平均粒径3微米，矿物面积占比超过2%。"),
            [{"before": "15微米", "after": "3微米"}],
        )

    def test_unchanged_and_equivalent_typography(self):
        for before, after in (
            ("3 µm", "3 µm"),
            ("Signal was −3 μm.", "Signal was -3\u202fµm."),
            ("3.5 wt. %", "3.5 wt.%"),
            (r"15\%", "15%"),
            ("58℃", "58 °C"),
            ("5 ± 2 ppm", "5 +/- 2 ppm"),
        ):
            with self.subTest(before=before, after=after):
                self.assertEqual(find_measurement_changes(before, after), [])

    def test_copyediting_keeps_the_measurement_paired(self):
        self.assertEqual(
            find_measurement_changes("The average diameter was 15 µm in the sample.",
                                     "The mean grain diameter is 3 µm in the sample."),
            [{"before": "15 µm", "after": "3 µm"}],
        )
        self.assertEqual(
            find_measurement_changes("The diameter for sample Alpha was 15 µm in this aliquot.",
                                     "The mean diameter for sample Beta was 3 µm in this aliquot."),
            [],
        )
        self.assertEqual(
            find_measurement_changes("The grain diameter was 15 µm in this aliquot.",
                                     "The pore diameter is 3 µm in this aliquot."),
            [],
        )

    def test_punctuation_does_not_erase_the_sample_identifier(self):
        for before, after in (
            ("For sample A, the grain diameter was 15 µm in the imaged domain.",
             "For sample B, the grain diameter was 3 µm in the imaged domain."),
            ("Sample S1.1 yielded 15 ppm in the repeat analysis.",
             "Sample S2.1 yielded 5 ppm in the repeat analysis."),
            ("The grain diameter was 15 µm, measured in sample A.",
             "The grain diameter was 3 µm, measured in sample B."),
        ):
            with self.subTest(before=before, after=after):
                self.assertEqual(find_measurement_changes(before, after), [])
        self.assertEqual(
            find_measurement_changes("For sample S1.1, the grain diameter was 15 µm.",
                                     "For sample S1.1, the grain diameter was 3 µm."),
            [{"before": "15 µm", "after": "3 µm"}],
        )

    def test_digit_grouping_keeps_the_complete_value(self):
        for separator in (" ", "\u00a0", "\u2009", "\u202f"):
            with self.subTest(separator=separator):
                before = f"The image scale was 1{separator}200 µm."
                after = f"The image scale was 1{separator}500 µm."
                self.assertEqual(
                    find_measurement_changes(before, after),
                    [{"before": "1 200 µm", "after": "1 500 µm"}],
                )
                self.assertEqual(find_measurement_changes(before, "The image scale was 1200 µm."), [])

    def test_figure_and_table_panels_are_not_units(self):
        for before, after in (
            ("The panel shown in Fig. 4m has scratches.", "The panel shown in Fig. 5m has scratches."),
            ("See Table S4m for data.", "See Table S5m for data."),
            ("Compare Figs. 3a and 4m.", "Compare Figs. 3a and 5m."),
        ):
            with self.subTest(before=before, after=after):
                self.assertEqual(find_measurement_changes(before, after), [])
        self.assertEqual(
            find_measurement_changes("As shown in Fig. 4m, the diameter was 15µm.",
                                     "As shown in Fig. 5m, the diameter was 3µm."),
            [{"before": "15µm", "after": "3µm"}],
        )

    def test_value_swaps_and_duplicate_values_resolve_by_context(self):
        before = "Sample A held 12 ppm; sample B held 21 ppm; sample C held 12 ppm."
        after = "Sample A held 21 ppm; sample B held 12 ppm; sample C held 12 ppm."
        self.assertEqual(
            find_measurement_changes(before, after),
            [{"before": "12 ppm", "after": "21 ppm"}, {"before": "21 ppm", "after": "12 ppm"}],
        )
        self.assertEqual(find_measurement_changes("It was 12 ppm. It was 21 ppm.",
                                                  "It was 21 ppm. It was 12 ppm."), [])

    def test_added_and_removed_measurements_do_not_shift_matches(self):
        old = "Sample A held 12 ppm; sample B held 21 ppm."
        self.assertEqual(find_measurement_changes(old, "Sample A held 12 ppm; sample C held 41 ppm."), [])
        self.assertEqual(
            find_measurement_changes(old, "Sample C held 41 ppm; sample B held 4 ppm."),
            [{"before": "21 ppm", "after": "4 ppm"}],
        )

    def test_unsupported_contexts_do_not_infer_changes(self):
        for before, after in (
            ("Table 3, Fig. 5 and references [12, 13]", "Table 2, Fig. 7 and references [11, 12]"),
            ("The grains were 1–3 µm.", "The grains were 2–5 µm."),
            ("Values range from −5 µm to −1 µm.", "Values range from −6 µm to −3 µm."),
            ("Grain diameter varied between 3 and 10 µm.", "Grain diameter varied between 3 and 8 µm."),
            ("Grain diameter varied between 3 µm and 10 µm.",
             "Grain diameter varied between 3 µm and 8 µm."),
            ("The formula is 3 × 10 ppm.", "The formula is 3 × 20 ppm."),
            ("The value was 4.9 × 10^{−4} ppm.", "The value was 4.9 × 10^{−3} ppm."),
            ("By SEM the area was 2 µm².", "By SEM the area was 3 µm²."),
            ("The mean was 1,420 ppm.", "The mean was 1,480 ppm."),
            ("`15 µm` is an example", "`3 µm` is an example"),
            ("The text quotes $15 µm$ as raw math.", "The text quotes $3 µm$ as raw math."),
            ("The sample count was 15.", "The sample count was 3."),
            ("The diameter is 15 µm.", "The uncertainty was 2 ppm following resampling."),
        ):
            with self.subTest(before=before, after=after):
                self.assertEqual(find_measurement_changes(before, after), [])

    def test_compound_range_boundaries_keep_adjacent_values_paired(self):
        self.assertEqual(
            find_measurement_changes(
                "Radius decreased from 12.4 µm to 8.6 µm at 85 ± 2 °C under 25.0 MPa.",
                "Radius decreased from 12.4 µm to 6.2 µm at 92 ± 1.5 °C under 30.5 MPa.",
            ),
            [
                {"before": "85 ± 2 °C", "after": "92 ± 1.5 °C"},
                {"before": "25.0 MPa", "after": "30.5 MPa"},
            ],
        )
        self.assertEqual(
            find_measurement_changes(
                "Reaction time was 12–18 h with flow rate 0.25 mL/min.",
                "Reaction time was 16–24 h with flow rate 0.40 mL/min.",
            ),
            [{"before": "0.25 mL/min", "after": "0.40 mL/min"}],
        )
        # Exponent after caret must never emit a partial negative measurement.
        self.assertEqual(
            find_measurement_changes(
                "Permeability was 1.2 × 10^-5 mD.",
                "Permeability was 3.4 × 10^-4 mD.",
            ),
            [],
        )

    def test_results_are_bounded(self):
        before = "; ".join(f"Sample {i} held 15 µm" for i in range(15))
        self.assertEqual(len(find_measurement_changes(before, before.replace("15 µm", "3 µm"))), 8)
        large = "Extra prose. " * 400 + "The measured value was 15 µm."
        self.assertEqual(find_measurement_changes(large, large.replace("15 µm", "3 µm")), [])


if __name__ == "__main__":
    unittest.main()
