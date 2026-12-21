#!/usr/bin/python3
"""Unit tests for OpenAI client helpers."""

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))

from clients.openai.client import (
    build_responses_request,
    is_gpt5_nano_or_mini_model,
    reasoning_effort_for_model,
)


class ReasoningEffortTestCase(unittest.TestCase):
    """Tests for reasoning_effort_for_model."""

    def test_gpt5_standard_passes_through(self) -> None:
        """gpt-5 (non-5.4) should pass 'minimal' unchanged."""
        self.assertEqual(reasoning_effort_for_model("gpt-5-mini", "minimal"), "minimal")

    def test_gpt54_mini_maps_minimal_to_low(self) -> None:
        """gpt-5.4-mini does not support 'minimal'; should map to 'low'."""
        self.assertEqual(reasoning_effort_for_model("gpt-5.4-mini", "minimal"), "low")

    def test_gpt54_nano_maps_minimal_to_low(self) -> None:
        """gpt-5.4-nano does not support 'minimal'; should map to 'low'."""
        self.assertEqual(reasoning_effort_for_model("gpt-5.4-nano", "minimal"), "low")

    def test_gpt54_passes_non_minimal_unchanged(self) -> None:
        """gpt-5.4 with an already-valid effort value should not be changed."""
        self.assertEqual(reasoning_effort_for_model("gpt-5.4-mini", "low"), "low")
        self.assertEqual(reasoning_effort_for_model("gpt-5.4-mini", "high"), "high")
        self.assertEqual(reasoning_effort_for_model("gpt-5.4-mini", "none"), "none")

    def test_non_gpt5_passes_through(self) -> None:
        """Non-gpt5 models should pass effort unchanged."""
        self.assertEqual(reasoning_effort_for_model("gpt-4o", "minimal"), "minimal")

    def test_luna_maps_minimal_to_low(self) -> None:
        """gpt-5.6-luna uses the 5.4-style scale, so 'minimal' maps to 'low'."""
        self.assertEqual(reasoning_effort_for_model("gpt-5.6-luna", "minimal"), "low")

    def test_luna_passes_non_minimal_unchanged(self) -> None:
        """gpt-5.6-luna supports 'none' through 'high' unchanged."""
        self.assertEqual(reasoning_effort_for_model("gpt-5.6-luna", "none"), "none")
        self.assertEqual(reasoning_effort_for_model("gpt-5.6-luna", "low"), "low")
        self.assertEqual(reasoning_effort_for_model("gpt-5.6-luna", "high"), "high")

    def test_luna_rejects_xhigh_and_max(self) -> None:
        """xhigh/max are accepted by the API but deliberately unused here."""
        for effort in ("xhigh", "max"):
            with self.assertRaises(ValueError):
                reasoning_effort_for_model("gpt-5.6-luna", effort)

    def test_gpt6_luna_uses_luna_scale(self) -> None:
        """gpt-6-luna shares 5.6-luna's scale: 'none' allowed, 'minimal' -> 'low'."""
        self.assertEqual(reasoning_effort_for_model("gpt-6-luna", "none"), "none")
        self.assertEqual(reasoning_effort_for_model("gpt-6-luna", "minimal"), "low")
        for effort in ("xhigh", "max"):
            with self.assertRaises(ValueError):
                reasoning_effort_for_model("gpt-6-luna", effort)

    def test_xhigh_rejected_for_all_models(self) -> None:
        """The xhigh/max ban is product-wide, not Luna-specific."""
        with self.assertRaises(ValueError):
            reasoning_effort_for_model("gpt-5.4-mini", "xhigh")


class IsGpt5NanoOrMiniTestCase(unittest.TestCase):
    """Tests for is_gpt5_nano_or_mini_model."""

    def test_gpt5_mini(self) -> None:
        self.assertTrue(is_gpt5_nano_or_mini_model("gpt-5-mini"))

    def test_gpt54_mini(self) -> None:
        self.assertTrue(is_gpt5_nano_or_mini_model("gpt-5.4-mini"))

    def test_gpt5_nano(self) -> None:
        self.assertTrue(is_gpt5_nano_or_mini_model("gpt-5-nano"))

    def test_gpt54_nano(self) -> None:
        self.assertTrue(is_gpt5_nano_or_mini_model("gpt-5.4-nano"))

    def test_luna_is_cheap_tier(self) -> None:
        """gpt-5.6-luna is mini-class despite lacking a -mini suffix."""
        self.assertTrue(is_gpt5_nano_or_mini_model("gpt-5.6-luna"))

    def test_gpt6_luna_is_cheap_tier(self) -> None:
        """gpt-6-luna is matched despite not starting with "gpt-5"."""
        self.assertTrue(is_gpt5_nano_or_mini_model("gpt-6-luna"))

    def test_gpt5_full(self) -> None:
        self.assertFalse(is_gpt5_nano_or_mini_model("gpt-5"))

    def test_gpt4o(self) -> None:
        self.assertFalse(is_gpt5_nano_or_mini_model("gpt-4o"))


class SolRequestTestCase(unittest.TestCase):
    """gpt-6.2-sol and gpt-6.1-terra run at low reasoning effort with no temperature."""

    def test_sol_request_uses_low_effort(self) -> None:
        built = build_responses_request("gpt-6.2-sol", "Translate.")
        self.assertEqual(built["reasoning"], {"effort": "low"})
        self.assertNotIn("temperature", built)

    def test_terra_request_uses_low_effort(self) -> None:
        built = build_responses_request("gpt-6.1-terra", "Translate.")
        self.assertEqual(built["reasoning"], {"effort": "low"})
        self.assertNotIn("temperature", built)

    def test_full_size_gpt5_sends_no_reasoning(self) -> None:
        self.assertNotIn("reasoning", build_responses_request("gpt-5", "Translate."))


if __name__ == "__main__":
    unittest.main()
