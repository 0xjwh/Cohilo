"""Independent controls against the user's unchanged workbook extraction.

Set TRADING_TEST_WORKBOOK_SOURCE to an explicit copy of the source extraction
to run workbook-dependent checks. Journal writes use temporary test stores.
"""

from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from research_workspace.features.trading.domain.model import (
    DEFAULT_RULES, ValidationError, calculations, validate_trade,
)
from research_workspace.features.trading.domain.store import Store


_source_path = os.getenv('TRADING_TEST_WORKBOOK_SOURCE')
SOURCE = Path(_source_path) if _source_path else None


class WorkbookReconciliation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if SOURCE is None or not SOURCE.is_file():
            raise unittest.SkipTest('Private workbook extraction is not present.')
        cls.source = json.loads(SOURCE.read_text())

    def trade(self, row):
        trade = deepcopy(next(t for t in self.source['trades'] if t['source_row'] == row))
        trade['direction'] = trade['direction'].lower()
        trade['sizing_balance'] = 10000.0
        return trade

    def test_only_identified_trades_are_imported(self):
        self.assertEqual({t['source_row'] for t in self.source['trades']}, {9, 10})
        self.assertEqual({t['row'] for t in self.source['excluded_rows']}, {7, 8})

    def test_both_filled_trades_reconcile_to_source(self):
        mapping = {
            'planned_reward_risk': 'planned_rr',
            'break_even_win_rate': 'break_even_win_rate',
            'risk_budget': 'target_risk',
            'required_leverage': 'required_leverage',
            'selected_leverage': 'leverage_setting',
            'notional': 'position_size',
            'margin': 'capital_required',
            'position_size': 'units',
            'net_pnl': 'pnl',
            'realized_r': 'r_multiple',
        }
        for row in (9, 10):
            with self.subTest(source=f'Journal!A{row}:AK{row}'):
                trade = self.trade(row)
                actual = calculations(trade, DEFAULT_RULES)
                for app_key, source_key in mapping.items():
                    self.assertAlmostEqual(
                        actual[app_key], trade['expected_calculations'][source_key], places=6,
                        msg=f'{app_key} differs from Journal row {row}',
                    )
                self.assertAlmostEqual(actual['holding_hours'] * 3600,
                                       trade['expected_calculations']['duration_seconds'], places=5)

    def test_hardcoded_target_risk_and_account_total(self):
        row9 = calculations(self.trade(9), DEFAULT_RULES)
        row10 = calculations(self.trade(10), DEFAULT_RULES)
        self.assertEqual(row9['risk_budget'], 99.98)  # Journal!M9 is an entered override.
        self.assertEqual(row10['risk_budget'], 100.0)  # Journal!M10 = K10 * B2.
        self.assertAlmostEqual(row9['net_pnl'] + row10['net_pnl'], -205.64078431372548, places=7)
        self.assertAlmostEqual(10000 + row9['net_pnl'] + row10['net_pnl'], 9794.359215686274, places=7)

    def test_rule_balance_change_does_not_resize_imported_history(self):
        changed_rules = dict(DEFAULT_RULES, starting_balance=25000)
        for row in (9, 10):
            self.assertEqual(calculations(self.trade(row), DEFAULT_RULES),
                             calculations(self.trade(row), changed_rules))

    def test_original_missing_and_inconsistent_observations_remain_explicit(self):
        trade = self.trade(9)
        self.assertIsNone(trade['future_extreme_price'])
        self.assertGreater(trade['mae_price'], trade['exit_price'])
        issue_ids = {issue['id'] for issue in self.source['issues']}
        self.assertTrue({'mae-inconsistent', 'unknown-timezone', 'summary-row-omission'} <= issue_ids)
        self.assertIsNone(trade['timezone'])


