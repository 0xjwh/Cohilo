#!/usr/bin/env python3
"""Authorized provider access check with a daily evidence cache; not a report engine.

Example: python -m research_workspace.features.valuation.tools.fetch_provider_data --symbol MU --credential-file data/valuation/.env.local
Only credentials for explicitly selected providers are read. Keys never appear in saved URLs.
"""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib import request, parse, error
from zoneinfo import ZoneInfo

from ..paths import RESOURCE_ROOT, default_data_root
FISCAL_STREET_URL = 'https://api.fiscal.ai/v1/company/estimates/street'
EODHD_TRENDS_URL = 'https://eodhd.com/api/calendar/trends'
EQUIBLES_ESTIMATES_URL = 'https://api.equibles.com/v1/stocks/{symbol}/analyst-estimates'
MOOMOO_ESTIMATES_URL = 'https://webapi.moomoo.com/api/v1.0/quote/{symbol}/financials/estimate'
DEFAULT_PROVIDERS = ['fmp', 'alphavantage']
DEFAULT_CACHE_TIMEZONE = 'Europe/London'
PLAN = {
    'fmp': [
        ('quote', 'https://financialmodelingprep.com/stable/quote', {}),
        ('analyst_estimates', 'https://financialmodelingprep.com/stable/analyst-estimates', {'period':'annual','page':'0','limit':'10'}),
        ('income_statement', 'https://financialmodelingprep.com/stable/income-statement', {'period':'annual','limit':'5'}),
    ],
    'alphavantage': [
        ('earnings_estimates', 'https://www.alphavantage.co/query', {'function':'EARNINGS_ESTIMATES'}),
        ('earnings', 'https://www.alphavantage.co/query', {'function':'EARNINGS'}),
        ('income_statement', 'https://www.alphavantage.co/query', {'function':'INCOME_STATEMENT'}),
    ],
    'fiscal_ai': [('street_consensus', FISCAL_STREET_URL, {})],
    'finnhub': [
        ('eps_estimates', 'https://finnhub.io/api/v1/stock/eps-estimate', {'freq': 'annual'}),
        ('revenue_estimates', 'https://finnhub.io/api/v1/stock/revenue-estimate', {'freq': 'annual'}),
    ],
    'eodhd': [('estimate_trends', EODHD_TRENDS_URL, {'fmt': 'json'})],
    'equibles': [('analyst_estimates', EQUIBLES_ESTIMATES_URL, {'limit': '100'})],
    'moomoo': [
        ('eps_estimates', MOOMOO_ESTIMATES_URL, {'estimate_type': 'EPS_GAAP', 'period_type': 'ANNUAL', 'fut_count': '5', 'hist_count': '0'}),
        ('revenue_estimates', MOOMOO_ESTIMATES_URL, {'estimate_type': 'REVENUE', 'period_type': 'ANNUAL', 'fut_count': '5', 'hist_count': '0'}),
    ],
}
FORECAST_ENDPOINTS = {'analyst_estimates', 'earnings_estimates', 'street_consensus',
                      'estimate_trends', 'eps_estimates', 'revenue_estimates'}
ENV_NAMES = {'fmp': 'FMP_API_KEY', 'alphavantage': 'ALPHAVANTAGE_API_KEY',
             'fiscal_ai': 'FISCAL_AI_API_KEY', 'equibles': 'EQUIBLES_API_KEY',
             'finnhub': 'FINNHUB_API_KEY', 'eodhd': 'EODHD_API_KEY', 'moomoo': 'MOOMOO_ACCESS_TOKEN'}

