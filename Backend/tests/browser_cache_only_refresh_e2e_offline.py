"""Offline Chrome regression for persisted Vercel CACHE_ONLY refreshes."""

import json
import subprocess
import tempfile
from pathlib import Path

from browser_support import find_chrome, require_linux_network_isolation, serve_offline_frontend

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "Frontend" / "public"
FETCH_ID = "c" * 32
SOURCE_ID = "wikimedia_pageviews_top_per_country"


def main():
    require_linux_network_isolation()
    chrome = find_chrome()
    if not chrome:
        raise SystemExit("Chrome unavailable")

    source = {
        "source_id": SOURCE_ID,
        "display_name": "Wikimedia Pageviews",
        "enabled_for_current_operation": True,
        "adapter_status": "CACHE_AVAILABLE",
        "approval_status": "APPROVED_FOR_VERCEL_SHARED_RUNTIME",
        "delivery_state": "CACHED",
        "record_count": 2,
    }
    capabilities = {
        "contract_version": "1.0",
        "environment_mode": "vercel",
        "deployment_environment": "production",
        "read_only": False,
        "authentication_required": False,
        "public_fetch_enabled": False,
        "fetch_enabled": False,
        "cache_only_enabled": True,
        "cache_only_source_ids": [SOURCE_ID],
        "data_mode": "LIVE",
        "vercel_shared_live": True,
        "sources": [source],
    }
    html = (PUBLIC / "index.html").read_text(encoding="utf-8")
    bridge = """
<script>
const fetchId = '__FETCH_ID__';
const capabilities = __CAPABILITIES__;
const source = __SOURCE__;
const oldDataset = {status:'PARTIAL',sources:[source.source_id],fetched_at:'2026-11-18T00:00:00Z',
  retained_keyword_count:1,snapshot_retained_keyword_count:1};
const freshDataset = {...oldDataset,fetched_at:'2026-11-30T00:00:00Z',
  retained_keyword_count:2,snapshot_retained_keyword_count:2};
window.fetchRequests = [];
window.dashboardReads = 0;
window.collectionReads = [];
window.fetch = (path, options = {}) => {
  const url = String(path);
  const value = url.split('?')[0];
  const method = options.method || 'GET';
  let body = {};
  window.fetchRequests.push({url, path:value, method, body:options.body || null,
    headers:options.headers || {},
    stack:method==='POST'?new Error().stack:null});
  if (value === '/api/health') body = {status:'ok'};
  else if (value === '/api/v1/capabilities') body = capabilities;
  else if (value === '/api/v1/fetches' && method === 'POST') {
    body = {fetch_id:fetchId,status:'QUEUED',data_mode:'LIVE'};
  } else if (value === '/api/v1/fetches/' + fetchId) {
    body = {fetch_id:fetchId,status:'COMPLETED',terminal:true,fetch_mode:'CACHE_ONLY',
      data_mode:'LIVE',collection_input_unchanged:true,finished_at:'2026-11-30T00:00:00Z',
      sources:[source]};
  } else if (value === '/api/v1/dashboard/bootstrap') {
    window.dashboardReads += 1;
    const fresh = window.dashboardReads > 1;
    const count = fresh ? 2 : 1;
    body = {item:fresh ? freshDataset : oldDataset,
      analytics:{keyword_totals:{unique:count,classified:0,unclassified:count},
        active_sources:[],source_volume:[],algorithm_distribution:[]},
      keywords:{items:Array.from({length:count},(_,i)=>({id:'kw'+i,keyword:'keyword '+i,
        source_ids:[source.source_id],evidence_count:1})),total:count,limit:20,offset:0,next_offset:null}};
  } else if (value === '/api/v1/collections') {
    window.collectionReads.push(url);
    body = {items:[],suggestions:[],mode:'AUTO_CREATE',summary:{eligible_keywords:0,
      assigned_keywords:0,unclassified_keywords:0,excluded_keywords:0,classified_keywords:0,
      ambiguous_keywords:0,unknown_keywords:0,ineligible_topic_keywords:0,
      ai_assigned_keywords:0,manually_managed_keywords:0,ai_created_collections:0,sources:[]}};
  } else if (value === '/api/v1/runs/history') body = {items:[]};
  else if (value === '/api/v1/datasets/latest/keywords') body = {items:[],total:2,next_offset:null};
  else if (value === '/api/v1/analytics/overview') body = {keyword_totals:{unique:2},active_sources:[],
    source_volume:[],algorithm_distribution:[]};
  else if (value === '/api/v1/ai/product-ideas') body = {items:[]};
  else if (value === '/api/v1/seasonal-calendar') body = {items:[]};
  return Promise.resolve(new Response(JSON.stringify(body),
    {status:200,headers:{'content-type':'application/json','cache-control':'no-store'}}));
};
</script>
""".replace("__FETCH_ID__", FETCH_ID)
    bridge = bridge.replace("__CAPABILITIES__", json.dumps(capabilities))
    bridge = bridge.replace("__SOURCE__", json.dumps(source))
    check = """
<script>
(async()=>{
  const errors=[];
  const check=(value,message)=>{if(!value)errors.push(message);};
  const wait=(ms)=>new Promise(resolve=>setTimeout(resolve,ms));
  const button=document.querySelector('#open-cache-only-fetch');
  let clickCount=0;
  button?.addEventListener('click',()=>{clickCount+=1;},true);
  const readyUntil=Date.now()+4000;
  while((button?.disabled||button?.hidden)&&Date.now()<readyUntil)await wait(50);
  check(Boolean(button&&!button.disabled&&!button.hidden),'cache-only action is available from saved source cache');
  button?.click();
  const deadline=Date.now()+8000;
  while(Date.now()<deadline&&window.dashboardReads<2)await wait(50);
  while(Date.now()<deadline&&document.querySelector('#keyword-count')?.textContent.trim()!=='2')await wait(50);
  const submissions=window.fetchRequests.filter(request=>request.path==='/api/v1/fetches'&&request.method==='POST');
  check(submissions.length===2,'one enqueue and one bounded Vercel continuation finish the CACHE_ONLY job');
  check(submissions.length===2&&submissions.every(request=>JSON.parse(request.body).mode==='CACHE_ONLY'),
    'both bounded submissions explicitly request CACHE_ONLY mode');
  check(submissions.length===2
    &&submissions[0].headers['Idempotency-Key']===submissions[1].headers['Idempotency-Key']
    &&submissions[1].headers['X-TrendScout-Fetch-Continuation']==='1',
    'the continuation reuses the idempotency key and carries its bounded marker');
  check(window.dashboardReads===2,'terminal cache-only result reloads persisted Dashboard and Keywords once');
  check(document.querySelector('#keyword-count')?.textContent.trim()==='2',
    'updated persisted keyword count is visible');
  check(window.collectionReads.filter(url=>url==='/api/v1/collections').length===1,
    'terminal cache-only result reloads the full persisted Collections snapshot once');
  check(!window.fetchRequests.some(request=>request.path.startsWith('/api/v1/providers/')),
    'cache-only flow never requests a provider endpoint');
  check(!document.querySelector('#demo-discovery-list'),
    'transient discovery list is absent from the persisted Dashboard');
  document.body.setAttribute('data-cache-only-refresh-result',errors.length
    ?'FAIL: '+errors.join('; ')+' | debug: '+JSON.stringify({buttonDisabled:button?.disabled,
      clicks:clickCount,dashboardReads:window.dashboardReads,collectionReads:window.collectionReads,
      posts:window.fetchRequests.filter(request=>request.method==='POST').map(request=>request.stack)})
    :'PASS');
})();
</script>
"""
    html = html.replace("</body>", bridge + check + "</body>")
    with tempfile.TemporaryDirectory(prefix="trendscout-cache-only-refresh-") as directory, \
            serve_offline_frontend(PUBLIC, html) as frontend_url:
        command = [chrome,"--headless","--no-sandbox","--disable-gpu","--disable-background-networking",
            "--disable-extensions","--no-proxy-server","--disable-sync","--disable-component-update",
            "--no-first-run",f"--user-data-dir={directory}/profile","--window-size=1280,900",
            "--virtual-time-budget=10000","--dump-dom",frontend_url]
        result = subprocess.run(command,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=30)
        if result.returncode or 'data-cache-only-refresh-result="PASS"' not in result.stdout:
            marker = result.stdout[result.stdout.find("data-cache-only-refresh-result=") - 200:][:2200]
            raise SystemExit(f"Vercel CACHE_ONLY refresh Chrome E2E failed: {marker}; browser stderr={result.stderr[-700:]}")
    print("Vercel CACHE_ONLY refreshes persisted Dashboard, Keywords and Collections without provider calls: PASS")


if __name__ == "__main__":
    main()
