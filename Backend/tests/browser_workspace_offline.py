"""Offline Chrome checks for the bilingual workspace with scoped API fixtures."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from browser_support import find_chrome, require_linux_network_isolation, serve_offline_frontend

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "Frontend" / "public"
RUN_A = "a" * 32

FAKE = r"""<script>
window.testRequests=[];window.pwned=false;window.syntheticAiFixtureResponses=0;window.fixtureResearch=[];window.fixtureSchedules=[];window.fixtureNiches=[];window.fixtureCalendarConfig={};window.fixtureWatchlist=[
  {id:'watch-keyword',entity_type:'KEYWORD',entity_id:'c'.repeat(64),label:'Fixture topic',baseline:{label:'Fixture topic',source:'fixture',observed_at:'2026-11-20',data_mode:'SYNTHETIC',metric:10,provider_rank:2},current:{label:'Fixture topic',source:'fixture',observed_at:'2026-11-29',data_mode:'SYNTHETIC',metric:16,provider_rank:1},change_state:'CHANGED',created_at:'2026-11-20T00:00:00Z'},
  {id:'watch-niche',entity_type:'NICHE',entity_id:'apartment renters',label:'Apartment renters',baseline:{observation_status:'NOT_AVAILABLE'},current:null,change_state:'UNAVAILABLE',created_at:'2026-11-21T00:00:00Z'}
];window.fixtureProductIdeas=[
  {id:'product-idea-fixture',source_ref:'fixture:0',recommendation:{product_name:'Saved fixture organizer',product_category:'Home storage',related_keyword_ids:['c'.repeat(64)],supporting_evidence_ids:[],why_this_product:'Synthetic evidence supports a research question.',consumer_segment:'Apartment renters',seasonality:'Check seasonal variation.',possible_materials:['Recycled fabric'],manufacturing_considerations:['Review production constraints.'],export_considerations:['Check current export rules.'],competition_risks:['Review competitors.'],ip_risks:['Check protected designs.'],regulatory_risks:['Verify requirements.'],uncertainty:'No demand is validated.',research_steps:['Interview users.'],related_context:[{keyword_id:'c'.repeat(64),keyword:'Fixture topic',categories:[{id:'gaming',name:'Gaming'}],collections:[{id:'collection-a',name:'Fixture Collection A'}]}]},lineage:{result_expires_at:'2027-01-01T00:00:00+00:00'},user_edits:{},status:'SAVED',is_favorite:false,created_at:'2026-11-20T00:00:00Z',updated_at:'2026-11-20T00:00:00Z',display:{product_name:'Saved fixture organizer',product_category:'Home storage',related_keyword_ids:['c'.repeat(64)],supporting_evidence_ids:[],why_this_product:'Synthetic evidence supports a research question.',consumer_segment:'Apartment renters'},evidence_status:'CURRENT'}
];window.fixtureAiRecommendation={product_name:'Synthetic travel organizer',product_category:'Travel accessories',related_keyword_ids:['c'.repeat(64)],related_context:[{keyword_id:'c'.repeat(64),keyword:'Synthetic travel keyword',categories:[{id:'gaming',name:'Gaming'}],collections:[{id:'collection-a',name:'Fixture Collection A'}]}],supporting_evidence_ids:['synthetic-evidence-1'],why_this_product:'A saved trend signal creates a testable research question.',consumer_segment:'Frequent travelers',seasonality:'Check travel-season variation.',possible_materials:['Recycled fabric'],manufacturing_considerations:['Review production capacity.'],export_considerations:['Check current export requirements.'],competition_risks:['Compare current listings.'],ip_risks:['Check protected designs.'],regulatory_risks:['Verify applicable requirements.'],uncertainty:'Synthetic fixture; no market demand is established.',research_steps:['Interview target users.'],target_market:'US-targeted research framing',marketplace_research_links:[{marketplace:'Amazon US',url:'https://www.amazon.com/s?k=fixture'},{marketplace:'Etsy',url:'https://www.etsy.com/search?q=fixture'},{marketplace:'Walmart',url:'https://www.walmart.com/search?q=fixture'},{marketplace:'AliExpress',url:'https://www.aliexpress.com/wholesale?SearchText=fixture'},{marketplace:'Alibaba',url:'https://www.alibaba.com/trade/search?SearchText=fixture'},{marketplace:'Unsafe test destination',url:'https://example.invalid'}]};window.fixtureSchedules=[];window.fixtureSuggestions=[
  {id:'proposal-a',name:'Fixture proposal A',description:'Initial generated description',reason:'The saved fixture has related evidence.',support_ids:['a'.repeat(64),'b'.repeat(64),'c'.repeat(64),'d'.repeat(64),'e'.repeat(64),'f'.repeat(64)]},
  {id:'proposal-b',name:'Fixture proposal B',description:'Dismissal fixture',support_ids:[]}
];window.holdCapabilities=true;window.releaseCapabilities=null;
window.fetch=(path,opts={})=>{
  const request={path:String(path),method:opts.method||'GET',headers:opts.headers||{},body:opts.body||null};
  testRequests.push(request);
  const p=request.path;
  if(p.startsWith('/api/v1/seasonal-calendar?')&&request.method==='GET'){
    const config=window.fixtureCalendarConfig;const preparation=new Date('2027-11-25T00:00:00Z');preparation.setUTCDate(preparation.getUTCDate()-(config.production_lead_days||0)-(config.shipping_lead_days||0));
    const event={id:'thanksgiving',name_key:'calendar.event.thanksgiving',date:'2027-11-25',type:'DAY',status:'RULE_BASED',days_remaining:361,production_lead_days:0,shipping_lead_days:0,preparation_start:'2027-11-25',keyword_ids:[],collection_ids:[],product_idea_ids:[],industry_labels:[],...config,preparation_start:preparation.toISOString().slice(0,10)};
    return Promise.resolve(new Response(JSON.stringify({year:2027,countdown_basis:'UTC_DATE',items:[event]}),{status:200}));
  }
  if(p==='/api/v1/seasonal-calendar/thanksgiving'&&request.method==='PATCH'){
    window.fixtureCalendarConfig=JSON.parse(request.body);return Promise.resolve(new Response(JSON.stringify({id:'thanksgiving',...window.fixtureCalendarConfig}),{status:200}));
  }
  if(p==='/api/v1/niches'&&request.method==='GET')return Promise.resolve(new Response(JSON.stringify({items:window.fixtureNiches}),{status:200}));
  if(p==='/api/v1/niches'&&request.method==='POST'){
    const item={...JSON.parse(request.body),id:'niche-fixture',created_at:'2026-11-29T00:00:00Z',updated_at:'2026-11-29T00:00:00Z'};window.fixtureNiches.push(item);return Promise.resolve(new Response(JSON.stringify(item),{status:201}));
  }
  if(p.startsWith('/api/v1/niches/')&&request.method==='PATCH'){
    window.fixtureNiches=window.fixtureNiches.map(item=>item.id===p.split('/').at(-1)?{...item,...JSON.parse(request.body)}:item);return Promise.resolve(new Response(JSON.stringify(window.fixtureNiches[0]),{status:200}));
  }
  if(p.startsWith('/api/v1/niches/')&&request.method==='DELETE'){
    window.fixtureNiches=window.fixtureNiches.filter(item=>item.id!==p.split('/').at(-1));return Promise.resolve(new Response(JSON.stringify({deleted:true}),{status:200}));
  }
  if(p.startsWith('/api/v1/watchlist?')&&request.method==='GET')return Promise.resolve(new Response(JSON.stringify({items:window.fixtureWatchlist,total:window.fixtureWatchlist.length,limit:200,offset:0}),{status:200}));
  if(p==='/api/v1/watchlist'&&request.method==='POST'){
    const body=JSON.parse(request.body),existing=window.fixtureWatchlist.find(item=>item.entity_type===body.entity_type&&item.entity_id===body.entity_id);
    if(existing)return Promise.resolve(new Response(JSON.stringify(existing),{status:201}));
    const isNiche=body.entity_type==='NICHE',baseline=isNiche?{label:body.label,observation_status:'NOT_AVAILABLE'}:{label:body.label};
    const item={...body,id:'watch-created',created_at:'2026-11-29T00:00:00Z',baseline,current:isNiche?null:{...baseline},change_state:isNiche?'UNAVAILABLE':'UNCHANGED'};
    window.fixtureWatchlist.unshift(item);return Promise.resolve(new Response(JSON.stringify(item),{status:201}));
  }
  if(p.startsWith('/api/v1/watchlist/')&&request.method==='DELETE'){
    const id=p.split('/').at(-1);window.fixtureWatchlist=window.fixtureWatchlist.filter(item=>item.id!==id);return Promise.resolve(new Response('',{status:204}));
  }
  if(p==='/api/v1/collections'&&request.method==='POST')return Promise.resolve(new Response(JSON.stringify({item:{id:'d'.repeat(36),name:JSON.parse(request.body).name,created_by:'USER'}}),{status:201}));
  if(p==='/api/v1/collections/keywords/'+'c'.repeat(64))return Promise.resolve(new Response(JSON.stringify({keyword_id:'c'.repeat(64),keyword:'Fixture topic',source:'wikimedia_pageviews_top_per_country',observation_date:'2026-01-08',classification_status:'CLASSIFIED',classification_rule_evidence:[],evidence:{evidence:[]},source_records:[]}),{status:200}));
  if(p==='/api/v1/collections/collection-a'&&request.method==='PATCH')return Promise.resolve(new Response(JSON.stringify({item:{id:'collection-a',name:JSON.parse(request.body).name||'Fixture Collection A'}}),{status:200}));
  if(p==='/api/v1/collections/collection-a'&&request.method==='DELETE')return Promise.resolve(new Response(JSON.stringify({deleted:true}),{status:200}));
  if(p==='/api/v1/collections/bulk'&&request.method==='POST')return Promise.resolve(new Response(JSON.stringify({updated:1,action:JSON.parse(request.body).action}),{status:200}));
  if(p==='/api/v1/collections/reclassify'&&request.method==='POST')return Promise.resolve(new Response(JSON.stringify({status:'COMPLETED',processed:2,eligible:2,assigned:1,unassigned:1}),{status:200}));
  if(p==='/api/v1/collections/suggestions/proposal-a/accept'&&request.method==='POST'){
    const body=JSON.parse(request.body);window.fixtureSuggestions=window.fixtureSuggestions.filter(item=>item.id!=='proposal-a');
    return Promise.resolve(new Response(JSON.stringify({collection_id:'accepted-fixture',reclassification_keyword_ids:['a'.repeat(64),'b'.repeat(64)]}),{status:200}));
  }
  if(p==='/api/v1/collections/suggestions/proposal-b/reject'&&request.method==='POST'){
    window.fixtureSuggestions=window.fixtureSuggestions.filter(item=>item.id!=='proposal-b');
    return Promise.resolve(new Response(JSON.stringify({rejected:true}),{status:200}));
  }
  if(p==='/api/v1/collections/suggestions/proposal-a'&&request.method==='GET')return Promise.resolve(new Response(JSON.stringify({
    expired:false,support_ids:['a'.repeat(64),'b'.repeat(64),'c'.repeat(64),'d'.repeat(64),'e'.repeat(64)],
    keywords:['a','b','c','d','e'].map((value,index)=>({id:value.repeat(64),keyword:'Fixture support keyword '+index,source_id:'wikimedia_pageviews_top_per_country',observed_at:'2026-11-20',available:true}))
  }),{status:200}));
  if(p==='/api/v1/ai/proposals/proposal-a'&&request.method==='PATCH')return Promise.resolve(new Response(JSON.stringify({updated:true}),{status:200}));
  if(p==='/api/v1/ai/classifications/reclassify'&&request.method==='POST')return Promise.resolve(new Response(JSON.stringify({job_id:'preview-fixture',status:'COMPLETED',mode:'PREVIEW',processed:2,preview_result:{}}),{status:200}));
  if(p==='/api/v1/research'&&request.method==='POST'){
    const item={...JSON.parse(request.body),id:'research-fixture',created_at:'2026-01-08T00:00:00Z',updated_at:'2026-01-08T00:00:00Z'};
    window.fixtureResearch=[item];
    return Promise.resolve(new Response(JSON.stringify({item}),{status:201}));
  }
  if(p==='/api/v1/research/research-fixture'&&request.method==='PATCH'){
    window.fixtureResearch=window.fixtureResearch.map(item=>({...item,...JSON.parse(request.body)}));
    return Promise.resolve(new Response(JSON.stringify({item:window.fixtureResearch[0]}),{status:200}));
  }
  if(p==='/api/v1/ai/capabilities')return Promise.resolve(new Response(JSON.stringify({enabled:false,models:{},usage:{}}),{status:200}));
  if(p.startsWith('/api/v1/ai/product-ideas?')){
    const query=new URL(p,'https://local.invalid').searchParams;let items=[...window.fixtureProductIdeas];
    if(query.get('q'))items=items.filter(item=>(item.display.product_name+' '+item.display.product_category+' '+item.display.consumer_segment+' '+item.display.why_this_product).toLowerCase().includes(query.get('q').toLowerCase()));
    if(query.get('category'))items=items.filter(item=>item.display.product_category.toLowerCase().includes(query.get('category').toLowerCase()));
    if(query.get('status'))items=items.filter(item=>item.status===query.get('status'));
    if(query.get('favorite')==='true')items=items.filter(item=>item.is_favorite);
    if(query.get('industry'))items=items.filter(item=>item.recommendation.related_context?.some(context=>context.categories?.some(category=>(category.name+' '+category.id).toLowerCase().includes(query.get('industry').toLowerCase()))));
    if(query.get('collection'))items=items.filter(item=>item.recommendation.related_context?.some(context=>context.collections?.some(collection=>(collection.name+' '+collection.id).toLowerCase().includes(query.get('collection').toLowerCase()))));
    if(query.get('created_from'))items=items.filter(item=>item.created_at.slice(0,10)>=query.get('created_from'));
    if(query.get('created_to'))items=items.filter(item=>item.created_at.slice(0,10)<=query.get('created_to'));
    if(query.get('updated_from'))items=items.filter(item=>item.updated_at.slice(0,10)>=query.get('updated_from'));
    if(query.get('updated_to'))items=items.filter(item=>item.updated_at.slice(0,10)<=query.get('updated_to'));
    return Promise.resolve(new Response(JSON.stringify({items,total:items.length,next_offset:null}),{status:200}));
  }
  if(p==='/api/v1/ai/recommendations'&&request.method==='POST'){
    window.syntheticAiFixtureResponses++;
    return Promise.resolve(new Response(JSON.stringify({job_id:'synthetic-job-fixture',status:'COMPLETED',cached:true,processed:1,recommendations:[window.fixtureAiRecommendation],lineage:{model_provider:{provider:'synthetic-fixture',model:'offline'}} ,evidence_scope:[]}),{status:200}));
  }
  if(p==='/api/v1/ai/product-ideas'&&request.method==='POST'){
    const body=JSON.parse(request.body);const existing=window.fixtureProductIdeas.find(item=>item.source_ref===body.job_id+':'+body.recommendation_index);if(existing)return Promise.resolve(new Response(JSON.stringify(existing),{status:200}));const recommendation=window.fixtureAiRecommendation;
    const item={id:'d'.repeat(32),source_ref:body.job_id+':'+body.recommendation_index,recommendation,lineage:{result_expires_at:'2027-01-01T00:00:00+00:00'},user_edits:{},status:'SAVED',is_favorite:false,created_at:'2026-11-29T00:00:00Z',updated_at:'2026-11-29T00:00:00Z',display:{...recommendation},evidence_status:'CURRENT'};
    window.fixtureProductIdeas.unshift(item);return Promise.resolve(new Response(JSON.stringify(item),{status:201}));
  }
  if(p.startsWith('/api/v1/ai/product-ideas/')&&p.endsWith('/references')&&request.method==='POST'){
    const ideaId=p.split('/')[5],reference={...JSON.parse(request.body),id:'f'.repeat(32),created_at:'2026-11-29T00:10:00Z',updated_at:'2026-11-29T00:10:00Z'};
    const idea=window.fixtureProductIdeas.find(item=>item.id===ideaId);idea.user_edits={...idea.user_edits,marketplace_references:[...(idea.user_edits.marketplace_references||[]),reference]};idea.updated_at=reference.updated_at;
    return Promise.resolve(new Response(JSON.stringify({idea,reference}),{status:201}));
  }
  if(p.startsWith('/api/v1/ai/product-ideas/')&&p.includes('/references/')&&request.method==='PATCH'){
    const parts=p.split('/'),ideaId=parts[5],referenceId=parts[7],body=JSON.parse(request.body);
    const idea=window.fixtureProductIdeas.find(item=>item.id===ideaId);const reference=idea.user_edits.marketplace_references.find(item=>item.id===referenceId);Object.assign(reference,body,{updated_at:'2026-11-29T00:11:00Z'});idea.updated_at=reference.updated_at;
    return Promise.resolve(new Response(JSON.stringify({idea,reference}),{status:200}));
  }
  if(p.startsWith('/api/v1/ai/product-ideas/')&&p.includes('/references/')&&request.method==='DELETE'){
    const parts=p.split('/'),ideaId=parts[5],referenceId=parts[7];const idea=window.fixtureProductIdeas.find(item=>item.id===ideaId);idea.user_edits.marketplace_references=idea.user_edits.marketplace_references.filter(item=>item.id!==referenceId);
    return Promise.resolve(new Response('',{status:204}));
  }
  if(p.startsWith('/api/v1/ai/product-ideas/')&&request.method==='PATCH'){
    const id=p.split('/').at(-1);const body=JSON.parse(request.body);
    window.fixtureProductIdeas=window.fixtureProductIdeas.map(item=>item.id===id?{...item,...body,user_edits:{...item.user_edits,...Object.fromEntries(Object.entries(body).filter(([key])=>['product_name','product_category','consumer_segment','why_this_product'].includes(key)))},display:{...item.recommendation,...item.user_edits,...body},updated_at:'2026-11-29T00:05:00Z'}:item);
    return Promise.resolve(new Response(JSON.stringify(window.fixtureProductIdeas.find(item=>item.id===id)),{status:200}));
  }
  if(p.startsWith('/api/v1/ai/product-ideas/')&&request.method==='DELETE'){
    const id=p.split('/').at(-1);window.fixtureProductIdeas=window.fixtureProductIdeas.filter(item=>item.id!==id);
    return Promise.resolve(new Response('',{status:204}));
  }
  if(p==='/api/v1/scheduler'&&request.method==='GET')return Promise.resolve(new Response(JSON.stringify({items:window.fixtureSchedules,implemented:true,enabled:false,worker_running:false}),{status:200}));
  if(p==='/api/v1/scheduler'&&request.method==='POST'){
    const item={...JSON.parse(request.body),id:'e'.repeat(32),enabled:false};window.fixtureSchedules=[item];
    return Promise.resolve(new Response(JSON.stringify({item}),{status:201}));
  }
  if(p==='/api/v1/scheduler/'+'e'.repeat(32)&&request.method==='PATCH'){
    window.fixtureSchedules=window.fixtureSchedules.map(item=>({...item,...JSON.parse(request.body)}));
    return Promise.resolve(new Response(JSON.stringify({item:window.fixtureSchedules[0]}),{status:200}));
  }
  if(p==='/api/timeout-json')return Promise.resolve({ok:true,json:()=>opts.signal.aborted?Promise.reject(new Error('aborted')):new Promise((resolve,reject)=>opts.signal.addEventListener('abort',()=>reject(new Error('aborted'))))});
  if(p==='/api/network-fail')return Promise.reject(new TypeError('offline network failure'));
  if(p==='/api/auth-fail')return Promise.resolve(new Response('{}',{status:401}));
  if(p==='/api/status-403')return Promise.resolve(new Response('{}',{status:403}));
  if(p==='/api/status-409')return Promise.resolve(new Response('{}',{status:409}));
  if(p==='/api/status-429')return Promise.resolve(new Response('{}',{status:429}));
  if(p==='/api/status-500')return Promise.resolve(new Response('{}',{status:500}));
  if(p==='/api/status-503')return Promise.resolve(new Response('{}',{status:503}));
  if(p==='/api/invalid-json')return Promise.resolve(new Response('{',{status:200}));
  if(p==='/api/v1/capabilities'){
    const response=new Response(JSON.stringify({
    data_mode:'LIVE',local_live_demo:true,environment_mode:'local',read_only:false,
    fetch_enabled:false,public_fetch_enabled:false,authentication_required:false,
    sources:[
      {source_id:'wikimedia_pageviews_top_per_country',adapter_status:'IMPLEMENTED',approval_status:'PENDING_LIVE_APPROVAL',configuration_status:'NOT_REQUIRED',local_live_verification_status:'LOCAL_LIVE_VERIFIED',production_readiness:'NOT_PRODUCTION_READY',enabled_for_current_operation:false,last_saved_fetch:{status:'PARTIAL',record_count:7,fetched_at:'2026-11-14T01:00:00Z',data_mode:'SYNTHETIC'}},
      {source_id:'youtube_video_search',adapter_status:'IMPLEMENTED_OFFLINE_VERIFIED',approval_status:'PENDING_APPROVAL',configuration_status:'NOT_CONFIGURED',local_live_verification_status:'NOT_VERIFIED',production_readiness:'NOT_APPROVED',enabled_for_current_operation:false},
      {source_id:'google_web_serp',adapter_status:'IMPLEMENTED_OFFLINE_VERIFIED',approval_status:'PENDING_APPROVAL',configuration_status:'NOT_CONFIGURED',local_live_verification_status:'NOT_VERIFIED',production_readiness:'NOT_APPROVED',enabled_for_current_operation:false},
      {source_id:'bing_web_serp',adapter_status:'IMPLEMENTED_OFFLINE_VERIFIED',approval_status:'PENDING_APPROVAL',configuration_status:'NOT_CONFIGURED',local_live_verification_status:'NOT_VERIFIED',production_readiness:'NOT_APPROVED',enabled_for_current_operation:false},
      {source_id:'fixture_registry_source',display_name:'Fixture registry source',adapter_status:'IMPLEMENTED_OFFLINE_VERIFIED',approval_status:'PENDING_APPROVAL',configuration_status:'NOT_CONFIGURED',local_live_verification_status:'NOT_VERIFIED',production_readiness:'NOT_APPROVED',enabled_for_current_operation:false}
    ]}),{status:200});
    if(window.holdCapabilities)return new Promise(resolve=>{window.releaseCapabilities=()=>{window.holdCapabilities=false;resolve(response);};});
    return Promise.resolve(response);
  }
  if(p==='/api/v1/sources/library')return Promise.resolve(new Response(JSON.stringify({audit_date:'2026-11-13',items:[
    {source_id:'youtube_video_search',display_name:'YouTube Search',category:'Video'},
    {source_id:'google_web_serp',display_name:'Google Search',category:'Search'},
    {source_id:'census_api',display_name:'US Census API',category:'Public data'}
  ]}),{status:200}));
  if(p==='/api/health')return Promise.resolve(new Response(JSON.stringify({status:'ok'}),{status:200}));
  if(p==='/api/runs/'+'d'.repeat(32))return Promise.resolve(new Response('{}',{status:404}));
  if(p.includes('/keywords/')&&!p.startsWith('/api/v1/collections/keywords/'))return Promise.resolve(new Response(JSON.stringify({
    keyword_id:'c'.repeat(64),display_keyword:'<img src=x onerror=window.pwned=true>',
    canonical_keyword:'safe-title',source:'Wikimedia',project:'en.wikipedia',
    observation_date:'2026-01-08',score:null,status:'INSUFFICIENT_DATA',
    current_views_ceil:0,baseline:null,ratio:null,observed_baseline_days:2,
    missing_baseline_dates:[{date:'2026-01-07',reason:'DAY_UNAVAILABLE'}],
    evidence_url:'javascript:alert(1)',source_url:'javascript:alert(1)',
    score_components:null,baseline_observations:[{date:'2026-01-06',views_ceil:0},{date:'2026-01-08',views_ceil:100}],
    classification_evidence:[{category:'fashion',matched_text:'<script>',rule_id:'fixture'}],
    quality_flags:['<svg onload=window.pwned=true>']
  }),{status:200}));
  if(p==='/api/v1/algorithms')return Promise.resolve(new Response(JSON.stringify({algorithms:[{
    algorithm_id:'ewma',name:'Daily EWMA',family:'growth',description:'Describes recent changes.',
    input_metric:'views_ceil',input_unit:'approx_pageviews_upper_bound',metric:'ewma',unit:'approx_pageviews_upper_bound',
    minimum_samples:2,supported_windows:[2,3,7],missing_data:'Require observations',runtime_limit:'O(n)',
    interpretation:'Recent observations receive more weight.',limitations:['Descriptive only.'],sources:[{
      source_id:'wikimedia_pageviews_top_per_country',display_name:'Wikimedia Pageviews',icon:'W',
      status:'SUPPORTED_AND_AVAILABLE',runtime_availability:'LIVE_CAPABLE',
      local_live_verification_status:'LOCAL_LIVE_VERIFIED',production_readiness:'NOT_PRODUCTION_READY'
    }]
  }]}),{status:200}));
  if(p==='/api/v1/algorithms/results')return Promise.resolve(new Response(JSON.stringify({summary:[{
    algorithm_id:'ewma',completed:0,skipped:1,failed:0
  }],items:[{
    algorithm_id:'ewma',keyword:'YouTube',status:'SKIPPED',reason_code:'INSUFFICIENT_SAMPLES',
    value:null,unit:'approx_pageviews_upper_bound',result_json:JSON.stringify({quality_flags:['CENSORED_TOP_LIST']})
  }]}),{status:200}));
  if(p.startsWith('/api/v1/dashboard/bootstrap?'))return Promise.resolve(new Response(JSON.stringify({
    item:{dataset_id:'offline-fixture-dataset',status:'PARTIAL',data_mode:'SYNTHETIC',
      sources:['wikimedia_pageviews_top_per_country'],provider_record_count:1,received_record_count:1,
      retained_keyword_count:1,observation_start:'2026-01-08',observation_end:'2026-01-08',
      fetched_at:'2026-01-08T01:00:00Z',quality_flags:[]},
    analytics:{keyword_totals:{unique:1,eligible:1,excluded:0,classified:0,ambiguous:0,
      unknown:1,unclassified:1,ineligible:0},source_volume:[],algorithm_distribution:[],
      algorithm_effectiveness:{status:'NOT_YET_EVALUATED',reason:'Offline browser fixture.'}},
    keywords:{items:[{id:'c'.repeat(64),keyword:'<img src=x onerror=window.pwned=true>',
      source:'wikimedia_pageviews_top_per_country',observed_at:'2026-01-08',eligible:1,
      classification_status:'UNKNOWN',memberships:[],evidence:{views_ceil:0}}],total:25,next_offset:20}
  }),{status:200}));
  if(p==='/api/v1/collections')return Promise.resolve(new Response(JSON.stringify({
    mode:'AUTO_CREATE',suggestions:window.fixtureSuggestions,items:[
      {id:'collection-a',name:'Fixture Collection A',description:'Parent Collection',examples:[],exclusions:[],membership_count:2,direct_membership_count:2,subtree_unique_keyword_count:2,created_by:'USER',auto_match:false},
      {id:'collection-b',name:'Fixture Collection B',description:'Merge destination',examples:[],exclusions:[],membership_count:1,direct_membership_count:1,subtree_unique_keyword_count:1,created_by:'USER',auto_match:false},
      {id:'collection-parent',name:'Parent with saved topics',description:'Parent with child records',examples:[],exclusions:[],membership_count:2,direct_membership_count:0,subtree_unique_keyword_count:2,created_by:'AI',auto_match:false},
      {id:'collection-child',name:'Saved child topics',description:'Child records',parent_id:'collection-parent',examples:[],exclusions:[],membership_count:2,direct_membership_count:2,subtree_unique_keyword_count:2,created_by:'AI',auto_match:false},
      ...Array.from({length:24},(_,index)=>({id:`merge-target-${index+1}`,name:`Merge destination ${String(index+1).padStart(2,'0')}`,description:'Long-list picker fixture',examples:[],exclusions:[],membership_count:0,direct_membership_count:0,subtree_unique_keyword_count:0,created_by:'USER',auto_match:false}))
    ],summary:{eligible_keywords:3,assigned_keywords:3,unclassified_keywords:0,excluded_keywords:0,classified_keywords:3,ambiguous_keywords:0,unknown_keywords:0,ineligible_topic_keywords:0,ai_assigned_keywords:0,manually_managed_keywords:3,ai_created_collections:0,sources:[]}
  }),{status:200}));
  if(p==='/api/v1/taxonomy/categories')return Promise.resolve(new Response(JSON.stringify({items:[{id:'home_living',name:'Home & Living',parent_id:null},{id:'home_living.kitchen',name:'Kitchen',parent_id:'home_living'}]}),{status:200}));
  if(p.startsWith('/api/v1/datasets/latest/keywords?')){
    const q=new URL(p,'https://local.invalid').searchParams;
    const empty=q.get('q')==='empty';
    return Promise.resolve(new Response(JSON.stringify({items:empty?[]:[{id:'c'.repeat(64),keyword:'Fixture keyword',source:'wikimedia_pageviews_top_per_country',observed_at:'2026-01-08',eligible:1,classification_status:'CLASSIFIED',memberships:[],evidence:{views_ceil:12}}],total:empty?0:51,next_offset:empty?null:25}),{status:200}));
  }
  if(/^\/api\/v1\/collections\/keywords\/[a-f0-9]{64}$/.test(p))return Promise.resolve(new Response(JSON.stringify({keyword:'Fixture support keyword '+p.at(-1),source:'wikimedia_pageviews_top_per_country'}),{status:200}));
  if(p.startsWith('/api/v1/research?'))return Promise.resolve(new Response(JSON.stringify({items:window.fixtureResearch,total:window.fixtureResearch.length}),{status:200}));
  if(p.startsWith('/api/v1/runs/history?'))return Promise.resolve(new Response(JSON.stringify({items:[{
    fetch_id:'f'.repeat(32),run_at:'2026-11-14T01:00:00Z',run_type:'FETCH',
    sources:['wikimedia_pageviews_top_per_country'],status:'PARTIAL',keyword_count:10,
    received_record_count:12,retained_keyword_count:10,rejected_record_count:2,
    duration_seconds:null,mode:'synthetic',error_code:'SOURCE_COVERAGE_PARTIAL',quality_flags:['CENSORED_TOP_LIST']
  }],next_cursor:null,next_offset:null,manual_history_status:'COMPLETE'}),{status:200}));
  if(p==='/api/v1/runs/history/'+'f'.repeat(32))return Promise.resolve(new Response(JSON.stringify({item:{
    fetch_id:'f'.repeat(32),status:'PARTIAL',data_mode:'SYNTHETIC',
    source_manifest:[{source_id:'wikimedia_pageviews_top_per_country',status:'PARTIAL',record_count:10}],
    provider_record_count:20,observation_start:'2026-11-10',observation_end:'2026-11-14',
    received_record_count:12,retained_record_count:10,rejected_record_count:2,
    error_code:'SOURCE_COVERAGE_PARTIAL',quality_flags:['CENSORED_TOP_LIST'],
    fetched_at:'2026-11-14T01:00:00Z'
  }}),{status:200}));
  if(p.includes('/keywords?')){
    const q=new URL(p,'https://local.invalid').searchParams;
    const collectionIds=q.getAll('collection_ids');
    const empty=q.get('q')==='empty'||collectionIds.some(id=>id!=='collection-a');
    const title=q.get('q')==='slow'?'OLD RESULT':q.get('q')==='fast'?'NEW RESULT':'<img src=x onerror=window.pwned=true>';
    return new Promise(resolve=>setTimeout(()=>resolve(new Response(JSON.stringify({
      items:empty?[]:[{keyword_id:'c'.repeat(64),display_keyword:title,project:'en.wikipedia',
        score:null,status:'INSUFFICIENT_DATA',current_views_ceil:0,baseline:null,
        ratio:null,observation_date:'2026-01-08',quality_flags:['<script>']}],
      total:empty?0:25,next_offset:q.get('offset')==='0'?20:null,
      empty_reason:empty?'NO_MATCH':null
    }),{status:200})),q.get('q')==='slow'?80:1));
  }
  if(p.startsWith('/api/runs/')){
    const id=p.split('/')[3];
    const payload={run_id:id,status:id==='b'.repeat(32)?'FETCHING':'PARTIAL',keyword_count:1234,scored_count:3,
      data_date:'2026-01-08',mode:'synthetic',fetched_at:'2026-01-09T00:00:00Z',
      coverage:[{date:'2026-01-07',status:'DAY_UNAVAILABLE',http_status:404}],
      algorithm_version:'wikimedia-trend-v0.1'};
    return new Promise(resolve=>setTimeout(()=>resolve(new Response(JSON.stringify(payload),{status:200})),id==='a'.repeat(32)?70:1));
  }
  return Promise.resolve(new Response('{}',{status:404}));
};
</script>"""

CHECK = r"""<script>
(async()=>{
  const errors=[];const check=(value,message)=>{if(!value)errors.push(message)};
  const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  const until=async predicate=>{for(let index=0;index<150;index++){if(predicate())return true;await wait(20);}return Boolean(predicate());};
  try{
    await until(()=>typeof window.releaseCapabilities==='function'
      &&testRequests.some(request=>request.path==='/api/v1/capabilities')
      &&testRequests.some(request=>request.path.startsWith('/api/v1/dashboard/bootstrap?')));
    check(!document.documentElement.classList.contains('js-pending'),'dashboard renders while capabilities are pending');
    check(typeof window.releaseCapabilities==='function','capabilities response is still held for the independent-loading check');
    check(testRequests.some(request=>request.path==='/api/v1/capabilities'),'startup requests capabilities');
    const startupModulePaths=performance.getEntriesByType('resource').map(entry=>new URL(entry.name).pathname);
    check(!startupModulePaths.includes('/modules/keyword-workbench.js')&&!startupModulePaths.includes('/modules/product-library.js'),'Collections and Product Library modules load only after their routes are opened');
    check(testRequests.some(request=>request.path.startsWith('/api/v1/dashboard/bootstrap?')),'one dashboard bootstrap request starts before capabilities finish');
    check(!testRequests.some(request=>request.path==='/api/v1/datasets/latest'||request.path==='/api/v1/analytics/overview'),'bootstrap avoids duplicate dataset and analytics requests');
    check(!testRequests.some(request=>request.path==='/api/v1/fetches'&&request.method==='POST'),'reload does not auto-submit a Fetch');
    window.releaseCapabilities?.();
    await until(()=>document.querySelectorAll('#source-registry-list .source-card').length===5);
    if(RELOAD_TEST&&window.name!=='d2-reload'){
      document.querySelector('[data-theme-toggle]').click();
      document.querySelector('[data-locale-toggle]').click();
      await wait(120);
      window.name='d2-reload';location.reload();return;
    }
    if(window.name==='d2-reload'){
      check(document.documentElement.dataset.theme==='dark','theme persisted after reload');
      check(document.documentElement.lang==='en','locale persisted after reload');
      check(document.querySelector('[data-nav=overview]').textContent.includes('Overview'),'English navigation after reload');
      check(!document.querySelector('#operator-token'),'no operator token control');
      check(localStorage.getItem('trendscout.theme')==='dark','dark preference stored');
      check(localStorage.getItem('trendscout.locale')==='en','English preference stored');
      check(!Object.keys(localStorage).some(key=>/token|secret|credential/i.test(key)),'no credential in local storage');
      window.name='';
      document.querySelector('[data-theme-toggle]').click();
      document.querySelector('[data-locale-toggle]').click();
      await wait(120);
    }
    check(document.documentElement.dataset.theme==='light','light default');
    check(document.documentElement.lang==='vi','Vietnamese default');
    check(document.querySelectorAll('[data-nav]').length===14,'all workspace and advanced destinations remain available');
    check(document.querySelectorAll('#workspace-nav > .nav-link[data-nav]').length===11,'eleven primary navigation items');
    check(document.querySelector('.nav-advanced summary').textContent.includes('Nâng cao'),'technical navigation grouped under Advanced');
    check(document.querySelector('#open-fetch').disabled,'fetch disabled');
    check(!document.querySelector('#operator-token'),'no token input');
    check(!document.querySelector('#fetch-form'),'no fetch submit form');
    check(document.querySelectorAll('#source-registry-list .source-card').length===5,'five runtime source descriptors rendered from metadata');
    check(document.querySelectorAll('#keyword-source-filter option').length===6&&[...document.querySelectorAll('#keyword-source-filter option')].some(option=>option.value==='fixture_registry_source'),'overview source filter is populated from the runtime registry, including an unknown future source');
    check(document.querySelectorAll('[data-dashboard-tab]').length===2,'two semantic dashboard tabs');
    check(document.querySelector('#metric-active-sources').textContent==='0','active source count comes from runtime capabilities');
    const wikimediaCard=[...document.querySelectorAll('#source-registry-list .source-card')].find(card=>card.querySelector('h2')?.textContent.includes('wikimedia_pageviews'));
    check(Boolean(wikimediaCard),'runtime metadata includes Wikimedia');
    check(wikimediaCard?.textContent.includes('\u0110\u00e3 x\u00e1c nh\u1eadn b\u1eb1ng Fetch LIVE local th\u00e0nh c\u00f4ng'),'historical verification status is localized');
    check(wikimediaCard?.textContent.includes('Ch\u01b0a s\u1eb5n s\u00e0ng production'),'production readiness stays separate');
    check([...document.querySelectorAll('#source-registry-list .source-card')].filter(card=>!card.querySelector('h2')?.textContent.includes('wikimedia_pageviews')).every(card=>card.textContent.includes('Đã xác minh adapter ngoại tuyến')),'offline adapter states are reported from runtime metadata');
    const routePaths={overview:'/',keywords:'/keywords',collections:'/collections',niches:'/niches',calendar:'/seasonal-calendar',products:'/products',trends:'/trends',sources:'/sources',research:'/research',watchlist:'/watchlist',settings:'/settings',runs:'/runs',algorithms:'/algorithms',quality:'/quality'};
    const go=async name=>{
      if(innerWidth<=900 && !document.querySelector('#app-shell').classList.contains('menu-open')){
        document.querySelector('#menu-toggle')?.click();
        await until(()=>!document.querySelector('#workspace-nav-panel')?.inert);
      }
      const link=document.querySelector('[data-nav="'+name+'"]');
      if(!link)throw new Error('navigation link unavailable: '+name);
      const group=link.closest('details');if(group)group.open=true;
      link.click();
      await until(()=>location.pathname===routePaths[name]);await wait(20);
      check(location.pathname===routePaths[name]&&location.hash==='','navigation uses a clean path for '+name+': '+location.pathname+location.hash);
    };
    const {applyLocale}=await import(I18N_MODULE_URI);
    for(const link of document.querySelectorAll('[data-nav]')){
      await go(link.dataset.nav);
      check(!document.querySelector('[data-view=\"'+link.dataset.nav+'\"]')?.hidden,'view '+link.dataset.nav);
      check(link.getAttribute('aria-current')==='page','aria current '+link.dataset.nav);
      check(document.documentElement.scrollWidth<=innerWidth+1,'horizontal overflow '+link.dataset.nav);
    }
    await go('keywords');
    const advancedKeywordFilters=document.querySelector('#keyword-advanced-filter-toggle');advancedKeywordFilters.open=true;advancedKeywordFilters.dispatchEvent(new Event('toggle'));
    const keywordTopicFilter=document.querySelector('#keyword-category-filter');
    await until(()=>[...keywordTopicFilter.options].some(option=>option.value==='home_living'));
    keywordTopicFilter.value='home_living';keywordTopicFilter.dispatchEvent(new Event('change',{bubbles:true}));
    await until(()=>testRequests.some(request=>request.path.startsWith('/api/v1/datasets/latest/keywords?')&&request.path.includes('topic_category_id=home_living')));
    check(testRequests.some(request=>request.path.startsWith('/api/v1/datasets/latest/keywords?')&&request.path.includes('topic_category_id=home_living')&&!request.path.includes('collection_ids=')),'Keywords Industry/topic filter uses saved topic IDs independently of Collection membership');
    keywordTopicFilter.value='';keywordTopicFilter.dispatchEvent(new Event('change',{bubbles:true}));
    await until(()=>!new URLSearchParams(location.search).has('topic_category_id'));
    applyLocale('en');await wait(80);await go('watchlist');await until(()=>document.querySelector('#watchlist-records .watchlist-entry'));
    check(document.querySelector('#watchlist-records').textContent.includes('Stored observations changed')&&document.querySelector('#watchlist-records').textContent.includes('This user-defined niche has no direct source observation'),'Watchlist presents source-backed changes and keeps a niche observation unavailable');
    const watchForm=document.querySelector('#watchlist-follow-form');watchForm.elements.namedItem('entity_type').value='NICHE';watchForm.elements.namedItem('entity_id').value='Handmade organizers';watchForm.elements.namedItem('label').value='Handmade organizers';watchForm.requestSubmit();
    await until(()=>window.fixtureWatchlist.some(item=>item.entity_id==='Handmade organizers'));
    check(testRequests.some(request=>request.path==='/api/v1/watchlist'&&request.method==='POST'&&JSON.parse(request.body).entity_type==='NICHE'),'Watchlist form follows a user-defined niche');
    check(window.fixtureWatchlist.find(item=>item.entity_id==='Handmade organizers').change_state==='UNAVAILABLE','user-defined niche keeps its source observation unavailable');
    await go('niches');await until(()=>document.querySelector('#niche-create'));
    document.querySelector('#niche-create').click();
    document.querySelector('#niche-name').value='Repairable denim';
    document.querySelector('#niche-consumer-segment').value='Outdoor users; hypothesis only';
    document.querySelector('#niche-keyword-options input[type=checkbox]')?.click();
    document.querySelector('#niche-collection-options input[type=checkbox]')?.click();
    document.querySelector('#niche-form').requestSubmit();
    await until(()=>document.querySelector('#niche-list .niche-card h2')?.textContent==='Repairable denim');
    check(testRequests.some(request=>request.path==='/api/v1/niches'&&request.method==='POST'&&JSON.parse(request.body).name==='Repairable denim'),'niche form creates a user-authored workspace with selected evidence links');
    check(document.querySelector('#niche-list').textContent.includes('hypothesis only')&&document.querySelector('#niche-list').textContent.includes('Fixture keyword'),'niche displays its segment hypothesis and linked keyword evidence');
    document.querySelector('#niche-list .niche-card .button-secondary').click();
    document.querySelector('#niche-name').value='Repairable denim goods';document.querySelector('#niche-form').requestSubmit();
    await until(()=>document.querySelector('#niche-list .niche-card h2')?.textContent==='Repairable denim goods');
    check(testRequests.some(request=>request.path==='/api/v1/niches/niche-fixture'&&request.method==='PATCH'),'niche edit saves changes');
    document.querySelector('#niche-list .niche-card .text-button').click();await until(()=>window.fixtureNiches.length===0);
    check(testRequests.some(request=>request.path==='/api/v1/niches/niche-fixture'&&request.method==='DELETE'),'niche delete removes the selected workspace');
    await go('calendar');await until(()=>document.querySelector('#calendar-events .calendar-event h2'));
    check(document.querySelector('#calendar-events').textContent.includes('November 25, 2027'),'calendar displays the exact fixture event date');
    document.querySelector('#calendar-events .calendar-event button').click();
    document.querySelector('#calendar-production-days').value='45';document.querySelector('#calendar-shipping-days').value='12';
    document.querySelector('#calendar-industry-labels').value='Home storage';
    document.querySelector('#calendar-keyword-options input[type=checkbox]')?.click();
    document.querySelector('#calendar-collection-options input[type=checkbox]')?.click();
    document.querySelector('#calendar-product-options input[type=checkbox]')?.click();
    document.querySelector('#calendar-config-form').requestSubmit();
    await until(()=>window.fixtureCalendarConfig.production_lead_days===45&&document.querySelector('#calendar-events').textContent.includes('September 29, 2027'));
    check(testRequests.some(request=>request.path==='/api/v1/seasonal-calendar/thanksgiving'&&request.method==='PATCH'&&JSON.parse(request.body).shipping_lead_days===12&&JSON.parse(request.body).keyword_ids?.includes('c'.repeat(64))),'calendar persists configurable lead times and selected saved evidence links');
    check(document.querySelector('#calendar-events').textContent.includes('Home storage')&&document.querySelector('#calendar-events').textContent.includes('September 29, 2027'),'calendar renders user industry labels and lead-time preparation date');
    document.querySelector('#calendar-events .calendar-event .button-primary').click();
    await until(()=>window.location.pathname==='/products'&&window.location.search.includes('keyword_id='+('c'.repeat(64)))&&document.querySelector('#ai-product-selected-list').textContent.includes('Fixture topic'));
    check(document.querySelector('#ai-product-selected-list').textContent.includes('Fixture topic'),'seasonal event opens Product Opportunities with its linked saved keyword selected');
    [...document.querySelectorAll('#watchlist-records .watchlist-entry')].find(card=>card.querySelector('h3')?.textContent==='Fixture topic')?.querySelector('button').click();await until(()=>!window.fixtureWatchlist.some(item=>item.id==='watch-keyword'));
    check(testRequests.some(request=>request.path==='/api/v1/watchlist/watch-keyword'&&request.method==='DELETE'),'Watchlist unfollow removes the selected entry');
    applyLocale('vi');await wait(80);
    await go('algorithms');await wait(80);
    const algorithmView=document.querySelector('[data-view=algorithms]');
    check(algorithmView.textContent.includes('Xu hướng trung bình có trọng số gần đây'),'algorithm registry uses the translated method name');
    check(algorithmView.textContent.includes('Chưa đủ dữ liệu'),'aggregate sufficiency status is localized');
    check(algorithmView.textContent.includes('Danh sách nguồn chỉ hiển thị một phần'),'algorithm result quality note is localized');
    check(!/INSUFFICIENT_DATA|CENSORED_TOP_LIST|Daily EWMA/.test(algorithmView.textContent),'algorithm view does not leak internal codes or untranslated names');
    applyLocale('en');await wait(80);
    check(algorithmView.textContent.includes('Recent-weighted trend average')&&algorithmView.textContent.includes('Not enough data')&&algorithmView.textContent.includes('The source list is only a partial listing'),'algorithm labels relocalize to English');
    applyLocale('vi');await wait(80);
    if(innerWidth<=900){
      const menuButton=document.querySelector('#menu-toggle');
      menuButton.click();
      check(document.querySelector('#app-shell').classList.contains('menu-open'),'mobile navigation opens');
      check(document.querySelector('#workspace-nav-panel').contains(document.activeElement),'mobile navigation receives focus');
      document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
      check(!document.querySelector('#app-shell').classList.contains('menu-open'),'Escape closes mobile navigation');
      check(document.activeElement===menuButton,'mobile navigation restores focus to its trigger');
    }
    await go('sources');await wait(40);
    document.querySelector('#source-registry-list .source-card[data-source-id="google_web_serp"] h2 a')?.click();await wait(30);
    check(location.pathname==='/sources/google_web_serp'&&document.querySelector('#source-registry-list .source-card[data-source-id="google_web_serp"] details')?.open,'source title opens a clean deep link with its details expanded');
    history.back();await wait(60);
    check(location.pathname==='/sources'&&![...document.querySelectorAll('#source-registry-list details')].some(details=>details.open),'browser back returns to the collapsed Source Center list');
    history.forward();await wait(60);
    check(location.pathname==='/sources/google_web_serp'&&document.querySelector('#source-registry-list .source-card[data-source-id="google_web_serp"] details')?.open,'browser forward restores the selected source detail');
    history.back();await wait(60);
    const fetchDefaults=document.querySelector('#fetch-default-sources');
    check(fetchDefaults?.querySelectorAll('input[type=checkbox]').length===5,'Source Center renders one default-Fetch control per runtime source');
    check([...fetchDefaults.querySelectorAll('input[type=checkbox]')].every(input=>input.disabled),'source preferences cannot enable server-disabled adapters');
    check(!document.querySelector('#serpapi-provider-budget').hidden,'shared SerpApi account quota is shown in Source Center');
    check(document.querySelector('#serpapi-provider-budget').textContent.includes('Bing'),'provider section distinguishes the Bing allocation');
    const sourceLibrary=document.querySelector('#source-library-disclosure');
    check(Boolean(sourceLibrary&&!sourceLibrary.open),'secondary locked research inventory starts collapsed');
    const sourceSearch=document.querySelector('#source-library-search');sourceSearch.value='youtube';sourceSearch.dispatchEvent(new Event('input',{bubbles:true}));
    check(Boolean(sourceLibrary?.open&&document.querySelectorAll('#source-library-rows tr').length===1&&document.querySelector('#source-library-rows').textContent.includes('YouTube Search')),'searching the research inventory opens it and shows the matching source');
    sourceSearch.value='';sourceSearch.dispatchEvent(new Event('input',{bubbles:true}));
    check(document.querySelectorAll('#source-library-rows tr').length===3,'clearing research search restores all inventory candidates');
    await go('collections');await until(()=>Boolean(document.querySelector('#workbench-proposal-list .workbench-proposal')));
    check(testRequests.some(request=>request.path==='/api/v1/collections'&&request.method==='GET'),'Collection workspace requested its saved Collection response');
    const collectionProbe=await fetch('/api/v1/collections').then(response=>response.json());
    check(collectionProbe.items?.length>0&&collectionProbe.suggestions?.length===2,'offline Collection fixture exposes Collections and proposals: '+JSON.stringify({items:collectionProbe.items?.length,suggestions:collectionProbe.suggestions?.length}));
    document.querySelector('[data-collection-node][data-collection-id="collection-a"] .workbench-tree-item')?.click();await wait(40);
    check(location.pathname==='/collections/collection-a'&&document.querySelector('#workbench-context-title')?.textContent.includes('Fixture Collection A'),'Collection selection receives a reloadable clean route; path='+location.pathname+'; status='+document.querySelector('#workbench-status')?.textContent+'; tree='+document.querySelector('#workbench-tree')?.textContent.slice(0,120));
    check(!document.querySelector('#workbench-product-ideas')?.hidden,'selected Collection exposes a product-opportunity entry point');
    document.querySelector('#workbench-product-ideas')?.click();
    await until(()=>location.pathname==='/products'&&document.querySelector('#ai-product-collection-scope')?.value==='collection-a');
    await until(()=>testRequests.filter(request=>request.path.includes('collection_ids=collection-a')&&!request.path.includes('&q=')).length>1);
    check(new URLSearchParams(location.search).get('collection_id')==='collection-a'&&document.querySelector('#ai-product-collection-scope')?.value==='collection-a','Collection product action opens Products with its scope selected: '+location.pathname+location.search+'; scope='+document.querySelector('#ai-product-collection-scope')?.value+'; status='+document.querySelector('#ai-product-status')?.textContent);
    check(testRequests.some(request=>request.path.includes('collection_ids=collection-a')&&!request.path.includes('&q=')),'Collection product action searches persisted candidates without requiring a query or inference');
    await go('collections');await until(()=>Boolean(document.querySelector('#workbench-proposal-list .workbench-proposal')));
    if(innerWidth<=900){
      const filterToggle=document.querySelector('#workbench-filter-toggle');
      filterToggle.click();
      check(document.querySelector('#workbench-sidebar').classList.contains('is-open'),'mobile Collection filters open');
      check(document.querySelector('#workbench-sidebar').contains(document.activeElement),'opening Collection filters moves focus inside');
      document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
      check(!document.querySelector('#workbench-sidebar').classList.contains('is-open'),'Escape closes mobile Collection filters');
      check(document.activeElement===filterToggle,'closing Collection filters restores trigger focus');
    }
    const collapsedParent=document.querySelector('[data-collection-id="collection-parent"]');
    check(collapsedParent?.querySelector('.workbench-disclosure')?.getAttribute('aria-expanded')==='false','parent Collection starts collapsed in the fixture');
    check(collapsedParent?.querySelector('.workbench-tree-count')?.textContent==='2','collapsed parent shows unique keywords saved in its child Collections');
    const proposalCard=document.querySelector('#workbench-proposal-list .workbench-proposal');
    check(Boolean(proposalCard),'editable proposal renders from the saved Collection suggestion response');
    const proposalEvidence=proposalCard?.querySelector('.workbench-proposal-evidence');
    proposalEvidence?.querySelector('summary')?.click();await until(()=>proposalEvidence?.querySelectorAll('li').length===5);
    check(proposalEvidence?.querySelectorAll('li').length===5&&testRequests.filter(request=>request.path==='/api/v1/collections/suggestions/proposal-a'&&request.method==='GET').length===1,'proposal evidence lazily loads a bounded five-keyword detail page');
    if(proposalCard){
      proposalCard.querySelector('.workbench-proposal-edit').open=true;
      proposalCard.querySelector('input').value='Reviewed fixture Collection';
      proposalCard.querySelector('textarea').value='Edited before acceptance.';
      proposalCard.querySelector('.workbench-proposal-actions button:first-child').click();await wait(70);
    }
    const acceptRequest=testRequests.find(request=>request.path==='/api/v1/collections/suggestions/proposal-a/accept');
    check(acceptRequest?.method==='POST'&&JSON.parse(acceptRequest.body).name==='Reviewed fixture Collection'&&JSON.parse(acceptRequest.body).description==='Edited before acceptance.','accepted proposal sends the user-reviewed Collection fields');
    document.querySelector('#workbench-status button')?.click();await wait(70);
    check(testRequests.some(request=>request.path==='/api/v1/ai/classifications/reclassify'&&request.method==='POST'&&JSON.parse(request.body).keyword_ids.length===2),'proposal reclassification previews only the bounded related keyword IDs and does not start Fetch');
    document.querySelector('#workbench-proposal-list .workbench-proposal .workbench-proposal-actions button:last-child')?.click();await wait(60);
    check(testRequests.some(request=>request.path==='/api/v1/collections/suggestions/proposal-b/reject'&&request.method==='POST'),'proposal dismissal submits the explicit reject action');
    const workbenchSearch=document.querySelector('#workbench-query');workbenchSearch.value='fixture';workbenchSearch.dispatchEvent(new Event('input',{bubbles:true}));await wait(420);
    check(testRequests.some(request=>request.path.startsWith('/api/v1/datasets/latest/keywords?')&&request.path.includes('q=fixture'))&&document.querySelector('#workbench-rows tr'),'Collection keyword search requests the entered query and renders its matching page');
    workbenchSearch.value='';workbenchSearch.dispatchEvent(new Event('input',{bubbles:true}));await wait(420);
    document.querySelector('#workbench-next').click();await wait(30);
    check(testRequests.some(request=>request.path.startsWith('/api/v1/datasets/latest/keywords?')&&request.path.includes('offset=25'))&&document.querySelector('#workbench-page-info').textContent.includes('26'),'Collection keyword pagination loads the following page');
    document.querySelector('#workbench-prev').click();await wait(30);
    document.querySelector('.workbench-context-button')?.click();
    const picker=document.querySelector('.collection-picker');
    const pickerTrigger=picker?.querySelector('[role=combobox]');
    // Constrain the dialog to exercise the menu's limited-space placement branch.
    const pickerDialog=picker?.closest('dialog');if(pickerDialog){pickerDialog.style.height='440px';pickerDialog.style.maxHeight='440px';pickerDialog.style.overflow='auto';pickerDialog.scrollTop=0;}
    pickerTrigger?.click();
    const pickerList=picker?.querySelector('[role=listbox]');
    const pickerDialogRect=pickerDialog?.getBoundingClientRect();const pickerListRect=pickerList?.getBoundingClientRect();
    check(Boolean(picker?.classList.contains('opens-above')&&pickerDialogRect&&pickerListRect&&pickerListRect.top>=pickerDialogRect.top&&pickerListRect.bottom<=pickerDialogRect.bottom),'long merge destination list stays inside the constrained dialog '+JSON.stringify({opensAbove:picker?.classList.contains('opens-above'),dialogBottom:pickerDialogRect?.bottom,listTop:pickerListRect?.top,listBottom:pickerListRect?.bottom}));
    const lastPickerOption=pickerList?.querySelector('[role=option]:last-child');lastPickerOption?.dispatchEvent(new KeyboardEvent('keydown',{key:'End',bubbles:true}));
    check(Boolean(lastPickerOption&&document.activeElement===lastPickerOption&&pickerList.scrollTop>0),'keyboard can reach the last destination in a long merge list');
    lastPickerOption?.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
    check(pickerTrigger?.getAttribute('aria-expanded')==='false'&&document.activeElement===pickerTrigger,'closing the long merge list restores focus to its trigger');
    pickerTrigger?.click();
    picker?.querySelector('[role=option]')?.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
    check(pickerTrigger?.textContent.includes('Fixture Collection B'),'merge destination picker accepts keyboard selection');
    check(pickerTrigger?.getAttribute('aria-expanded')==='false','merge destination picker closes after selection');
    const mergeSection=[...document.querySelectorAll('.collection-manage-section')].find(section=>section.querySelector('.collection-picker'));
    mergeSection?.querySelector('.button-primary')?.click();
    check(document.querySelector('#workbench-collection-dialog')?.textContent.includes('Fixture Collection B'),'selected merge destination reaches the review step');
    check(document.querySelector('#workbench-collection-dialog').getAttribute('aria-labelledby')===document.querySelector('#workbench-collection-dialog [id$=title]')?.id,'merge review dialog exposes its title to assistive technology');
    check(document.activeElement===document.querySelector('#workbench-collection-dialog .collection-actions button'),'merge review places initial focus on the safe Cancel action');
    document.querySelector('#workbench-collection-dialog button')?.click();
    applyLocale('en');document.documentElement.dataset.theme='dark';await wait(60);
    document.querySelector('.workbench-context-button')?.click();
    const darkPicker=document.querySelector('.collection-picker');
    const darkTrigger=darkPicker?.querySelector('[role=combobox]');
    check(darkPicker?.closest('dialog')?.open,'merge picker opens in the dark theme');
    check(darkPicker?.closest('dialog')?.textContent.includes('Merge into another Collection'),'merge labels update in English');
    darkTrigger?.click();darkPicker?.querySelector('[role=option]')?.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
    check(darkTrigger?.getAttribute('aria-expanded')==='false','Escape closes the picker in the dark theme');
    document.querySelector('#workbench-collection-dialog button')?.click();
    applyLocale('vi');document.documentElement.dataset.theme='light';await wait(40);
    window.__checkpoint='collection create';document.querySelector('#collection-create').click();
    let collectionForm=document.querySelector('#workbench-collection-dialog form');
    check(document.querySelector('#workbench-collection-dialog').getAttribute('aria-labelledby')===document.querySelector('#workbench-collection-dialog [id$=title]')?.id,'create dialog exposes its title to assistive technology');
    collectionForm.elements.namedItem('name').value='Fixture created Collection';
    collectionForm.requestSubmit();await wait(60);
    check(testRequests.some(request=>request.path==='/api/v1/collections'&&request.method==='POST'&&JSON.parse(request.body).name==='Fixture created Collection'),'Collection creation submits the entered name to its API');
    window.__checkpoint='collection edit open';document.querySelector('.workbench-context-button')?.click();await wait(20);
    document.querySelector('.collection-manage-actions button')?.click();await wait(20);
    collectionForm=document.querySelector('#workbench-collection-dialog form');
    check(document.querySelector('#workbench-collection-dialog').getAttribute('aria-labelledby')===document.querySelector('#workbench-collection-dialog [id$=title]')?.id,'edit dialog exposes its title to assistive technology');
    collectionForm.elements.namedItem('name').value='Fixture renamed Collection';
    collectionForm.requestSubmit();await wait(60);
    check(testRequests.some(request=>request.path==='/api/v1/collections/collection-a'&&request.method==='PATCH'&&JSON.parse(request.body).name==='Fixture renamed Collection'),'Collection editing saves the changed name');
    window.__checkpoint='collection delete open';document.querySelector('.workbench-context-button')?.click();await wait(20);
    document.querySelector('.collection-danger-button')?.click();await wait(20);
    check(document.querySelector('#workbench-collection-dialog').getAttribute('aria-labelledby')===document.querySelector('#workbench-collection-dialog [id$=title]')?.id,'delete confirmation exposes its title to assistive technology');
    document.querySelector('#workbench-collection-dialog .button-primary')?.click();await wait(60);
    check(testRequests.some(request=>request.path==='/api/v1/collections/collection-a'&&request.method==='DELETE'),'Collection deletion requires and submits a separate confirmation');
    window.__checkpoint='bulk assignment';await until(()=>document.querySelector('#workbench-action')&&document.querySelector('#workbench-target'));
    const keywordCheck=document.querySelector('#workbench-rows tr input[type=checkbox]'),bulkAction=document.querySelector('#workbench-action'),bulkTarget=document.querySelector('#workbench-target'),bulkApply=document.querySelector('#workbench-bulk button:last-child');
    if(keywordCheck&&bulkAction&&bulkTarget&&bulkApply){keywordCheck.click();bulkAction.value='ADD';bulkAction.dispatchEvent(new Event('change',{bubbles:true}));bulkTarget.value='collection-b';bulkApply.click();await wait(80);}
    check(testRequests.some(request=>request.path==='/api/v1/collections/bulk'&&request.method==='POST'&&JSON.parse(request.body).action==='ADD'&&JSON.parse(request.body).keyword_ids?.includes('c'.repeat(64))&&JSON.parse(request.body).collection_id==='collection-b'),'bulk assignment sends only the selected keyword to the chosen Collection; route='+location.pathname+'; controls='+JSON.stringify({keyword:Boolean(keywordCheck),action:Boolean(bulkAction),target:Boolean(bulkTarget),apply:Boolean(bulkApply)}));
    window.__checkpoint='navigate to run history';
    await go('runs');await wait(40);
    const historyButton=document.querySelector('#run-history button');
    check(Boolean(historyButton),'saved run history renders a details action');
    historyButton?.click();await wait(40);
    const historyDetail=document.querySelector('#run-history-detail');
    check(!historyDetail.hidden&&historyDetail.getAttribute('aria-labelledby')===historyDetail.querySelector('h2')?.id,'run detail is exposed as a named region');
    check(historyButton.getAttribute('aria-expanded')==='true'&&historyButton.getAttribute('aria-controls')==='run-history-detail','run detail action exposes expanded state and target');
    check(document.activeElement===historyDetail,'opening run details moves focus to the detail region');
    check(historyDetail.textContent.includes('Dữ liệu một phần')&&historyDetail.textContent.includes('Lượt xem trang Wikimedia'),'run detail localizes source and status values: '+historyDetail.textContent);
    const runDetailLabels=[...historyDetail.querySelectorAll('dt')].map(label=>label.textContent);
    check(runDetailLabels.includes('Bản ghi nhà cung cấp trả về')&&runDetailLabels.includes('Khoảng thời gian quan sát')&&historyDetail.textContent.includes('20'),'run detail exposes the saved provider count and observation window');
    check(historyDetail.textContent.includes('Dữ liệu mô phỏng')&&!historyDetail.textContent.includes('SYNTHETIC'),'run detail localizes the data mode');
    check(historyDetail.textContent.includes('Một hoặc nhiều nguồn chỉ trả về dữ liệu một phần')&&!historyDetail.textContent.includes('SOURCE_COVERAGE_PARTIAL')&&!historyDetail.textContent.includes('CENSORED_TOP_LIST')&&!historyDetail.textContent.includes('wikimedia_pageviews_top_per_country'),'run detail hides internal identifiers behind a user-facing explanation');
    applyLocale('en');
    check(historyDetail.textContent.includes('Partial data')&&historyDetail.textContent.includes('One or more sources returned partial data'),'open run detail relocalizes with current language');
    applyLocale('vi');
    await wait(40);
    const currentHistoryButton=document.querySelector('#run-history button[aria-controls=run-history-detail]');
    check(currentHistoryButton?.getAttribute('aria-expanded')==='true','run detail trigger state survives locale refresh');
    historyDetail.querySelector('button').click();
    check(historyDetail.hidden&&currentHistoryButton?.getAttribute('aria-expanded')==='false'&&document.activeElement===currentHistoryButton,'closing run detail restores focus to its current opener');
    history.replaceState(null,'',location.pathname+'?q=renewables#keywords');window.dispatchEvent(new Event('hashchange'));
    check(location.pathname==='/keywords'&&location.hash==='','legacy keyword hash migrates to the clean keyword route');
    check(new URLSearchParams(location.search).get('q')==='renewables','legacy keyword deep link preserves the search query');
    check(document.querySelector('[data-nav=keywords]').getAttribute('aria-current')==='page','legacy keyword deep link activates keyword navigation');
    check(!document.querySelector('[data-view=overview]').hidden,'keyword route shows the existing overview explorer');
    check(location.search==='?q=renewables','legacy route preserves query string');
    history.replaceState(null,'',location.pathname+'#runs');window.dispatchEvent(new Event('hashchange'));
    check(location.pathname==='/runs'&&location.hash==='','legacy run hash migrates to the clean history route');
    document.querySelector('#run-id').value=RUN_A;document.querySelector('#load-run').click();await wait(180);
    check(document.querySelector('#runs-current').textContent===RUN_A,'run lookup');
    check(document.querySelector('#run-note').textContent.includes('Lần phân tích'),'Vietnamese dynamic run label');
    check(document.querySelector('#run-status').textContent.includes('một phần'),'partial run status');
    check(document.querySelector('#keyword-count').textContent==='1.234','Vietnamese number format');
    check(document.querySelector('#quality-coverage').textContent.includes('404'),'partial source coverage');
    check(document.querySelector('#quality-staleness').textContent.includes('3 ngày'),'stale observation');
    check(document.querySelector('#global-notice').textContent.includes('SYNTHETIC'),'synthetic mode warning');
    await go('quality');
    const qualityCopy=document.querySelector('[data-view=quality]').textContent;
    check(qualityCopy.includes('Số bản ghi hợp lệ / bị loại / trùng')&&qualityCopy.includes('Chưa có số liệu báo cáo'),'Vietnamese data-quality labels describe reported metrics without API jargon');
    check(qualityCopy.includes('Danh sách trang chỉ hiển thị một phần')&&qualityCopy.includes('không đồng nghĩa với 0 lượt xem'),'Vietnamese page-list limitation explains absence versus zero');
    applyLocale('en');
    const englishQualityCopy=document.querySelector('[data-view=quality]').textContent;
    check(englishQualityCopy.includes('Valid / rejected / duplicate record counts')&&englishQualityCopy.includes('No figures reported'),'English data-quality labels avoid implementation jargon');
    check(englishQualityCopy.includes('Partial page list')&&englishQualityCopy.includes('does not mean it had zero views'),'English page-list limitation explains absence versus zero');
    applyLocale('vi');

    await go('overview');await wait(20);
    check(document.querySelector('#rows').textContent.includes('<img'),'untrusted keyword rendered as text');
    check(!window.pwned&&!document.querySelector('#rows img'),'keyword XSS blocked');
    check(document.querySelector('#rows').textContent.includes('—'),'null score remains missing');
    const detailButton=document.querySelector('#rows button');
    detailButton.focus();detailButton.click();await wait(20);
    check(document.querySelector('#detail-dialog').open,'detail dialog opens');
    check(document.querySelector('#detail-content').textContent.includes('DAY_UNAVAILABLE'),'missing date evidence');
    check(document.querySelector('#detail-content .detail-history-chart circle')?.parentElement.querySelectorAll('circle').length===2,'keyword history plots each persisted observation');
    check(document.querySelectorAll('#detail-content .detail-history-values li').length===2&&!document.querySelector('#detail-content .detail-history-values').textContent.includes('2026-01-07'),'keyword history keeps the unavailable day absent');
    check(document.querySelector('#detail-content .detail-history-values').textContent.includes('0'),'a stored zero remains visible in keyword history');
    check(!document.querySelector('#detail-content a'),'unsafe evidence link rejected');
    check(document.activeElement.closest('dialog')!==null,'dialog focus');
    check(document.querySelector('#detail-content').textContent.includes('Điểm / trạng thái'),'Vietnamese detail labels');
    applyLocale('en');
    check(document.querySelector('#detail-content').textContent.includes('Score / status'),'open detail relocalizes to English');
    applyLocale('vi');
    document.querySelector('#detail-dialog [data-close]').click();
    check(!document.querySelector('#detail-dialog').open,'dialog closes');

    document.querySelector('#next').click();await wait(20);
    check(testRequests.some(request=>request.path.includes('offset=20')),'pagination request');
    const search=document.querySelector('#search');search.value='empty';
    search.dispatchEvent(new Event('input',{bubbles:true}));await wait(430);
    check(!document.querySelector('#empty').hidden,'empty search state');

    await go('research');
    check(Boolean(document.querySelector('#research-form')&&document.querySelector('#research-records')),'persistent research workflow form and saved-record list');
    check(document.querySelector('[data-view=research]').textContent.includes('nhu cầu thị trường'),'research page keeps commercial evidence boundaries visible');
    document.querySelector('#research-keyword').value='c'.repeat(64);
    document.querySelector('#research-subject').value='Fixture product idea';
    document.querySelector('#research-hypothesis').value='A testable hypothesis based on the saved trend signal.';
    document.querySelector('#research-category').value='Home organization';
    document.querySelector('#research-niche').value='Small apartments';
    document.querySelector('#research-competitors').value='Review products before drawing conclusions.';
    document.querySelector('#research-market-evidence').value='Evidence required before commercial validation.';
    document.querySelector('#research-ip').value='Check brand and IP evidence.';
    document.querySelector('#research-risks').value='Demand is not validated.';
    document.querySelector('#research-findings').value='Research is still in progress.';
    document.querySelector('#research-form').requestSubmit();await wait(80);
    check(testRequests.some(request=>request.path==='/api/v1/research'&&request.method==='POST'&&JSON.parse(request.body).subject==='Fixture product idea'&&JSON.parse(request.body).keyword_id==='c'.repeat(64)&&JSON.parse(request.body).market_evidence==='Evidence required before commercial validation.'),'Product Research links a saved keyword and records the entered hypothesis and market evidence');
    check(document.querySelector('#research-records .research-record h3')?.textContent==='Fixture product idea','saved hypothesis appears in the research list');
    const researchStatus=document.querySelector('#research-records select');researchStatus.value='RESEARCHING';researchStatus.dispatchEvent(new Event('change',{bubbles:true}));await wait(50);
    check(testRequests.some(request=>request.path==='/api/v1/research/research-fixture'&&request.method==='PATCH'&&JSON.parse(request.body).status==='RESEARCHING'),'Product Research status persists through its update action');
    await go('products');
    check(document.querySelector('#product-library-records .product-idea-card h3')?.textContent==='Saved fixture organizer','Product Library reopens saved hypotheses without requesting inference');
    const productScope=document.querySelector('#ai-product-collection-scope');productScope.focus();
    await until(()=>[...productScope.options].some(option=>option.value==='collection-a'));
    productScope.value='collection-a';
    document.querySelector('#ai-product-query').value='';document.querySelector('#ai-product-search-form').requestSubmit();
    await until(()=>testRequests.some(request=>request.path.includes('collection_ids=collection-a')&&!request.path.includes('&q='))&&document.querySelector('#ai-product-status').textContent.includes('25'));
    check(testRequests.some(request=>request.path.includes('collection_ids=collection-a')&&!request.path.includes('&q=')),'product candidate search discovers saved keywords from the chosen Collection without requiring a text query');
    check(document.querySelector('#ai-product-status').textContent.includes('51'),'candidate search reports the full saved match count alongside the visible page');
    const topicScope=document.querySelector('#ai-product-topic-scope');
    await until(()=>[...topicScope.options].some(option=>option.value==='home_living'));
    topicScope.value='home_living';document.querySelector('#ai-product-search-form').dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}));
    await until(()=>testRequests.some(request=>request.path.includes('topic_category_id=home_living'))&&document.querySelector('#ai-product-search-results input[type="checkbox"]'));
    check(testRequests.some(request=>request.path.includes('collection_ids=collection-a')&&request.path.includes('topic_category_id=home_living')),'Product Opportunities combines saved Collection and topic filters against persisted keywords');
    document.querySelector('#ai-product-search-results input[type=checkbox]').click();
    document.querySelector('#ai-product-generate-form').requestSubmit();
    await until(()=>[...document.querySelectorAll('#ai-product-results .ai-product-card h3')].some(node=>node.textContent==='Synthetic travel organizer'));
    const hypothesisCard=[...document.querySelectorAll('#ai-product-results .ai-product-card')].find(node=>node.querySelector('h3')?.textContent==='Synthetic travel organizer');
    const marketplaceLinks=[...hypothesisCard.querySelectorAll('.ai-product-output-section a')];
    check(marketplaceLinks.map(link=>link.textContent).join('|')==='Amazon US|Etsy|Walmart|AliExpress|Alibaba','product hypotheses include all five marketplace research links');
    check(marketplaceLinks.every(link=>link.target==='_blank'&&link.rel.includes('noopener')&&link.rel.includes('noreferrer'))&&!hypothesisCard.textContent.includes('Unsafe test destination'),'marketplace links open safely and reject unlisted hosts');
    hypothesisCard.querySelectorAll('.ai-product-card-actions button')[1].click();
    await until(()=>testRequests.some(request=>request.path==='/api/v1/research'&&request.method==='POST'&&JSON.parse(request.body).subject==='Synthetic travel organizer'));
    const directResearch=JSON.parse(testRequests.find(request=>request.path==='/api/v1/research'&&request.method==='POST'&&JSON.parse(request.body).subject==='Synthetic travel organizer').body);
    check(directResearch.product_idea_id==='d'.repeat(32)&&directResearch.collection_ids.includes('collection-a')&&directResearch.findings.includes('Materials: Recycled fabric')&&directResearch.findings.includes('Manufacturing considerations: Review production capacity.')&&directResearch.findings.includes('Export considerations: Check current export requirements.'),'one-step Research action first saves a linked Product Opportunity and carries Collections plus manufacturing/export context');
    await until(()=>hypothesisCard.querySelector('.ai-product-card-actions button:nth-of-type(1)')?.disabled);
    hypothesisCard.querySelector('.ai-product-card-actions button').click();
    await until(()=>[...document.querySelectorAll('#product-library-records .product-idea-card h3')].some(node=>node.textContent==='Synthetic travel organizer'));
    const savedHypothesis=[...document.querySelectorAll('#product-library-records .product-idea-card')].find(node=>node.querySelector('h3')?.textContent==='Synthetic travel organizer');
    check([...savedHypothesis.querySelectorAll('.ai-product-output-section a')].map(link=>link.textContent).join('|')==='Amazon US|Etsy|Walmart|AliExpress|Alibaba','saved hypotheses retain safe marketplace research links when reopened');
    const productWatchButtons=savedHypothesis.querySelectorAll('.product-idea-watch-actions button');productWatchButtons[0].click();
    await until(()=>testRequests.some(request=>request.path==='/api/v1/watchlist'&&request.method==='POST'&&JSON.parse(request.body).entity_type==='PRODUCT_OPPORTUNITY'));
    productWatchButtons[1].click();await until(()=>testRequests.filter(request=>request.path==='/api/v1/watchlist'&&request.method==='POST'&&JSON.parse(request.body).entity_type==='NICHE').length>=2);
    check(productWatchButtons.length===2,'saved Product Opportunity exposes contextual follow actions for its record and user-defined niche');
    check(testRequests.some(request=>request.path==='/api/v1/ai/product-ideas'&&request.method==='POST'&&JSON.parse(request.body).job_id==='synthetic-job-fixture'&&JSON.parse(request.body).recommendation_index===0),'Save sends only the completed recommendation job reference to the Product Library');
    savedHypothesis.querySelector('.product-reference-list summary').click();
    const referenceAdd=savedHypothesis.querySelector('.product-reference-add');
    for(const [name,value] of Object.entries({title:'Woven storage basket',retailer:'Fixture Market',price:'29.95',currency:'usd',listing_url:'https://example.com/listing/1',observed_at:'2026-11-29',evidence:'Manually reviewed listing',competitor_notes:'Natural fiber competitor.'}))referenceAdd.elements.namedItem(name).value=value;
    referenceAdd.querySelector('button[type="submit"]').click();await until(()=>testRequests.some(request=>request.method==='POST'&&request.path.endsWith('/references')));
    const renderedReference=await until(()=>[...document.querySelectorAll('#product-library-records .product-idea-card')].find(node=>node.querySelector('h3')?.textContent==='Synthetic travel organizer')?.querySelector('.product-reference-form input[name="title"]')?.value==='Woven storage basket'&&!([...document.querySelectorAll('#product-library-records .product-idea-card')].find(node=>node.querySelector('h3')?.textContent==='Synthetic travel organizer')?.querySelector('.product-reference-form')?.classList.contains('product-reference-add')));
    let referenceCard=[...document.querySelectorAll('#product-library-records .product-idea-card')].find(node=>node.querySelector('h3')?.textContent==='Synthetic travel organizer');
    let referenceForm=[...referenceCard.querySelectorAll('.product-reference-form')].find(form=>form.elements.namedItem('title')?.value==='Woven storage basket');
    check(renderedReference&&Boolean(referenceForm)&&!referenceForm?.classList.contains('product-reference-add'),'manual marketplace reference is rendered after saving');
    check(referenceForm?.querySelector('a')?.href.startsWith('https://')&&referenceForm?.querySelector('a')?.rel.includes('noopener')&&referenceForm?.querySelector('a')?.target==='_blank','manual listing link opens safely in a new tab');
    if(referenceForm){referenceForm.elements.namedItem('price').value='34.5';referenceForm.requestSubmit();await until(()=>testRequests.some(request=>request.method==='PATCH'&&request.path.includes('/references/')));}
    check(window.fixtureProductIdeas.find(item=>item.id==='d'.repeat(32)).user_edits.marketplace_references[0].price===34.5,'manual reference edits persist separately from the AI recommendation snapshot');
    const referenceResearch=referenceCard.querySelector('.product-idea-actions button');referenceResearch.click();
    await until(()=>testRequests.some(request=>request.method==='POST'&&request.path==='/api/v1/research'&&JSON.parse(request.body).market_evidence.includes('Woven storage basket')));
    check(testRequests.some(request=>request.path==='/api/v1/research'&&JSON.parse(request.body).market_evidence.includes('https://example.com/listing/1')),'Product Research draft carries the checked listing and observation context');
    check(window.syntheticAiFixtureResponses===1&&!testRequests.some(request=>/openrouter|serpapi|googleapis/i.test(request.path)),'hypothesis rendering uses one in-page synthetic fixture and makes no provider calls');
    let ideaCard=[...document.querySelectorAll('#product-library-records .product-idea-card')].find(node=>node.querySelector('h3')?.textContent==='Synthetic travel organizer');
    check(ideaCard.querySelector('.product-idea-related a[href="/collections?keyword_id='+('c'.repeat(64))+'"][data-deep-route]')?.textContent==='Synthetic travel keyword','saved idea links to its durable keyword detail');
    check(ideaCard.querySelector('.product-idea-related a[href="/collections/collection-a"][data-deep-route]')?.textContent==='Fixture Collection A','saved idea links to its related Collection detail');
    ideaCard.querySelector('.product-idea-actions button').click();
    await until(()=>testRequests.some(request=>request.path==='/api/v1/research'&&request.method==='POST'&&JSON.parse(request.body).subject==='Synthetic travel organizer'));
    const researchFromLibrary=testRequests.filter(request=>request.path==='/api/v1/research'&&request.method==='POST'&&JSON.parse(request.body).subject==='Synthetic travel organizer').at(-1);
    check(researchFromLibrary&&JSON.parse(researchFromLibrary.body).status==='DRAFT'&&JSON.parse(researchFromLibrary.body).keyword_id==='c'.repeat(64)&&JSON.parse(researchFromLibrary.body).product_idea_id==='d'.repeat(32)&&JSON.parse(researchFromLibrary.body).collection_ids.includes('collection-a')&&JSON.parse(researchFromLibrary.body).market_evidence.includes('d'.repeat(32))&&JSON.parse(researchFromLibrary.body).findings.includes('Materials: Recycled fabric')&&JSON.parse(researchFromLibrary.body).findings.includes('Manufacturing considerations: Review production capacity.')&&JSON.parse(researchFromLibrary.body).findings.includes('Export considerations: Check current export requirements.')&&JSON.parse(researchFromLibrary.body).findings.includes('Interview target users.'),'Product Library creates a prefilled Research draft with structured Product, Keyword and Collection links, evidence, materials, production/export considerations and AI provenance');
    await until(()=>ideaCard.querySelector('.product-idea-meta a[href="/research"]'));
    check(ideaCard.querySelector('.product-idea-actions button').disabled&&ideaCard.querySelector('.product-idea-meta a[href="/research"]'),'successful Research transfer disables duplicate submission and links to the Research workspace');
    const ideaCompare=ideaCard.querySelector('.product-idea-actions input[type=checkbox]');ideaCompare.checked=true;ideaCompare.dispatchEvent(new Event('change',{bubbles:true}));
    const seededIdeaCard=[...document.querySelectorAll('#product-library-records .product-idea-card')].find(node=>node.querySelector('h3')?.textContent==='Saved fixture organizer');
    const seededCompare=seededIdeaCard.querySelector('.product-idea-actions input[type=checkbox]');seededCompare.checked=true;seededCompare.dispatchEvent(new Event('change',{bubbles:true}));
    check(document.querySelector('#product-library-compare table')?.textContent.includes('Synthetic travel organizer'),'saved opportunities can be compared side by side');
    check(document.querySelector('#product-library-compare table')?.textContent.includes('Woven storage basket'),'Product Library comparison includes manual marketplace references');
    referenceCard=[...document.querySelectorAll('#product-library-records .product-idea-card')].find(node=>node.querySelector('h3')?.textContent==='Synthetic travel organizer');
    window.confirm=()=>true;
    referenceCard.querySelector('.product-reference-form button.text-button').click();await wait(50);
    check(!window.fixtureProductIdeas.find(item=>item.id==='d'.repeat(32)).user_edits.marketplace_references.length,'manual marketplace reference can be removed');
    const industryFilter=document.querySelector('#product-library-industry');industryFilter.value='gaming';industryFilter.dispatchEvent(new Event('input',{bubbles:true}));await wait(300);
    check(testRequests.some(request=>request.path.includes('industry=gaming'))&&document.querySelectorAll('#product-library-records .product-idea-card').length===2,'Industry/topic filter uses saved taxonomy context');
    const collectionFilter=document.querySelector('#product-library-collection');collectionFilter.value='fixture collection';collectionFilter.dispatchEvent(new Event('input',{bubbles:true}));await wait(300);
    check(testRequests.some(request=>request.path.includes('collection=fixture+collection'))&&document.querySelectorAll('#product-library-records .product-idea-card').length===2,'Collection filter uses saved membership context');
    const createdFrom=document.querySelector('#product-library-created-from');createdFrom.value='2026-11-29';createdFrom.dispatchEvent(new Event('change',{bubbles:true}));await wait(50);
    check(testRequests.some(request=>request.path.includes('created_from=2026-11-29'))&&document.querySelectorAll('#product-library-records .product-idea-card').length===1,'created-date range filters saved opportunities');
    const createdTo=document.querySelector('#product-library-created-to');createdTo.value='2026-11-20';const requestCountBeforeInvalidRange=testRequests.length;createdTo.dispatchEvent(new Event('change',{bubbles:true}));await wait(20);
    check(testRequests.length===requestCountBeforeInvalidRange&&document.querySelector('#product-library-status-message').textContent.includes('ngày kết thúc'),'invalid created-date range is caught without sending another request');
    industryFilter.value='';collectionFilter.value='';createdFrom.value='';createdTo.value='';createdTo.dispatchEvent(new Event('change',{bubbles:true}));await wait(50);
    const updatedFrom=document.querySelector('#product-library-updated-from');updatedFrom.value='2026-11-29';updatedFrom.dispatchEvent(new Event('change',{bubbles:true}));await wait(50);
    check(testRequests.some(request=>request.path.includes('updated_from=2026-11-29'))&&document.querySelectorAll('#product-library-records .product-idea-card').length===1,'updated-date range filters saved opportunities');
    const updatedTo=document.querySelector('#product-library-updated-to');updatedTo.value='2026-11-20';const requestCountBeforeInvalidUpdatedRange=testRequests.length;updatedTo.dispatchEvent(new Event('change',{bubbles:true}));await wait(20);
    check(testRequests.length===requestCountBeforeInvalidUpdatedRange&&document.querySelector('#product-library-status-message').textContent.includes('ngày kết thúc'),'invalid updated-date range is caught without sending another request');
    updatedFrom.value='';updatedTo.value='';updatedTo.dispatchEvent(new Event('change',{bubbles:true}));await wait(50);
    ideaCard=[...document.querySelectorAll('#product-library-records .product-idea-card')].find(node=>node.querySelector('h3')?.textContent==='Synthetic travel organizer');
    const editDetails=ideaCard.querySelector('.product-idea-edit');editDetails.open=true;
    const editedName=editDetails.querySelector('input');editedName.value='Edited synthetic travel kit';
    editDetails.querySelector('button').click();
    await until(()=>[...document.querySelectorAll('#product-library-records .product-idea-card h3')].some(node=>node.textContent==='Edited synthetic travel kit'));
    check(window.fixtureProductIdeas.find(item=>item.id==='d'.repeat(32)).recommendation.product_name==='Synthetic travel organizer','user edits remain separate from the immutable synthetic AI snapshot');
    let editedCard=[...document.querySelectorAll('#product-library-records .product-idea-card')].find(node=>node.querySelector('h3')?.textContent==='Edited synthetic travel kit');
    editedCard.querySelector('.product-idea-actions button[aria-pressed]').click();await wait(40);
    check(window.fixtureProductIdeas.find(item=>item.id==='d'.repeat(32)).is_favorite,'favorite action persists independently');
    document.querySelector('#product-library-favorites').click();await wait(50);
    check(document.querySelectorAll('#product-library-records .product-idea-card').length===1,'favorite filter narrows the saved library');
    window.confirm=()=>true;
    document.querySelector('#product-library-records .product-idea-actions button.text-button').click();await wait(50);
    check(!window.fixtureProductIdeas.some(item=>item.id==='d'.repeat(32)),'remove action deletes only the chosen saved idea');
    check(!document.querySelector('[data-nav=refresh]'),'scheduler navigation is absent');
    check(!document.querySelector('[data-nav=usage]'),'unmeasured AI usage navigation is absent');
    await go('overview');
    const requestsBeforeTab=testRequests.length;
    document.querySelector('[data-dashboard-tab=analysis]').click();
    check(document.querySelector('[data-dashboard-tab=analysis]').getAttribute('aria-selected')==='true','Analysis semantic tab selected');
    check(new URLSearchParams(location.search).get('q')==='empty','tab route preserves the active query parameter');
    check(testRequests.length===requestsBeforeTab,'dashboard tab does not request data');
    document.querySelector('[data-dashboard-tab=overview]').focus();
    document.querySelector('[data-dashboard-tab=overview]').dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true}));
    check(document.querySelector('[data-dashboard-tab=analysis]').getAttribute('aria-selected')==='true','ArrowRight changes tabs');
    await go('settings');
    const scheduleForm=document.querySelector('#settings-schedule-form');
    scheduleForm.elements.namedItem('name').value='Daily synthetic check';
    scheduleForm.elements.namedItem('operator-key').value='offline-scheduler-key-0123456789';
    scheduleForm.requestSubmit();await wait(60);
    check(testRequests.some(request=>request.path==='/api/v1/scheduler'&&request.method==='POST'&&JSON.parse(request.body).name==='Daily synthetic check'),'scheduler create submits through its protected API');
    check(Boolean(document.querySelector('#settings-schedules .schedule-edit')),'new disabled schedule appears in the saved list');
    document.querySelector('#settings-schedules .schedule-edit').click();
    check(scheduleForm.elements.namedItem('name').value==='Daily synthetic check'&&scheduleForm.elements.namedItem('time').value==='09:00','schedule edit loads saved values into the form');
    scheduleForm.elements.namedItem('name').value='Weekly synthetic review';
    scheduleForm.elements.namedItem('frequency').value='WEEKLY';
    scheduleForm.elements.namedItem('timezone').value='America/Los_Angeles';
    scheduleForm.elements.namedItem('time').value='10:30';
    scheduleForm.elements.namedItem('operator-key').value='offline-scheduler-key-0123456789';
    scheduleForm.requestSubmit();await wait(80);
    const schedulePatch=testRequests.find(request=>request.path==='/api/v1/scheduler/'+'e'.repeat(32)&&request.method==='PATCH');
    const scheduleBody=schedulePatch?JSON.parse(schedulePatch.body):{};
    check(scheduleBody.name==='Weekly synthetic review'&&scheduleBody.frequency==='WEEKLY'&&scheduleBody.timezone==='America/Los_Angeles'&&scheduleBody.hour===10&&scheduleBody.minute===30,'schedule edit persists frequency, timezone and run time');
    check(schedulePatch?.headers?.Authorization==='Bearer offline-scheduler-key-0123456789'&&scheduleForm.elements.namedItem('operator-key').value===''&&!Object.values(localStorage).some(value=>String(value).includes('offline-scheduler-key'))&&!Object.values(sessionStorage).some(value=>String(value).includes('offline-scheduler-key')),'schedule editing uses and clears a transient operator key');
    document.querySelector('[data-theme-toggle]').click();
    document.querySelector('[data-locale-toggle]').click();
    await wait(300);
    check(document.documentElement.dataset.theme==='dark','dark theme toggle');
    check(document.documentElement.lang==='en','English toggle');
    check(document.querySelector('#keyword-count').textContent==='1,234','English number format: '+document.querySelector('#keyword-count').textContent+'; locale='+document.documentElement.lang);
    check(document.querySelector('#run-note').textContent.includes('Run '),'English dynamic run label');
    check(document.querySelector('[data-nav=overview]').textContent.includes('Overview'),'English navigation translation');
    check(document.querySelector('#rows').closest('table').querySelector('th[data-i18n="table.topic"]').textContent.includes('TOPIC'),'English Discover table translation');

    document.querySelector('[data-locale-toggle]').click();
    check(document.documentElement.lang==='vi','switch back to Vietnamese');
    document.querySelector('[data-theme-toggle]').click();
    check(document.documentElement.dataset.theme==='light','switch back to light');
    document.querySelector('#run-id').value='d'.repeat(32);
    document.querySelector('#load-run').click();await wait(40);
    check(document.querySelector('#global-notice').textContent.includes('Không tìm thấy'),'read auth/not-found error visible');

    const apiUri=API_MODULE_URI;
    const {getJson}=await import(apiUri);
    try{await getJson('/api/auth-fail');check(false,'401 must fail closed');}
    catch(error){check(String(error).includes('không có quyền'),'localized 401');}
    try{await getJson('/api/status-403');check(false,'403 must fail closed');}
    catch(error){check(String(error).includes('bị từ chối'),'localized 403');}
    try{await getJson('/api/status-409');check(false,'409 must fail');}
    catch(error){check(String(error).includes('đang chạy'),'409 response');}
    try{await getJson('/api/status-429');check(false,'429 must fail');}
    catch(error){check(String(error).includes('giới hạn'),'429 response');}
    try{await getJson('/api/status-503');check(false,'5xx must fail');}
    catch(error){check(String(error).includes('Backend hoặc storage'),'localized 503 response');}
    try{await getJson('/api/status-500');check(false,'unmapped 5xx must fail');}
    catch(error){check(String(error).includes('HTTP 500'),'generic 5xx response');}
    try{await getJson('/api/network-fail');check(false,'network failure must fail');}
    catch(error){check(String(error).includes('Không kết nối'),'localized network failure');}
    try{await getJson('/api/invalid-json');check(false,'invalid JSON rejected');}
    catch(error){check(String(error).includes('không hợp lệ'),'invalid JSON message');}
    try{await getJson('/api/timeout-json',{timeoutMs:20});check(false,'request timeout');}
    catch(error){check(String(error).includes('quá thời gian'),'body timeout message');}
    const nativeTimeout=window.setTimeout;
    window.setTimeout=(callback,delay,...args)=>nativeTimeout(callback,delay===2000?0:delay,...args);
    document.querySelector('#run-id').value='b'.repeat(32);document.querySelector('#load-run').click();await wait(120);
    check(testRequests.filter(request=>request.path==='/api/runs/'+'b'.repeat(32)).length===31,'bounded run polling');
    check(document.querySelector('#global-notice').textContent.includes('30 lần kiểm tra'),'polling stop status');
    window.setTimeout=nativeTimeout;
    const writes=testRequests.filter(request=>request.method!=='GET');
    check(writes.length===31&&writes.every(request=>[
      'POST /api/v1/collections','PATCH /api/v1/collections/collection-a',
      'DELETE /api/v1/collections/collection-a','POST /api/v1/collections/bulk',
      'POST /api/v1/collections/suggestions/proposal-a/accept',
      'POST /api/v1/collections/suggestions/proposal-b/reject',
      'PATCH /api/v1/ai/proposals/proposal-a','POST /api/v1/ai/classifications/reclassify',
      'POST /api/v1/research','PATCH /api/v1/research/research-fixture',
      'POST /api/v1/watchlist','DELETE /api/v1/watchlist/watch-keyword',
      'POST /api/v1/niches','PATCH /api/v1/niches/niche-fixture','DELETE /api/v1/niches/niche-fixture',
      'PATCH /api/v1/seasonal-calendar/thanksgiving',
      'POST /api/v1/ai/recommendations','POST /api/v1/ai/product-ideas','PATCH /api/v1/ai/product-ideas/'+'d'.repeat(32),
      'POST /api/v1/ai/product-ideas/'+'d'.repeat(32)+'/references',
      'PATCH /api/v1/ai/product-ideas/'+'d'.repeat(32)+'/references/'+'f'.repeat(32),
      'DELETE /api/v1/ai/product-ideas/'+'d'.repeat(32)+'/references/'+'f'.repeat(32),
      'DELETE /api/v1/ai/product-ideas/'+'d'.repeat(32),
      'POST /api/v1/scheduler','PATCH /api/v1/scheduler/'+'e'.repeat(32)
    ].includes(request.method+' '+request.path)),'offline browser writes match explicitly exercised Collection, Research, Product Library, Watchlist, and Scheduler actions: '+testRequests.filter(request=>request.method!=='GET').map(request=>request.method+' '+request.path).join(', '));
    check(!testRequests.some(request=>request.path.startsWith('/api/v1/fetches')),'offline browser workflow did not submit a provider Fetch');
    check(!testRequests.some(request=>/token|secret|credential/i.test(JSON.stringify(request.headers))),'no credential header');
    check(!testRequests.some(request=>request.path==='/api/config'),'no auth-capability inference from config');
    check(localStorage.getItem('trendscout.theme')==='light','light preference persisted');
    check(localStorage.getItem('trendscout.locale')==='vi','Vietnamese preference persisted');
    document.querySelector('[data-theme-toggle]').click();
    document.querySelector('[data-locale-toggle]').click();
    check(localStorage.getItem('trendscout.theme')==='dark','theme saved');
    check(localStorage.getItem('trendscout.locale')==='en','locale saved');
    check(!Object.keys(localStorage).some(key=>/token|secret|credential/i.test(key)),'no credential storage');
    check(document.documentElement.scrollWidth<=innerWidth+1,'document horizontal overflow');
    await go('products');
    if(document.querySelector('#product-library-favorites').checked)document.querySelector('#product-library-favorites').click();
    await until(()=>[...document.querySelectorAll('#product-library-records .product-idea-card h3')].some(node=>node.textContent==='Synthetic travel organizer'));
    const finalCards=[...document.querySelectorAll('#product-library-records .product-idea-card')];
    const finalKeywordLink=[...document.querySelectorAll('#product-library-records .product-idea-related a')].find(link=>link.href.includes('keyword_id='));
    finalKeywordLink?.click();
    await until(()=>document.querySelector('#workbench-detail')?.textContent.includes('Fixture topic'));
    check(location.pathname==='/collections'&&!new URLSearchParams(location.search).has('keyword_id'),'keyword deep link opens its saved detail and clears its one-time route parameter: '+location.pathname+location.search+'; '+document.querySelector('#workbench-detail')?.textContent.slice(0,120)+'; cards='+finalCards.map(card=>card.querySelector('h3')?.textContent).join(',')+'; link='+finalKeywordLink?.href);
    check(testRequests.some(request=>request.path==='/api/v1/collections/keywords/'+'c'.repeat(64)),'keyword deep link loads persisted keyword detail: '+testRequests.slice(-8).map(request=>request.path).join(','));
    await go('products');
    await until(()=>[...document.querySelectorAll('#product-library-records .product-idea-card h3')].some(node=>node.textContent==='Synthetic travel organizer'));
    [...document.querySelectorAll('#product-library-records .product-idea-related a')].find(link=>link.href.endsWith('/collections/collection-a'))?.click();
    await until(()=>location.pathname==='/collections/collection-a');
    check(document.querySelector('[data-nav="collections"]')?.getAttribute('aria-current')==='page','Collection deep link opens the selected Collection workspace');
  }catch(error){errors.push('exception at '+(window.__checkpoint||'initial workflow')+': '+String(error));}
  document.body.setAttribute('data-browser-result',errors.length?'FAIL: '+errors.join('; '):'PASS');
})();
</script>"""


def main():
    require_linux_network_isolation()
    chrome = find_chrome()
    if not chrome:
        raise SystemExit("Chrome unavailable")
    html = (PUBLIC / "index.html").read_text(encoding="utf-8")
    invalid_preferences = """<script>try{localStorage.setItem('trendscout.theme','sepia');localStorage.setItem('trendscout.locale','fr')}catch{}</script>"""
    check = CHECK.replace("RUN_A", json.dumps("a" * 32))
    with tempfile.TemporaryDirectory(prefix="trendscout-browser-") as directory:
        for width in (320, 390, 768, 1024, 1440, 1920):
            page_html = html
            if width == 768:
                page_html = page_html.replace(
                    "<script>\n    (() => {", invalid_preferences + "<script>\n    (() => {", 1
                )
            width_check = check.replace(
                "INVALID_PREFERENCE_TEST", "true" if width == 768 else "false"
            ).replace("RELOAD_TEST", "true" if width == 320 else "false")
            width_check = width_check.replace(
                "API_MODULE_URI", json.dumps("/modules/api.js")
            ).replace("I18N_MODULE_URI", json.dumps("/modules/i18n.js"))
            if width == 768:
                page_html = page_html.replace(
                    "<script>\n    (() => {", invalid_preferences + "<script>\n    (() => {", 1
                )
            env = {
                key: value
                for key, value in os.environ.items()
                if key.lower() not in ("http_proxy", "https_proxy", "all_proxy", "no_proxy")
            }
            page_html = page_html.replace("</body>", FAKE + width_check + "</body>")
            with serve_offline_frontend(PUBLIC, page_html) as app_url:
                command = [
                    chrome,
                    "--headless",
                    "--no-sandbox",
                    "--disable-gpu",
                    "--disable-background-networking",
                    "--disable-extensions",
                    "--no-proxy-server",
                    "--disable-sync",
                    "--disable-component-update",
                    "--no-first-run",
                    "--user-data-dir=" + directory + "/profile-" + str(width),
                    "--window-size=" + str(width) + ",1000",
                    "--virtual-time-budget=24000",
                    "--dump-dom",
                    app_url,
                ]
                result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                                        errors="replace", timeout=90, env=env)
            if result.returncode or 'data-browser-result="PASS"' not in result.stdout:
                marker = (
                    result.stdout.split("data-browser-result=", 1)[-1][:2400]
                    if "data-browser-result=" in result.stdout
                    else "missing browser result: " + result.stdout[-4000:]
                )
                raise SystemExit(
                    "Chrome "
                    + str(width)
                    + " failed: "
                    + marker
                    + " (exit "
                    + str(result.returncode)
                    + ")"
                )
            print(
                "Chrome "
                + str(width)
                + "px, locale/theme, all views, niche and seasonal planning, Collection CRUD, Research fixtures, no Fetch, XSS: PASS"
            )


if __name__ == "__main__":
    main()