def utcnow(): return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00','Z')
def sha(data): return hashlib.sha256(data).hexdigest()
def load(path): return json.loads(path.read_text())
def atomic_json(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile('w',dir=path.parent,delete=False,encoding='utf-8') as f:
        json.dump(data,f,indent=2,allow_nan=False);f.write('\n');name=f.name
    os.replace(name,path)

@contextmanager
def locked(path):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        try: yield
        finally: fcntl.flock(f,fcntl.LOCK_UN)

def credentials(path, providers):
    names = {provider: ENV_NAMES[provider] for provider in providers}
    allowed = {name.encode("ascii"): name for name in names.values()}
    values = {}
    if path.is_file():
        with path.open("rb") as stream:
            for line in stream:
                assignment = re.match(rb"^[ \t]*(?:export[ \t]+)?([A-Z][A-Z0-9_]*)[ \t]*=", line)
                if not assignment or assignment[1] not in allowed:
                    continue
                try:
                    value = line[assignment.end():].decode("utf-8").strip()
                except UnicodeDecodeError:
                    raise ValueError("Invalid credential encoding; key value withheld.") from None
                if value.startswith(('"', "'")):
                    if len(value) < 2 or not value.endswith(value[0]):
                        raise ValueError("Malformed quoted credential; key value withheld.")
                    value = value[1:-1]
                else:
                    value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
                if value and not any(char.isspace() for char in value):
                    values[allowed[assignment[1]]] = value
    return {provider: os.environ.get(name) or values.get(name) for provider, name in names.items()}

def redact(value, secrets):
    if isinstance(value,dict):
        return {redact(k,secrets):('[REDACTED]' if re.sub(r'[^a-z]','',k.lower()) in {'apikey','xapikey','token','apitoken','accesstoken','refreshtoken','xfinnhubtoken','authorization'} else redact(v,secrets)) for k,v in value.items()}
    if isinstance(value,list):return [redact(v,secrets) for v in value]
    if isinstance(value,str):
        for secret in secrets:
            if secret:
                for variant in {secret,parse.quote(secret,safe=''),parse.quote_plus(secret)}:value=value.replace(variant,'[REDACTED]')
        return re.sub(r'([?&](?:api_?key|(?:api_|access_)?token)=)[^&\s"<>]+',r'\1[REDACTED]',value,flags=re.I)
    return value

def classify(status,payload,provider=None):
    if status is None:return 'transport_error'
    msg=''
    if isinstance(payload,dict):
        messages=[str(v) for k,v in payload.items() if v and k.lower() in ['error message','error','errors','information','note','message']]
        if provider == 'moomoo' and payload.get('ret_msg'):
            messages.append(str(payload['ret_msg']))
        msg=' '.join(messages).lower()
    if any(t in msg for t in ['invalid api key','invalid apikey','invalid key']) or ('api key' in msg and 'invalid' in msg):return 'invalid_credential'
    if status==429 or ('rate' in msg and 'limit' in msg) or '25 requests' in msg:return 'rate_limited'
    if status in (402,403) or any(t in msg for t in ['premium','subscription','upgrade','restricted','not available under','not available for your']):return 'not_entitled'
    if status>=400:return 'http_error'
    if isinstance(payload,dict) and 'non_json_response' in payload:return 'invalid_response'
    if provider == 'moomoo' and isinstance(payload, dict):
        if str(payload.get('ret_code', payload.get('code', 0))) != '0':
            return 'no_data' if 'no data' in msg or 'no_data' in msg else 'provider_error'
        if msg in {'ok', 'success'}:
            msg = ''
    if msg:return 'provider_error'
    if payload in ({},[],None):return 'no_data'
    if isinstance(payload, dict):
        if provider in {'finnhub', 'equibles'} and payload.get('data') == []:return 'no_data'
        if provider == 'eodhd' and payload.get('trends') in ([], [[]]):return 'no_data'
        if provider == 'moomoo' and isinstance(payload.get('data'), dict) and payload['data'].get('future_estimates') == []:return 'no_data'
    return 'data_received'

class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):return None

def network(url,params,key,secrets):
    query=dict(params)
    request_headers={'User-Agent':'EvaluationTool authorized research','Accept':'application/json'}
    host = parse.urlsplit(url).hostname
    if url == FISCAL_STREET_URL:
        request_headers['X-Api-Key'] = key
    elif host in {'api.equibles.com', 'webapi.moomoo.com'}:
        request_headers['Authorization'] = 'Bearer ' + key
    elif host == 'finnhub.io':
        request_headers['X-Finnhub-Token'] = key
    elif url == EODHD_TRENDS_URL:
        query['api_token'] = key
    else:
        query['apikey'] = key
    req=request.Request(url+'?'+parse.urlencode(query), headers=request_headers)
    opener=request.build_opener(NoRedirect())
    try:
        with opener.open(req,timeout=30) as r:status=r.status;raw=r.read(12_000_001);headers=r.headers
        if len(raw)>12_000_000:return None,{'error':'Response exceeded local size limit.'},{}
    except error.HTTPError as exc:
        status=exc.code;headers=exc.headers
        try:raw=exc.read(1_000_000)
        except (HTTPException,TimeoutError,OSError):return None,{'error':'Network body read failed; URL and key withheld.'},{}
    except (error.URLError,HTTPException,TimeoutError,OSError):
        return None,{'error':'Network or timeout failure; request URL and key withheld.'},{}
    text=raw.decode('utf-8',errors='replace')
    try: payload=json.loads(text,parse_constant=lambda value: (_ for _ in ()).throw(ValueError('Non-finite provider JSON')))
    except (json.JSONDecodeError,ValueError):payload={'non_json_response':text}
    return status,redact(payload,secrets),redact({'content_type':headers.get('Content-Type'),'provider_response_date':headers.get('Date'),'etag':headers.get('ETag'),'last_modified':headers.get('Last-Modified')},secrets)

