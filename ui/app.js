'use strict';
const $ = id => document.getElementById(id)
const esc = text => String(text??'').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c])
const send = (action,data={}) => window.webkit.messageHandlers.observer.postMessage(JSON.stringify({action,...data}))
const time = iso => iso ? String(iso).slice(0,19).replace('T',' ')+' UTC' : 'Unavailable'
const hm = unix => new Date(unix*1000).toISOString().slice(11,16)
const price = x => Number(x).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2})
const title = x => x ? x[0].toUpperCase()+x.slice(1) : 'Unknown'
const pct = x => '<span class="'+(x<0?'negative':x>0?'positive':'')+'">'+Number(x).toFixed(2)+'%</span>'
const button = (action,label,cls='link') => '<button class="'+cls+'" data-action="'+action+'">'+esc(label)+'</button>'
const card = (s,cls='') => '<section class="card '+cls+'">'+s+'</section>'
const row = (a,b) => '<div class="rowline"><b>'+esc(a)+'</b><span class="muted compact">'+esc(b)+'</span></div>'
const tbl = (heads,rows) => '<div class="table"><table><thead><tr>'+heads.map(x=>'<th>'+esc(x)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'
const pairName = s=>String(s||'BTCUSDT').replace(/USDT$/,' / USDT')
const marketPrice = x=>Number(x).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:8})
function watchlist(){
  const rows=[...(data.last.markets||[])].sort((a,b)=>(a.rank||99)-(b.rank||99))
  const fresh=data.fresh && rows.length && Date.now()/1000-Date.parse(data.last.scan_closed)/1000<90
  const candidate=fresh && data.last.selected
  const result=candidate?pairName(candidate)+' shortlisted':fresh?'No qualifying pair':'Waiting for a fresh scan'
  const held=session?.status==='running' && session.entry?.symbol
  const label=held?'Tracking '+pairName(held)+' until exit':result
  const info=rows.map(m=>[
    '<b>'+esc(pairName(m.symbol))+'</b>',m.close?marketPrice(m.close):'—',esc(title(m.regime)),esc(title(m.signal)),
    m.spread_bps!=null?m.spread_bps.toFixed(2):'—',m.score!=null?m.score.toFixed(2):'—',
    !fresh?'Stale':m.rank===1?'<span class="pill">Top signal</span>':m.rank?'Rank '+Number(m.rank):esc(m.reason)
  ])
  return card('<div class="row"><h3>Market scanner</h3><span class="pill">'+esc(label)+'</span></div>'+
    '<p class="compact">'+(rows.length?esc(time(data.last.scan_closed))+' · '+rows.filter(m=>!m.warning).length+' of '+data.watchlist.length+' pairs checked':'No complete scan available.')+
    (held?' · '+esc(result):'')+'</p>'+
    (rows.length?tbl(['Pair','Close','Regime','Signal','Spread (bp)','Score (bp)','Decision'],info):'')+
    '<details><summary>How the scanner chooses</summary><p class="compact">A breakout or rebound must fit the shared budget and pass spread, size and liquidity checks. The score is the move past the trigger minus estimated round-trip costs. One basis point (bp) is 0.01%. This ranks setups without predicting profit. Only the top pair can enter the paper test, after another quote check. No real orders.</p></details>','watch')
}

