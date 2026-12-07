"""Network-free behavioral checks for the authorized daily acquisition helper."""
import copy
from datetime import datetime,timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from research_workspace.features.valuation.tools import fetch_provider_data as m

class ProviderCacheChecks(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.run=self.root/'run';self.run.mkdir();self.key='fictional-key-not-a-real-credential';self.args=(self.root,self.run,'fmp','quote','https://financialmodelingprep.com/stable/quote',{'symbol':'MU'},self.key,[self.key],'2026-11-16')
    def tearDown(self):self.tmp.cleanup()
    def test_credentials_decode_only_selected_api_fields(self):
        path = self.root / "fictional.env"
        path.write_bytes(
            b"STOCK_ANALYSIS_PASSWORD=\xff\n"
            b"FINNHUB_API_KEY='unfinished\n"
            b"export FMP_API_KEY = 'fixture-fmp'\r\n"
            b"ALPHAVANTAGE_API_KEY=fixture-alpha # example\n"
        )
        selected = ["fmp", "alphavantage", "equibles"]
        with patch.dict(m.os.environ, {"FMP_API_KEY": "fixture-override"}, clear=True):
            self.assertEqual(m.credentials(path, selected), {
                "fmp": "fixture-override", "alphavantage": "fixture-alpha", "equibles": None,
            })
        with self.assertRaisesRegex(ValueError, "Malformed quoted credential"):
            m.credentials(path, ["finnhub"])

    def test_same_day_success_is_reused_without_second_network_call(self):
        with patch.object(m,'network',return_value=(200,[{'symbol':'MU','price':10}],{})) as net:
            a=m.fetch_one(*self.args);b=m.fetch_one(*self.args)
            self.assertFalse(a['cache_hit']);self.assertTrue(b['cache_hit']);self.assertEqual(net.call_count,1);self.assertEqual(a['response_sha256'],b['response_sha256'])
    def test_provider_entitlement_error_is_cached_too(self):
        with patch.object(m,'network',return_value=(403,{'Error Message':'Subscription upgrade required'},{})) as net:
            a=m.fetch_one(*self.args);b=m.fetch_one(*self.args)
            self.assertEqual(a['result'],'not_entitled');self.assertTrue(b['cache_hit']);self.assertEqual(net.call_count,1)
    def test_transport_error_is_cached(self):
        with patch.object(m,'network',return_value=(None,{'error':'Network failure'},{})) as net:
            m.fetch_one(*self.args);m.fetch_one(*self.args);self.assertEqual(net.call_count,1)
    def test_corrupt_cache_fails_without_refetch(self):
        with patch.object(m,'network',return_value=(200,[{'symbol':'MU'}],{})) as net:
            a=m.fetch_one(*self.args);(self.root/a['response_path']).write_text('tampered')
            with self.assertRaisesRegex(ValueError,'hash mismatch'):m.fetch_one(*self.args)
            self.assertEqual(net.call_count,1)
    def test_changed_symbol_day_or_key_is_a_distinct_request(self):
        with patch.object(m,'network',return_value=(200,[{'symbol':'MU'}],{})) as net:
            m.fetch_one(*self.args)
            for field,value in [(5,{'symbol':'AAPL'}),(8,'2026-11-17'),(6,'different-fictional-key')]:
                args=list(self.args);args[field]=value;m.fetch_one(*args)
            self.assertEqual(net.call_count,4)
            self.assertTrue(m.fetch_one(*self.args)['cache_hit']);self.assertEqual(net.call_count,4)
    def test_redaction_removes_actual_and_encoded_key(self):
        key='fictional/credential+value';x={key:'echoed as a field name','apikey':key,'nested':['url?apikey='+m.parse.quote(key,safe=''),key]}
        result=json.dumps(m.redact(x,[key]));self.assertNotIn(key,result);self.assertNotIn(m.parse.quote(key,safe=''),result)
    def test_offline_cache_miss_never_calls_network(self):
        with patch.object(m,'network') as net:
            with self.assertRaisesRegex(ValueError,'offline mode'):m.fetch_one(*self.args,offline=True)
            net.assert_not_called()
    def test_incomplete_journal_blocks_retry(self):
        with patch.object(m,'network',side_effect=RuntimeError('simulated interrupted attempt')):
            with self.assertRaises(RuntimeError):m.fetch_one(*self.args)
        with patch.object(m,'network') as net:
            with self.assertRaisesRegex(ValueError,'missing'):m.fetch_one(*self.args)
            net.assert_not_called()
    def test_unexpected_failure_preserves_partial_run_manifest(self):
        with patch.object(m,'network',side_effect=[(200,[{'symbol':'MU'}],{}),RuntimeError('simulated')]):
            path,manifest=m.run('MU',self.root,{'fmp':self.key},['fmp'])
        self.assertTrue(path.is_file());self.assertEqual(manifest['collection_status'],'failed');self.assertEqual(len(manifest['requests']),2)
        self.assertEqual(manifest['requests'][-1]['result'],'request_incomplete')
    def test_transport_body_failure_is_a_safe_cached_outcome(self):
        with patch.object(m.request,'build_opener') as opener:
            opener.return_value.open.side_effect=m.HTTPException('fictional body read failure')
            status,payload,headers=m.network('https://example.invalid',{},self.key,[self.key])
            self.assertIsNone(status);self.assertNotIn(self.key,json.dumps(payload))
    def test_provider_messages_are_not_mistaken_for_valid_data(self):
        self.assertEqual(m.classify(200,{'Information':'This is a premium endpoint'}),'not_entitled')
        self.assertEqual(m.classify(200,{'Information':'25 requests per day limit'}),'rate_limited')
        self.assertEqual(m.classify(200,{'Error Message':'Invalid API call'}),'provider_error')
        self.assertEqual(m.classify(200,{'Error Message':'Invalid API KEY'}),'invalid_credential')
        self.assertEqual(m.classify(200,{'non_json_response':'<html>error</html>'}),'invalid_response')

    def test_forecast_only_preserves_existing_cache_identity_and_omits_unrelated_endpoints(self):
        keys = {p: self.key for p in ['fmp', 'alphavantage']}
        with patch.object(m, 'network', return_value=(200, {'sample': 'fixture'}, {})) as net:
            m.run('EXAMPLE', self.root, keys, list(keys), endpoints=['analyst_estimates', 'earnings_estimates'])
            _, manifest = m.run('EXAMPLE', self.root, keys, list(keys), forecast_only=True)
        self.assertEqual(net.call_count, 2)
        self.assertEqual(manifest['cache_hits'], 2)
        self.assertEqual([r['endpoint_id'] for r in manifest['requests']], ['analyst_estimates', 'earnings_estimates'])
        with self.assertRaisesRegex(ValueError, 'Only forecast'):
            m.run('EXAMPLE', self.root, keys, list(keys), forecast_only=True, endpoints=['quote'])

    def test_equibles_pins_snapshot_and_reuses_all_pages_offline(self):
        first = {'ticker': 'EXAMPLE', 'snapshotId': 'snapshot-a', 'data': [{'unit': 'USD'}],
                 'meta': {'offset': 0, 'count': 1, 'hasMore': True}}
        second = dict(first, meta={'offset': 1, 'count': 1, 'hasMore': False})
        keys = {'equibles': self.key}
        with patch.object(m, 'network', side_effect=[(200, first, {}), (200, second, {})]) as net:
            _, manifest = m.run('EXAMPLE', self.root, keys, ['equibles'], forecast_only=True)
            _, replay = m.run('EXAMPLE', self.root, keys, ['equibles'], forecast_only=True, offline=True)
        self.assertTrue(net.call_args_list[0].args[0].endswith('/stocks/EXAMPLE/analyst-estimates'))
        self.assertEqual(net.call_args_list[0].args[1], {'limit': '100'})
        self.assertEqual(net.call_args_list[1].args[1], {'limit': '100', 'offset': '1', 'snapshotId': 'snapshot-a'})
        self.assertEqual(manifest['network_requests'], 2)
        self.assertEqual(replay['cache_hits'], 2)
        self.assertEqual(replay['network_requests'], 0)

    def test_equibles_invalid_pages_stop_and_remain_reproducible(self):
        first = {'ticker': 'EXAMPLE', 'snapshotId': 'a', 'data': [{'period': 'FY2027'}],
                 'meta': {'offset': 0, 'count': 1, 'hasMore': True}}
        wrong_snapshot = dict(first, snapshotId='b', meta={'offset': 1, 'count': 1, 'hasMore': False})
        with patch.object(m, 'network', side_effect=[(200, first, {}), (200, wrong_snapshot, {})]) as net:
            for offline in [False, True]:
                _, manifest = m.run('EXAMPLE', self.root, {'equibles': self.key}, ['equibles'], offline, forecast_only=True)
                self.assertEqual(manifest['requests'][-1]['result'], 'invalid_response')
                self.assertIn('changed snapshots', manifest['requests'][-1]['validation_issue'])
            self.assertEqual(net.call_count, 2)

    def test_optional_forecast_routes_use_declared_auth_and_company_identifiers(self):
        with patch.object(m.request, 'build_opener') as opener:
            opener.return_value.open.side_effect = m.HTTPException('offline synthetic fixture')
            for provider in ['finnhub', 'eodhd', 'equibles', 'moomoo']:
                for _, template, extra in m.PLAN[provider]:
                    url, params = m.endpoint_request(provider, template, extra, 'EXAMPLE', None, 'US')
                    m.network(url, params, self.key, [self.key])
                    req = opener.return_value.open.call_args.args[0]
                    if provider == 'eodhd':
                        self.assertEqual(params['symbols'], 'EXAMPLE.US')
                        self.assertEqual(m.parse.parse_qs(m.parse.urlsplit(req.full_url).query)['api_token'], [self.key])
                    elif provider == 'finnhub':
                        self.assertEqual(params, {'symbol': 'EXAMPLE', 'freq': 'annual'})
                        self.assertEqual(req.get_header('X-finnhub-token'), self.key)
                    else:
                        self.assertEqual(req.get_header('Authorization'), 'Bearer ' + self.key)
                        self.assertNotIn(self.key, req.full_url)
                    if provider == 'moomoo':
                        self.assertTrue(url.endswith('/quote/US.EXAMPLE/financials/estimate'))
                        self.assertEqual(params['period_type'], 'ANNUAL')
                        self.assertEqual(params['fut_count'], '5')
                    self.assertNotIn(self.key, str(params))

    def test_empty_forecasts_and_provider_errors_do_not_count_as_data(self):
        self.assertEqual(m.classify(200, {'data': []}, 'finnhub'), 'no_data')
        self.assertEqual(m.classify(200, {'data': []}, 'equibles'), 'no_data')
        self.assertEqual(m.classify(200, {'trends': [[]]}, 'eodhd'), 'no_data')
        self.assertEqual(m.classify(200, {'ret_code': -3, 'ret_msg': 'invalid parameter'}, 'moomoo'), 'provider_error')
        self.assertEqual(m.classify(200, {'ret_code': 0, 'ret_msg': 'success', 'data': {'future_estimates': []}}, 'moomoo'), 'no_data')
        self.assertEqual(m.classify(200, {'code': 0, 'message': 'OK', 'data': {'future_estimates': [{}]}}, 'moomoo'), 'data_received')

if __name__=='__main__':unittest.main()