def safe_cached(cache_root, record):
    path=(cache_root/record['response_path']).resolve()
    if not path.is_relative_to(cache_root.resolve()) or not path.is_file():raise ValueError('Cached response missing or unsafe; no automatic refetch.')
    if sha(path.read_bytes())!=record['response_sha256']:raise ValueError('Cached response hash mismatch; no automatic refetch.')
    return record

def fetch_one(cache_root,run_dir,provider,endpoint,url,params,key,secrets,day,offline=False,delay=0,cache_timezone=DEFAULT_CACHE_TIMEZONE):
    identity={'provider':provider,'endpoint':url,'parameters':dict(sorted(params.items())),'credential_fingerprint':sha((provider+'\0'+key).encode()),'cache_date':day,'date_timezone':cache_timezone}
    request_id=sha(json.dumps(identity,sort_keys=True,separators=(',',':')).encode())
    index_path=cache_root/'cache_index.json'
    with locked(cache_root/'.locks'/(request_id+'.lock')):
        with locked(cache_root/'.index.lock'):
            index=load(index_path) if index_path.is_file() else {'schema_version':'1.0.0','requests':{}}
            record=index['requests'].get(request_id)
        if record:
            safe_cached(cache_root,record)
            return dict(record,cache_hit=True,cache_checked_at=utcnow())
        if offline:raise ValueError('No valid same-day cached response; offline mode made no request.')
        if delay:time.sleep(delay)
        response_path=run_dir/(provider+'_'+endpoint+'_'+request_id[:12]+'.response.json')
        # Journal before sending so an interrupted attempt cannot silently refetch today.
        started=dict(identity,request_id=request_id,endpoint_id=endpoint,requested_at=utcnow(),http_status=None,result='request_incomplete',response_path=str(response_path.relative_to(cache_root)),response_sha256=None)
        with locked(cache_root/'.index.lock'):
            index=load(index_path) if index_path.is_file() else {'schema_version':'1.0.0','requests':{}}
            index['requests'][request_id]=started;atomic_json(index_path,index)
        status,payload,headers=network(url,params,key,secrets)
        observed=utcnow();result=classify(status,payload,provider)
        response_path=run_dir/(provider+'_'+endpoint+'_'+request_id[:12]+'.response.json')
        atomic_json(response_path,payload)
        record=dict(identity,request_id=request_id,endpoint_id=endpoint,requested_at=observed,http_status=status,result=result,response_path=str(response_path.relative_to(cache_root)),response_sha256=sha(response_path.read_bytes()),response_bytes=response_path.stat().st_size,redacted=True,**headers)
        atomic_json(run_dir/(provider+'_'+endpoint+'_'+request_id[:12]+'.request.json'),record)
        with locked(cache_root/'.index.lock'):
            index=load(index_path) if index_path.is_file() else {'schema_version':'1.0.0','requests':{}}
            index['requests'][request_id]=record;atomic_json(index_path,index)
        return dict(record,cache_hit=False)

def endpoint_request(provider, url, extra, symbol, fiscal_exchange, provider_market):
    if provider == 'fiscal_ai':
        return url, dict(extra, ticker=symbol, exchange=fiscal_exchange)
    if provider == 'equibles':
        return url.format(symbol=parse.quote(symbol, safe='')), dict(extra)
    if provider == 'eodhd':
        return url, dict(extra, symbols=f'{symbol}.{provider_market}')
    if provider == 'moomoo':
        return url.format(symbol=f'{provider_market}.{parse.quote(symbol, safe="")}'), dict(extra)
    return url, dict(extra, symbol=symbol)