class FinancialBoundaries(unittest.TestCase):
    def trade(self, **updates):
        trade = {
            'symbol': 'TEST/USD', 'direction': 'short', 'status': 'closed',
            'entry_price': 100, 'stop_loss': 110, 'take_profit': 80,
            'entry_time': '2026-01-01T10:00:00', 'exit_time': '2026-01-01T12:00:00',
            'exit_price': 90, 'commission': 5, 'risk_fraction': 0.01,
            'leverage_cap': 10, 'sizing_balance': 10000,
        }
        trade.update(updates)
        return trade

    def test_short_profit_excursions_and_costs(self):
        result = calculations(self.trade(mae_price=105, mfe_price=85), DEFAULT_RULES)
        self.assertEqual(result['position_size'], 10)
        self.assertEqual(result['gross_pnl'], 100)
        self.assertEqual(result['net_pnl'], 95)
        self.assertEqual(result['realized_r'], 0.95)
        self.assertEqual(result['mae_r'], 0.5)
        self.assertEqual(result['mfe_r'], 1.5)
        self.assertEqual(result['planned_reward_risk'], 2)

    def test_unknown_costs_do_not_become_free_execution(self):
        result = calculations(self.trade(commission=None), DEFAULT_RULES)
        self.assertEqual(result['gross_pnl'], 100)
        self.assertIsNone(result['net_pnl'])
        self.assertIsNone(result['realized_r'])

    def test_explicit_quantity_overrides_planned_sizing(self):
        result = calculations(self.trade(quantity=20), DEFAULT_RULES)
        self.assertEqual(result['position_size'], 20)
        self.assertEqual(result['actual_risk'], 200)
        self.assertEqual(result['net_pnl'], 195)
        self.assertEqual(result['realized_r'], 0.975)
        self.assertEqual(result['quantity_basis'], 'entered executed quantity')

    def test_capped_position_r_uses_actual_initial_risk(self):
        result = calculations(self.trade(direction='long', stop_loss=99, take_profit=110,
                                         exit_price=110, commission=0, risk_fraction=0.1,
                                         leverage_cap=1), DEFAULT_RULES)
        self.assertEqual(result['risk_budget'], 1000)
        self.assertEqual(result['actual_risk'], 100)
        self.assertEqual(result['position_size'], 100)
        self.assertEqual(result['net_pnl'], 1000)
        self.assertEqual(result['realized_r'], 10)
        self.assertEqual(result['risk_budget_multiple'], 1)

    def test_entry_exit_time_conventions_and_order_are_validated(self):
        with self.assertRaises(ValidationError):
            validate_trade(self.trade(exit_time='2026-01-01T12:00:00+00:00'))
        with self.assertRaises(ValidationError):
            validate_trade(self.trade(exit_time='2026-01-01T09:59:59'))
        self.assertEqual(validate_trade(self.trade())['entry_time'], '2026-01-01T10:00:00')

    def test_equal_stop_cannot_manufacture_position_or_profit(self):
        result = calculations(self.trade(stop_loss=100), DEFAULT_RULES)
        self.assertIsNone(result['position_size'])
        self.assertIsNone(result['net_pnl'])
        self.assertIsNone(result['planned_reward_risk'])


class WorkbookStoreReconciliation(unittest.TestCase):
    def setUp(self):
        if SOURCE is None or not SOURCE.is_file():
            self.skipTest('Private workbook extraction is not present.')
        self.temp = tempfile.TemporaryDirectory(prefix='workbook-reconciliation-')
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        shutil.copy2(SOURCE, self.directory / 'workbook-source.json')
        self.source_bytes = (self.directory / 'workbook-source.json').read_bytes()
        self.store = Store(self.directory)

    def test_import_and_all_trade_statistics(self):
        state = self.store.state()
        self.assertEqual(state['summary']['trade_count'], 2)
        self.assertEqual(state['summary']['closed_count'], 2)
        self.assertEqual(state['summary']['open_count'], 0)
        self.assertAlmostEqual(state['summary']['net_pnl'], -205.64078431372548, places=7)
        self.assertEqual(state['summary']['win_rate'], 0)
        self.assertAlmostEqual(state['summary']['mean_trade_pnl'], -102.82039215686274, places=7)
        self.assertEqual((self.directory / 'workbook-source.json').read_bytes(), self.source_bytes)

    def test_rule_edit_preserves_original_trade_sizing_and_history(self):
        before = self.store.state()
        self.store.save_rules({'starting_balance': 25000}, before['rules']['revision'])
        after = self.store.state()
        self.assertEqual([t['calculations'] for t in before['trades']],
                         [t['calculations'] for t in after['trades']])
        self.assertTrue(all(not t['analysis_stale'] for t in after['trades']))
        self.assertTrue(all(t['analysis']['rules_revision'] == after['rules']['revision'] for t in after['trades']))
        self.assertEqual((self.directory / 'workbook-source.json').read_bytes(), self.source_bytes)
        self.assertTrue(list((self.directory / 'history').glob('revision-*.json')))

    def test_unknown_fee_blocks_total_without_losing_trade(self):
        state = self.store.state()
        trade = state['trades'][0]
        self.store.save_trade({'id': trade['id'], 'commission': None}, trade['revision'])
        after = self.store.state()
        self.assertEqual(after['summary']['closed_count'], 2)
        self.assertEqual(after['summary']['incomplete_results'], 1)
        self.assertIsNone(after['summary']['net_pnl'])
        self.assertIsNone(after['summary']['win_rate'])

    def test_mixed_currencies_are_not_summed(self):
        state = self.store.state()
        trade = state['trades'][0]
        self.store.save_trade({'id': trade['id'], 'currency': 'GBP'}, trade['revision'])
        summary = self.store.state()['summary']
        self.assertTrue(summary['mixed_currencies'])
        self.assertEqual(summary['currencies'], ['GBP', 'USD'])
        self.assertIsNone(summary['net_pnl'])
        self.assertIsNone(summary['mean_trade_pnl'])
        self.assertEqual(summary['win_rate'], 0)

    def test_saved_trade_preview_keeps_original_sizing_balance(self):
        state = self.store.state()
        trade = next(t for t in state['trades'] if t['source_row'] == 10)
        self.store.save_rules({'starting_balance': 25000}, state['rules']['revision'])
        preview = self.store.preview({'id': trade['id']})
        self.assertEqual(preview['calculations'], trade['calculations'])
        self.assertEqual(preview['sizing_balance'], 10000)


if __name__ == '__main__':
    unittest.main()
