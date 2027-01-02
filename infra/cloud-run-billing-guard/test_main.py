#!/usr/bin/env python3
import unittest
from unittest.mock import patch

import main


class TestBillingGuard(unittest.TestCase):
    def test_noop_below_cap(self) -> None:
        with patch.object(main, "_get_access_token") as mock_tok:
            res = main.handle_budget_payload(
                {"costAmount": 3999.9, "budgetAmount": 4000.0},
                "proj-1",
                4000.0,
            )
            self.assertEqual(res["action"], "noop")
            mock_tok.assert_not_called()

    def test_disables_billing_at_cap(self) -> None:
        with (
            patch.object(main, "_get_access_token", return_value="tok"),
            patch.object(main, "_is_billing_enabled", return_value=True),
            patch.object(main, "_disable_billing", return_value={"billingEnabled": False}) as mock_disable,
        ):
            res = main.handle_budget_payload(
                {"costAmount": 4000.0, "budgetAmount": 4000.0},
                "proj-1",
                4000.0,
            )
            self.assertEqual(res["action"], "billing_disabled")
            mock_disable.assert_called_once_with("proj-1", "tok")

    def test_idempotent_when_already_disabled(self) -> None:
        with (
            patch.object(main, "_get_access_token", return_value="tok"),
            patch.object(main, "_is_billing_enabled", return_value=False),
            patch.object(main, "_disable_billing") as mock_disable,
        ):
            res = main.handle_budget_payload(
                {"costAmount": 4500.0, "budgetAmount": 4000.0},
                "proj-1",
                4000.0,
            )
            self.assertEqual(res["action"], "already_disabled")
            mock_disable.assert_not_called()

    def test_ignores_missing_cost(self) -> None:
        res = main.handle_budget_payload({}, "proj-1", 4000.0)
        self.assertEqual(res["action"], "ignored")


if __name__ == "__main__":
    unittest.main()
