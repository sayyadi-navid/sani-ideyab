// Contract for a trusted host. No hidden transport, dynamic imports from input or browser SDK.
import {readVisible} from './visible-dom.mjs'
const ensure = v => { if (!v) throw Error('HOLD: invalid, late or uncertain handoff') }
const bytes = v => new TextEncoder().encode(JSON.stringify(v))
const sha = async v => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes(v))))
  .map(x=>x.toString(16).padStart(2,'0')).join('')
const used = new Set()
const utc = () => new Date().toISOString().replace(/\.000Z$/, '+00:00').replace(/Z$/, '000+00:00')
function proof(c) {
  return Object.fromEntries(['command_sha256','session','url','control','previous','role','version','host'].map(k=>[k,c[k]]))
}
function fresh(tab,c) {
  ensure(c.schema==='host-evidence-handoff/2' && tab.id===c.session &&
    ['open','more','expand'].includes(c.action) && ['bazaar','myket'].includes(c.source) &&
    c.budget.calls===1 && c.budget.retry===0 && !used.has(c.attempt) &&
    Date.parse(c.started)<=Date.now() && Date.now()<Date.parse(c.deadline))
}
const normalize = s => s.replace(/^نسخه /,'').replace(/[۰-۹]/g,x=>String('۰۱۲۳۴۵۶۷۸۹'.indexOf(x)))
async function prior(tab,c,last) {
  fresh(tab,c)
  const url=await tab.url()
  if(c.action==='open') {ensure(url==='about:blank' && c.control===null);return}
  const v=await readVisible(tab,c.source)
  const [a,hash]=last.observation
  ensure(hash===c.previous && hash===await sha(a) && url===c.url && a[0]===url &&
    a[1]===c.session && normalize(v[1])===c.version && !v[6] &&
    a[8]===await sha(v[5]) && a[7]===v[5].length &&
    JSON.stringify(a.slice(2,7))===JSON.stringify(v.slice(0,5)))
  const matches=v[4].filter(b=>b[3]===c.control.index)
  ensure(matches.length===1 && matches.every(b=>b[0]==='BUTTON' && b[1]===c.control.label &&
    (!b[2] || b[2]===b[1]) && !b[4]))
}
export async function preflight(tab,c,last,port){
  await prior(tab,c,last)
  ensure(await port.ready(structuredClone(c))===true)
  fresh(tab,c)
  return {witness:proof(c),at:utc(),ready:true,restricted:false,single_use:true}
}
// spendOnce must durably consume the exact engine-issued slot across process restarts.
// dispatchBounded must check identity, remaining bounds, deadline and source stop at the actual UI boundary.
export async function transfer(tab,grant,last,port) {
  const c=structuredClone(grant.single_action)
  const slot=grant.slot
  const action=Object.freeze({kind:c.action,url:c.url,tab:c.session,label:c.control?.label,index:c.control?.index,
    command:c.command_sha256,deadline:c.deadline})
  ensure(typeof slot==='string' && /^[0-9a-f]{64}$/.test(slot))
  await prior(tab,c,last)
  const bounded=c.budget.wire_requests===1
  ensure(bounded && typeof port.dispatchBounded==='function' && await port.ready(structuredClone(c))===true)
  const fence=await port.spendOnce(structuredClone(grant))
  ensure(fence?.command===c.command_sha256 && /^[0-9a-f]{64}$/.test(fence.fence))
  await prior(tab,c,last)
  ensure(await port.ready(structuredClone(c))===true)
  fresh(tab,c)
  used.add(c.attempt)
  const dispatch=utc()
  ensure(Date.parse(dispatch)>=Date.parse(grant.claimed) && Date.parse(dispatch)<Date.parse(c.deadline))
  ensure(Date.parse(fence.spent_at)<=Date.parse(dispatch) && Date.parse(dispatch)-Date.parse(grant.claimed)<=15000)
  const clock=performance.now()
  const meter=await port.dispatchBounded(tab,action,structuredClone(c.budget),fence.fence)
  ensure(meter?.enforced===true && meter.fence===fence.fence && meter.requests===1 &&
      Number.isSafeInteger(meter.wire_bytes) && meter.wire_bytes>0 && meter.wire_bytes<=c.budget.bytes &&
      Number.isSafeInteger(meter.elapsed_ms) && meter.elapsed_ms>0 &&
      meter.elapsed_ms<=1000*Math.min(c.budget.seconds,c.budget.wall_seconds) &&
      Date.parse(dispatch)+meter.elapsed_ms<=Date.parse(c.deadline) && Date.now()<Date.parse(c.deadline))
  const reads=[]
  let snapshot
  for(let i=0;i<2;i++){
    ensure(tab.id===c.session && await tab.url()===c.url && await port.ready(structuredClone(c))===true)
    const v=await readVisible(tab,c.source)
    ensure(!v[6] && v[5].length<=c.budget.records && normalize(v[1])===c.version &&
      tab.id===c.session && await tab.url()===c.url && Date.now()<Date.parse(c.deadline))
    const at=utc()
    const head=[c.url,c.session,...v.slice(0,5),v[5].length,await sha(v[5]),v[6],v[7],at,c.permit]
    reads.push({at,digest:await sha(head.slice(0,11))})
    snapshot={observation:[head,await sha(head)],snapshot:v[5],dispatch_at:dispatch}
  }
  ensure(reads[0].digest===reads[1].digest && Date.parse(reads[0].at)<Date.parse(reads[1].at))
  ensure(performance.now()-clock<=1000*Math.min(c.budget.seconds,c.budget.wall_seconds))
  const body={slot,meter,handoff:{witness:proof(c),dispatch,reads,status:'ok'},snapshot}
  ensure(bytes(body).byteLength<=c.budget.bytes && Date.now()<Date.parse(c.deadline))
  return body
}