const tabs = ['Live test','Overview','AI team','Research','Journal','Coordinator','Safety']
let tab=tabs[0], data, session, historyRows, chat=[], interval=1, journalPage=0, ledgerOpen=false, timer
for(const brand of document.querySelectorAll('.brand')) brand.append($('logo').content.cloneNode(true))
function notice(text) {
  clearTimeout(timer); $('toast').textContent=text; $('toast').hidden=false
  timer=setTimeout(()=>$('toast').hidden=true,6000)
}
function graph(){
  const points=data.points.filter(p=>p[0]>=data.now-3600)
  if(points.length<2) return '<p>Waiting for two recent closed minutes.</p>'
  const first=points[0][0], end=points.at(-1)[0], vals=points.map(p=>p[1])
  const low=Math.min(...vals),high=Math.max(...vals)
  const xy=points.map(([t,p])=>[(t-first)/(end-first)*494+3,high===low?78:144-131*(p-low)/(high-low)])
  const id='area'
  const segments=[]
  points.forEach(([t],i)=>{
    if(i===0 || t-points[i-1][0]!==60) segments.push([])
    segments.at(-1).push(xy[i])
  })
  const path=segments.map(seg=>{
    const d='M'+seg.join(' L')
    return '<path d="'+d+' L'+seg.at(-1)[0]+' 156 L'+seg[0][0]+' 156 Z" fill="url(#'+id+')"/><path d="'+d+'" stroke="#76f3d3" stroke-linejoin="round" stroke-width="2.3" fill="none"/>'
  }).join('')
  return '<svg class="graph" viewBox="0 0 500 160" role="img" aria-label="Observed one-minute closes from '+marketPrice(low)+' to '+marketPrice(high)+' USDT"><defs><linearGradient id="'+id+'" x1="0%" y1="0%" x2="0%" y2="100%"><stop stop-color="#52d8b6" stop-opacity=".26"/><stop offset="100%" stop-color="#52d8b6" stop-opacity=".01"/></linearGradient></defs>'+
    [12,49,86,123,156].map(y=>'<path d="M0 '+y+'h500" stroke="#42646b" stroke-dasharray="3 6" opacity=".6"/>').join('')+
    path+'<circle cx="497" cy="'+xy.at(-1)[1]+'" r="5" fill="#76f3d3"/></svg><div class="row"><small>'+hm(first)+' UTC</small><small>'+points.length+' closed minutes</small><small>'+hm(end)+' UTC</small></div>'
}
function quote(){
  return data.fresh?marketPrice(data.last.close)+' USDT':'Feed unavailable'
}
function current(){return data.fresh ? title(data.last.regime) : 'Unknown'}
function countPass(){return data.exam.length?data.exam.filter(p=>p.passed).length+' / '+data.exam.length+' years':'Unavailable'}
function stats(){
  return '<div class="stats">'+[
    ['Research balance',data.incident?'Unknown':price(data.capital)+' USDT','Local reference only'],
    ['Local trading P&L',data.incident?'Unknown':'0.00 USDT','Day · week · month'],
    ['Open bot trades',data.incident?'Unknown':'0','No order route'],
    ['Backtest passes',countPass(),'Original one-minute test']
  ].map(([a,b,c])=>card('<small>'+a+'</small><div class="big">'+b+'</div><small>'+c+'</small>')).join('')+'</div>'
}
function header(name,detail=''){return '<div class="top"><h2>'+esc(name)+'</h2><small>'+esc(detail)+'</small></div>'}
function overview(){
  const signal=data.fresh?title(data.last.signal):'Wait'
  return header('Market overview',data.fresh?'Updated '+time(data.last.closed):'Latest reading missing or stale')+
    '<div class="grid overview">'+card('<div class="row"><b>'+esc(pairName(data.last.symbol))+'</b><span class="kicker">'+esc(current())+'</span></div><div class="big">'+quote()+'</div><small>Binance Spot &nbsp; · &nbsp; One-minute closes</small>'+graph(),'dark')+
    card('<div class="kicker">Coordinator</div><div class="big">'+esc(signal)+'</div><p>'+(data.incident?'An unresolved incident needs reconciliation.':!data.fresh?'There is no reliable current price. Monitoring will retry automatically.':signal==='Wait'?'No pair qualified on the last scan. The chart shows a reference market.':'The strategy flagged an idea. Shield blocked it.')+'</p><div class="explain">Orders are locked. USDT cash has zero drawdown. A smaller decline is impossible.</div>'+button('Safety','See safety limits →')+'<div class="line"></div>'+button('Coordinator','Ask the coordinator →'))+'</div>'+
    watchlist()+stats()+'<div class="grid">'+card('<div class="row"><h3>Last 24 hours</h3>'+button('Journal','View journal →')+'</div><p class="compact">Coverage starts when the observer is running.</p>'+row('Recorded checks',data.checks)+row('Signals blocked',data.signals)+row('Feed warnings',data.warnings))+
    card('<div class="row"><h3>Research desk</h3>'+button('Research','See tests →')+'</div><p class="compact">All results are historical estimates.</p>'+row('Nightly AI review',data.schedule.review_time+' IST')+row('Daily summary',data.schedule.daily_message_time+' IST')+row('Benchmark','USDT cash'))+'</div>'
}
function agents(){
  const roles=[['Scout','Classifies each market',data.watchlist.length+' pairs'],['Strategist','Ranks eligible setups',data.fresh&&data.last.selected?pairName(data.last.selected):'Wait'],['Lab','Tests historical performance',countPass()],['Shield','Checks risk and consent','Blocked'],['Pilot','Checks the broker boundary','No orders'],['Journal','Records decisions',data.checks+' checks']]
  return header('AI team','Last review completed '+time(data.review.finished_utc))+
    '<p>Fixed rules run every minute. Six independent Codex reviews run at 02:00 India time. Only the coordinator reports to you.</p><div class="grid">'+
    roles.map(([n,job,value])=>card('<div class="row"><h3>'+n+'</h3><span class="pill">'+esc(value)+'</span></div><p>'+job+'</p>'+row('Last AI review',data.review.roles?.[n.toLowerCase()]||'Unverified'))).join('')+'</div>'+
    card('<h3>Night review</h3><div class="note">'+esc(data.notes||'No review available.')+'</div>')
}
let studyPair, studyPeriod
const periodKey=r=>r.year+'-'+r.months
function periodName(r){
  if(r.months===12)return String(r.year)
  const month=new Date(Date.UTC(r.year,r.months-1,1)).toLocaleString('en-US',{month:'short',timeZone:'UTC'})
  return (r.months===1?'Jan':'Jan–'+month)+' '+r.year
}
function selector(id,label,choices,value){
  const options=choices.map(([key,name])=>'<option value="'+esc(key)+'"'+(key===value?' selected':'')+'>'+esc(name)+'</option>')
  return '<label>'+label+'<select id="'+id+'">'+options.join('')+'</select></label>'
}
function research(){
  const pairs=data.watchlist, studies=data.studies||{}
  if(!pairs.includes(studyPair))studyPair=pairs[0]
  const rowsFor=symbol=>studies[symbol]?.results||[]
  const all=pairs.flatMap(rowsFor).sort((a,b)=>b.year-a.year||b.months-a.months)
  const periods=new Map(all.map(r=>[periodKey(r),periodName(r)]))
  if(!periods.has(studyPeriod))studyPeriod=periods.keys().next().value
  const study=studies[studyPair], name=esc(pairName(studyPair))
  const current=pairs.map(sym=>rowsFor(sym).find(r=>periodKey(r)===studyPeriod && r.interval===interval))
  const peak=Math.max(1,...current.map(r=>Math.abs(r?.net||0)))
  const controls='<div class="study-controls">'+
    selector('study-pair','Pair history',pairs.map(s=>[s,pairName(s)]),studyPair)+
    selector('study-period','Comparison period · UTC',periods.size?[...periods]:[['','Unavailable']],studyPeriod)+
    '<div><span>Entry interval</span><div class="toolbar">'+[1,15,60].map(m=>button('interval'+m,m+' min',m===interval?'active':'')).join('')+'</div></div></div>'
  const compare=pairs.map((sym,i)=>{
    const r=current[i]
    const label='<button class="pair-link" data-action="pair-'+esc(sym)+'" aria-pressed="'+(sym===studyPair)+'">'+esc(pairName(sym))+'</button>'
    if(!r)return [label,'Unavailable','—','—','—','—','—']
    const bar='<span class="net-bar" aria-hidden="true"><i class="'+(r.net<0?'down':'up')+'" style="width:'+50*Math.abs(r.net)/peak+'%"></i></span>'
    return [label,'<div class="study-net">'+pct(r.net)+bar+'</div>',r.dd.toFixed(2)+'%',r.trades,r.losses,
      r.shutdown?'Yes':'No',r.exposed_gaps?'<span class="negative">Uncertain</span>':'Blocked']
  })
  const overview=card(controls+tbl(['Pair','Net return','Max decline','Trades','Losing trades','Shutdown','Result'],compare)+
    '<p class="compact">Each test starts with '+esc(data.capital)+' USDT. Returns include estimated fees and slippage. Max decline measures the largest loss from a previous high.</p>'+
    '<small>Unavailable means the pair lacks a matching test and training period. Uncertain means prices were missing while a simulated position was open. All orders remain locked.</small>','study')
  const rows=rowsFor(studyPair).filter(r=>r.interval===interval).reverse()
  const history=rows.map(r=>{
    const same=rowsFor(studyPair).filter(x=>periodKey(x)===periodKey(r))
    return [periodName(r),...same.map(x=>'<span class="'+(x.interval===interval?'chosen':'')+'">'+pct(x.net)+(x.exposed_gaps?' *':'')+'</span>'),
      r.stop+'%',r.dd.toFixed(2)+'%',r.losses+' / '+r.trades,r.shutdown?'Yes':'No']
  })
  const detail=card('<div class="row"><h3>'+name+' · Annual results</h3><small>'+(study?'Calculated '+esc(time(study.created)):'Study unavailable')+'</small></div>'+
    (history.length?'<p class="compact">Compare net returns across entry intervals. Stop, decline, losing trades and shutdown reflect the selected '+interval+' min interval.</p>'+
    tbl(['Period (UTC)','1 min','15 min','60 min','Stop','Max decline','Losses / trades','Shutdown'],history)+
    '<p class="compact">* A gap in prices makes this estimate uncertain. Partial years show only the months tested.</p>'+
    '<details><summary>Data and assumptions</summary><p class="compact">Binance Spot one-minute candles. Each pair uses its own preceding full year to choose a stop. Exits use one-minute candles for all intervals. Costs per side are estimated at 0.10% fees and 0.05% slippage. The assumed quantity step is '+esc(Number(study.step))+' '+esc(studyPair.slice(0,-4))+' with a 5 USDT minimum. Historical limits may differ from the snapshot taken '+esc(time(study.filtersAt))+'.</p>'+
    '<p class="compact">These are separate estimates, not a combined portfolio. Earlier Bitcoin results informed this comparison. USDT cash has zero drawdown, so no study can meet the requirement for a smaller decline.</p></details>'+
    (studyPair==='BTCUSDT'?button('trades','View original BTC/USDT simulated trades →'):''):
    '<p>Historical results are unavailable for this pair.</p>'),'study')
  return header('Historical research','Binance Spot · Independent estimates')+overview+detail
}
function logbook(){
  const rows=ledgerOpen?historyRows:data.log
  const page=rows?.slice(journalPage*20,journalPage*20+20)||[]
  return header('Journal','All times UTC')+card('<div class="toolbar">'+button('events','Latest checks',!ledgerOpen?'active':'')+button('trades','Original simulations',ledgerOpen?'active':'')+'</div>'+
    (ledgerOpen?'<p>Estimates from the original one-minute backtest. No exchange fills.</p>':'<p>The latest 100 checks from the last 24 hours. All bot orders are disabled.</p>')+
    (!rows?'<p>Loading local journal…</p>':!page.length?'<p>No local records available.</p>':ledgerOpen?
    tbl(['Entry UTC','Rule','Exit UTC','Reason','Est. net USDT'],page.map(t=>[esc(t.entry_utc.slice(0,16).replace('T',' ')),esc(title(t.playbook)),esc(t.exit_minute_utc.slice(0,16).replace('T',' ')),esc(t.exit_reason),Number(t.net_usdt_estimate).toFixed(4)])):
    tbl(['Minute ending','Reference','Close USDT','Regime','Signal','Shield'],page.map(x=>[esc(time(x.closed||x.observed)),esc(pairName(x.symbol)),x.close?marketPrice(x.close):'—',esc(title(x.regime)),esc(title(x.signal)),esc(x.warning||'Blocked')])))+
    '<div class="row"><small>'+(rows?.length||0)+' records</small><div class="toolbar">'+(journalPage?button('prev','Previous',''):'')+((journalPage+1)*20<rows?.length?button('next','Next',''):'')+'</div></div>')+
    '<div class="line"></div>'+card('<h3>Daily message</h3><div class="note">'+esc(data.daily||'No daily message recorded.')+'</div>')
}
function answer(question){
  const q=question.toLowerCase()
  if(/pair|opportun|scan|best/.test(q))return 'Watching '+data.watchlist.join(', ')+'. '+(data.fresh && data.last.selected?'Top research signal — '+pairName(data.last.selected):'No fresh qualifying signal.')+' Latest scan — '+time(data.last.scan_closed)+'. A score is not a forecast.'
  if(/paper|forward|hour|simulation/.test(q))return session?.start?'One-hour research session — '+session.status+'. '+session.checks+' new minutes, '+session.signals+' signals, '+session.marks+' hypothetical entries. Estimated net change — '+netText(session)+'. No exchange orders.':'Use Live test to start a one-hour virtual experiment. No account or password needed.'
  if(/buy|sell|go live|unlock|place|transfer|withdraw|approve|cancel|close my|enable/.test(q))return 'I cannot place or change orders, modify rules or move funds. Research only remains in force.'
  if(/profit|income|balance|p&l|earn/.test(q))return (data.incident?'Local results need reconciliation.':'Local trading profit is 0 USDT because this bot has sent no orders.')+' Exchange profit is unknown. The 7–14% daily target is an aspiration. There is no guaranteed return.'
  if(/test|result|strateg/.test(q))return 'The original one-minute strategy passed '+countPass()+'. See Research for slower alternatives. Their results are estimates. No strategy was applied.'
  if(/risk|limit|block|lock|safe|trade/.test(q))return 'Trading is locked. Cash has zero drawdown, so a smaller decline is impossible. The original tests also hit the shutdown every year. At 20 USDT the planned risk is 0.20 per trade, 0.60 per day and 3 USDT from the initial peak.'
  if(/market|regime|price|bitcoin|btc|now/.test(q))return 'Binance Spot '+pairName(data.last.symbol)+' · '+time(data.last.closed)+'\n'+quote()+' · '+current()+'. '+(data.fresh?'Latest signal — '+data.last.signal:'Waiting for fresh data.')
  if(/summary|report|today|status/.test(q))return data.brief
  return 'I can explain the current market, account limits, blocked orders, test results or today’s summary. For new research, use your Codex project conversation.'
}
function conversation(){
  return '<div class="chat">'+header('Coordinator','Local answers · No messages sent externally')+card('<h3>Ask about your observer</h3><p class="compact">This local assistant uses your journal and fixed rules. It cannot approve actions. Keep keys and passwords out of chat.</p>'+
    '<div class="toolbar">'+['Market now','Why blocked?','Test results','Today’s summary'].map(q=>button('ask'+q,q,'')).join('')+'</div>'+
    chat.map((x,i)=>'<div class="message '+(i%2?'':'me')+'">'+esc(x)+'</div>').join('')+
    '<form id="chat" class="chatline"><input id="ask" placeholder="Ask about risk, market or results" required maxlength="350" autocomplete="off"><button class="primary">Ask</button></form>')+'</div>'
}
function safety(){
  const r=data.risk
  return header('Safety & connections','Research only')+'<div class="grid">'+card('<h3>Shield limits</h3><p>No orders can be sent from this build.</p>'+
    row('Maximum planned loss per trade',r.risk_per_trade_percent+'%')+row('Daily stop',r.stop_for_day_percent+'%')+row('Peak loss shutdown',r.shutdown_drawdown_percent+'%')+row('Kill switch',r.kill_switch?'On':'Review required')+
    '<div class="explain">The emergency lock adds a separate, persistent stop. It never closes positions. Market observation continues.</div>'+(data.stopped?'<b>Emergency lock recorded</b>':button('stop','Record emergency stop','danger')))+
    card('<h3>Binance public market data</h3><p>Live BTC/USDT prices are public. This app never needs a password, API key or deposit. Signing in at Binance only signs you into their website.</p>'+row('Account linked','No')+row('Order access','Disabled')+button('portal','Open Binance login in browser ↗'))+'</div>'+
    card('<h3>Daily updates</h3><p>Read your daily summary in Journal. The observer needs this computer to stay powered on and connected. Telegram is optional.</p>'+button('telegram','Set up private Telegram delivery →'))
}
function render(){
  if($('workspace').hidden)return
  const expanded=document.querySelector('.watch details')?.open
  $('nav').innerHTML=tabs.map(t=>button(t,t,t===tab?'active':'')).join('')
  $('content').innerHTML=data?[liveTest,overview,agents,research,logbook,conversation,safety][tabs.indexOf(tab)]():'<p>Reading your local journal…</p>'
  if(expanded && document.querySelector('.watch details'))document.querySelector('.watch details').open=true
}
function goto(name){
  tab=name;render();window.scrollTo(0,0)
}
function ask(value){
  if(!value.trim())return
  chat.push(value,answer(value));chat=chat.slice(-16);render();$('ask').focus();window.scrollTo(0,document.body.scrollHeight)
}
function receive(name,result){
  if(name==='ready'){
    $('workspace').hidden=false;send('session');send('refresh')
  }else if(name==='snapshot'){
    if(!result.last){notice('No journal available. Trading locked.');return}
    const sameStudy=tab==='Research' && data && JSON.stringify(data.studies)===JSON.stringify(result.studies)
    data=result
    if(sameStudy)return
    if(tab!=='Coordinator'||!$('ask'))render()
  }else if(name==='session'){
    session=result
    if(tab==='Live test')render()
  }else if(name==='ledger'){historyRows=Array.isArray(result)?result:[];render()}
  else if(name==='notice')notice(result)
}
document.addEventListener('change',event=>{
  if(event.target.id==='study-pair')studyPair=event.target.value
  else if(event.target.id==='study-period')studyPeriod=event.target.value
  else return
  render()
  $(event.target.id).focus({preventScroll:true})
})
document.addEventListener('submit',event=>{
  event.preventDefault()
  if(event.target.id==='chat'){ask($('ask').value);return}
})
document.addEventListener('click',event=>{
  const action=event.target.closest('[data-action]')?.dataset.action
  if(!action)return
  if(tabs.includes(action))return goto(action)
  if(action==='start-hour'||action==='end-hour'){
    event.target.disabled=true;send(action,{start:session?.start})
    setTimeout(()=>send('session'),1100);return
  }
  if(action.startsWith('pair-')){studyPair=action.slice(5);render();return}
  if(action.startsWith('interval')){interval=Number(action.slice(8));render();return}
  if(action.startsWith('ask'))return ask(action.slice(3))
  if(action==='events'||action==='trades'){
    ledgerOpen=action==='trades';journalPage=0
    if(ledgerOpen&&!historyRows)send('ledger')
    return goto('Journal')
  }
  if(action==='next'||action==='prev'){journalPage+=action==='next'?1:-1;return goto('Journal')}
  if(['portal','stop','telegram'].includes(action))send(action)
})
send('ready')
setInterval(()=>send('refresh'),15000)