def next_equibles_page(payload, params, symbol):
    """Pin subsequent pages to the first reading, including when it came from cache."""
    if not isinstance(payload, dict) or payload.get('ticker') != symbol:
        raise ValueError('Equibles returned an unexpected security.')
    meta = payload.get('meta')
    rows = payload.get('data')
    if not isinstance(meta, dict) or not isinstance(rows, list) or type(meta.get('hasMore')) is not bool:
        raise ValueError('Missing Equibles estimate-page metadata.')
    offset = int(params.get('offset', 0))
    count = meta.get('count')
    if meta.get('offset') != offset or type(count) is not int or count != len(rows) or count > int(params['limit']):
        raise ValueError('Equibles estimate count or offset does not match the requested page.')
    snapshot = payload.get('snapshotId')
    if 'snapshotId' in params and snapshot != params['snapshotId']:
        raise ValueError('Equibles changed snapshots during pagination.')
    if not meta['hasMore']:
        return None
    if not isinstance(snapshot, str) or not snapshot or count < 1 or offset + count > 100_000:
        raise ValueError('Equibles did not provide a usable continuation for this snapshot.')
    return dict(params, offset=str(offset + count), snapshotId=snapshot)

def run(symbol,cache_root,keys,providers,offline=False,clock=None,endpoints=None,fiscal_exchange=None,
        cache_timezone=DEFAULT_CACHE_TIMEZONE,forecast_only=False,provider_market=None):
    if 'fiscal_ai' in providers and not fiscal_exchange:
        raise ValueError('Supply the primary listing exchange for Fiscal.ai.')
    if {'eodhd', 'moomoo'}.intersection(providers) and not re.fullmatch(r'[A-Z0-9]{1,12}', provider_market or ''):
        raise ValueError('Supply the provider market code for EODHD or Moomoo.')
    if forecast_only and endpoints and not set(endpoints) <= FORECAST_ENDPOINTS:
        raise ValueError('Only forecast endpoints can be selected in forecast-only mode.')
    stamp=clock or datetime.now(timezone.utc);day=stamp.astimezone(ZoneInfo(cache_timezone)).date().isoformat()
    run_id=stamp.strftime('%Y%m%dT%H%M%S.%fZ');run_dir=cache_root/day/run_id;run_dir.mkdir(parents=True,exist_ok=False)
    entries=[];missing=[];fatal_issue=False;secrets=[k for k in keys.values() if k]
    for provider in providers:
        key=keys.get(provider)
        if not key:missing.append({'provider':provider,'result':'not_configured','credential_env':ENV_NAMES[provider]});continue
        network_count=0
        for endpoint,url,extra in PLAN[provider]:
            if endpoints and endpoint not in endpoints:continue
            if forecast_only and endpoint not in FORECAST_ENDPOINTS:continue
            url, params = endpoint_request(provider, url, extra, symbol, fiscal_exchange, provider_market)
            try:
                while params is not None:
                    rec=fetch_one(cache_root,run_dir,provider,endpoint,url,params,key,secrets,day,offline,delay=15 if provider=='alphavantage' and network_count else 0,cache_timezone=cache_timezone)
                    if not rec['cache_hit']:network_count+=1
                    entries.append(rec)
                    if provider != 'equibles' or rec['result'] != 'data_received':
                        break
                    payload = load(cache_root / rec['response_path'])
                    try:
                        params = next_equibles_page(payload, params, symbol)
                    except ValueError as exc:
                        entries[-1] = dict(rec, validation_issue=str(exc), result='invalid_response')
                        break
            except ValueError as exc:entries.append({'provider':provider,'endpoint_id':endpoint,'result':'cache_integrity_or_missing','message':str(exc),'cache_hit':False,'http_status':None})
            except Exception as exc:
                entries.append({'provider':provider,'endpoint_id':endpoint,'result':'request_incomplete','message':'Unexpected acquisition failure; exception text withheld. Inspect the request journal before any retry.','exception_type':type(exc).__name__,'cache_hit':False,'http_status':None})
                fatal_issue=True;break
        if fatal_issue:break
    manifest={'schema_version':'1.0.0','run_id':run_id,'symbol':symbol,'cache_date':day,'date_timezone':cache_timezone,'started_at':stamp.isoformat(),'completed_at':utcnow(),'collection_status':'failed' if fatal_issue else 'completed','network_request_count_may_be_incomplete':fatal_issue,'scope':'Provider access and data collection only. No valuation or report generation.','requests':entries,'not_configured':missing,'network_requests':sum(not e.get('cache_hit',False) and 'requested_at' in e for e in entries),'cache_hits':sum(e.get('cache_hit',False) for e in entries),'redaction':'Saved request metadata and response evidence exclude actual API keys.'}
    if forecast_only:
        manifest['scope'] = 'Forecast endpoints only. No historical statements, quote endpoints, valuation or report.'
    atomic_json(run_dir/'run.json',manifest)
    latest_path=cache_root/'latest.json'
    latest=load(latest_path) if latest_path.is_file() else {}
    symbols=latest.get('symbols',{})
    entry={'run_manifest_path':str((run_dir/'run.json').relative_to(cache_root)),'cache_date':day,'run_id':run_id,'symbol':symbol}
    symbols[symbol]=entry
    atomic_json(latest_path,dict(entry,symbols=symbols))
    return run_dir/'run.json',manifest

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--symbol',default='MU');ap.add_argument('--credential-file',type=Path,required=True);ap.add_argument('--output-root',type=Path);ap.add_argument('--providers',nargs='+',choices=list(PLAN));ap.add_argument('--offline-only',action='store_true');ap.add_argument('--endpoints',nargs='+',choices=sorted({x[0] for v in PLAN.values() for x in v}))
    ap.add_argument('--forecast-only', action='store_true', help='Collect only estimates from explicitly named providers.')
    ap.add_argument('--provider-market', type=str.upper, help='Provider market code for EODHD or Moomoo, e.g. US. Supply the bare ticker with --symbol.')
    ap.add_argument('--fiscal-exchange', type=str.upper, help='Fiscal.ai primary exchange code (for example, NASDAQ).')
    args=ap.parse_args()
    if args.forecast_only and not args.providers:
        ap.error('Use --providers to name the API credentials authorized for this forecast-only check.')
    if args.forecast_only and args.endpoints and not set(args.endpoints) <= FORECAST_ENDPOINTS:
        ap.error('Only forecast endpoints can be selected with --forecast-only.')
    if not args.providers:
        args.providers = DEFAULT_PROVIDERS
    if {'eodhd', 'moomoo'}.intersection(args.providers) and not re.fullmatch(r'[A-Z0-9]{1,12}', args.provider_market or ''):
        ap.error('--provider-market is required for eodhd and moomoo (e.g. US).')
    symbol=args.symbol.upper()
    if not re.fullmatch(r'[A-Z0-9.^_-]{1,24}',symbol):raise SystemExit('Invalid symbol')
    if 'fiscal_ai' in args.providers and not re.fullmatch(r'[A-Z0-9]{2,12}',args.fiscal_exchange or ''):
        ap.error('--fiscal-exchange is required for fiscal_ai')
    profile=load(RESOURCE_ROOT/'config/providers.json');enabled={p['id'] for p in profile['providers'] if p['enabled']}
    if not set(args.providers)<=enabled:raise SystemExit('Requested provider is not selected in config/providers.json')
    try:
        policy = load(RESOURCE_ROOT / 'config/api_cache.json')
        default_root = default_data_root() / policy['default_cache_root_template'].format(ticker=symbol)
        cache_root = (args.output_root or default_root).resolve()
        keys = credentials(args.credential_file.resolve(), args.providers)
        path, manifest = run(
            symbol, cache_root, keys, args.providers, args.offline_only,
            endpoints=args.endpoints, fiscal_exchange=args.fiscal_exchange,
            cache_timezone=policy['date_timezone'], forecast_only=args.forecast_only,
            provider_market=args.provider_market,
        )
    except Exception as exc:
        # No exception object that could contain a credentialed URL is emitted.
        raise SystemExit('Provider collection failed before a safe run manifest could be completed: '+type(exc).__name__)
    print(json.dumps({'run_manifest':str(path),'cache_date':manifest['cache_date'],'network_requests':manifest['network_requests'],'cache_hits':manifest['cache_hits'],'outcomes':[{'provider':e['provider'],'endpoint':e['endpoint_id'],'result':e['result'],'http_status':e['http_status']} for e in manifest['requests']],'not_configured':manifest['not_configured']},indent=2))

if __name__=='__main__':main()
