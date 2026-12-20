function countdown(s){
  if(!s?.start)return '60:00'
  const remaining=Math.max(0,Math.ceil(s.end-(s.status==='running'?Date.now()/1000:s.updated)))
  return [Math.floor(remaining/60),remaining%60].map(n=>String(n).padStart(2,'0')).join(':')
}
function stale(s){
  return s?.status==='running' && Date.now()/1000-s.updated>20
}
function netText(s){
  if(!s?.start || (s.entry&&(s.halt||s.warning||stale(s)||s.updated-s.book.received>20)))return 'Unknown'
  return (s.net>0?'+':'')+s.net.toFixed(5)+' USDT'
}
function liveGraph(s){
  const pts=s?.points||[]
  if(pts.length<2)return '<div class="waitchart">'+(s?.status==='running'?'Collecting new bid prices…':'The chart starts with your test.')+'</div>'
  const lo=Math.min(...pts.map(x=>x[1])),hi=Math.max(...pts.map(x=>x[1]))
  const first=pts[0][0],last=pts.at(-1)[0]
  const xy=pts.map(([t,p])=>[5+490*(t-first)/Math.max(last-first,30),hi===lo?65:114-(p-lo)/(hi-lo)*99])
  const path=xy.map(([x,y],i)=>((i&&pts[i][0]-pts[i-1][0]<12)?'L':'M')+x+' '+y).join(' ')
  return '<svg class="graph" viewBox="0 0 500 124" role="img" aria-label="Observed bids in this session">'+[15,48,81,114].map(y=>'<path d="M5 '+y+'H495" stroke="#42646b" stroke-dasharray="3 6"/>').join('')+
    '<path d="'+path+'" stroke="#76f3d3" stroke-width="2" stroke-linejoin="round" fill="none"/><circle cx="'+xy.at(-1)[0]+'" cy="'+xy.at(-1)[1]+'" r="4.5" fill="#76f3d3"/></svg>'+
    '<div class="row"><small>'+hm(first)+' UTC</small><small>Pair bids · '+marketPrice(lo)+' – '+marketPrice(hi)+'</small><small>'+hm(last)+' UTC</small></div>'
}
function sessionDetail(x){
  if(x.signal)return title(x.regime)+' · '+title(x.signal)
  if(x.ask)return 'Ask '+marketPrice(x.ask)
  if(x.bid)return 'Bid '+marketPrice(x.bid)+' · '+x.estimated_net.toFixed(5)+' USDT'
  return [x.stage,x.cause,x.feed,x.retry?'Retry '+x.retry:null,
    x.retry_seconds!=null?'Retry in '+x.retry_seconds+' s':null,
    x.remaining_ms!=null?x.remaining_ms+' ms left':null,x.outcome].filter(Boolean).join(' · ')||'—'
}
function liveTest(){
  const s=session,ready=s===null,active=s?.status==='running',finished=s?.start&&!active
  const quote=s?.book,old=stale(s)||s?.warning
  const stamp=quote?time(new Date(quote.received*1000).toISOString()):'No session quote yet'
  const state=active?(old?'Feed interrupted':'Running'):finished?title(s.status):ready?'Ready':'Checking session'
  const heading=header('Live paper test','Binance Spot · Public feed · No account linked')
  const controls=active?button('end-hour','End test early','danger full'):ready||finished?
    (data.stopped?'<div class="explain">Emergency lock is active.</div>':button('start-hour',finished?'Start another hour':'Start one-hour test →','primary full')):''
  const detail=s?.start?row('Started',time(new Date(s.start*1000).toISOString()))+row(active?'Scheduled end':'Ended',time(new Date((active?s.end:s.updated)*1000).toISOString())):
    '<p>Test one shared virtual balance against new quotes for all monitored pairs. No login, key or deposit required.</p>'
  const signal=s?.checks?title(s.regime)+' · '+title(s.signal):'Waiting for first new close'
  const latest=old?'Last known quote':finished?'Last test quote':s?.entry?'Open scenario':s?.selected?'Top signal':'Reference only'
  const top='<div class="grid overview">'+
    card('<div class="row"><b>'+esc(quote?pairName(s.symbol):'Binance Spot')+'</b><span class="kicker">'+esc(quote?latest:'Public market')+'</span></div>'+
    '<div class="bidask"><div><small>Best bid</small><div class="big">'+(quote?marketPrice(quote.bid):'—')+'</div></div><div><small>Best ask</small><div class="big">'+(quote?marketPrice(quote.ask):'—')+'</div></div></div><small>'+stamp+' · USDT</small>'+liveGraph(s),'dark')+
    card('<div class="row"><b>Time remaining</b><span class="pill">'+esc(state)+'</span></div><div id="tick">'+countdown(s)+'</div><div class="compact">'+detail+'</div>'+
    (s?.halt||old?'<div class="explain">'+esc(s.halt||s.warning||'No fresh update. Verify the observer is running.')+'</div>':'')+
    '<div class="controls">'+controls+'</div>')+'</div>'
  const metrics='<div class="stats">'+[
    ['Starting balance',price(data.capital),'Virtual USDT'],
    ['Estimated P&L',s?.start?netText(s).replace(' USDT',''):'—','USDT after costs'],
    ['New signals',s?.signals??'—',(s?.checks||0)+' closed minutes'],
    ['Hypothetical entries',s?.marks??'—',(s?.completed||0)+' completed']
  ].map(([a,b,c])=>card('<small>'+esc(a)+'</small><div class="big">'+esc(b)+'</div><small>'+esc(c)+'</small>')).join('')+'</div>'
  const info='<div class="grid">'+card('<h3>Coordinator</h3><p>'+esc(signal)+'</p>'+
    (s?.transport?row('Last quote source',s.transport==='REST'?'REST backup':'WebSocket'):'')+
    (s?.feed_counts?row('WebSocket / REST samples',s.feed_counts.WebSocket+' / '+s.feed_counts.REST):'')+
    row('Order-book samples',s?.seen??0)+row('Feed warnings',s?.warnings??0)+row('Open scenario',s?.entry?pairName(s.entry.symbol):'None')+
    (s?.entry?row('Stop / target',marketPrice(s.entry.stop)+' / '+marketPrice(s.entry.target)):'')+
    row('Peak decline',s?.start?(100*s.drawdown).toFixed(3)+'%':'—'))+
    card('<h3>Research only</h3><p>Shield blocks all orders. The test estimates what a signal might have earned or lost. No signal means no hypothetical entry.</p>'+
    '<small>Uses new quotes and the monitor’s rolling hour of one-minute candles. Estimated costs per side are 0.10% fees and 0.05% slippage. Quotes are sampled about every five seconds.</small><div class="line"></div><small>Binance login opens the official website separately. Your password and account stay there.</small>')+'</div>'
  return heading+watchlist()+top+metrics+info+(s?.events?.length?card('<h3>Session journal</h3><p>Times in UTC. All outcomes are estimates.</p>'+tbl(['Time','Pair','Event','Detail'],s.events.map(x=>[esc(time(x.at)),esc(x.symbol?pairName(x.symbol):'—'),esc(x.reason),esc(sessionDetail(x))]))):'')
}
setInterval(()=>{
  if($('tick'))$('tick').textContent=countdown(session)
},1000)
setInterval(()=>{if(tab==='Live test'||session?.status==='running')send('session')},3000)
