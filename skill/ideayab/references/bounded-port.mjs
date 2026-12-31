// Trusted integration boundary. The embedding host must atomically enforce caps
// on the complete action (including redirects, subrequests and delayed traffic).
// A DOM size estimate, Promise.race or a post-hoc report is insufficient.
export function bindPort(engine, host, proof) {
  let consumed=false, fence, cmd
  const check = ok => {if(!ok) throw Error('HOLD: bounded host unavailable')}
  check(typeof engine?.spend==='function' && typeof host?.inspect==='function' &&
        typeof host?.dispatchAndSeal==='function' && /^[0-9a-f]{64}$/.test(proof))
  async function ready(c){
    const a=await host.inspect(c.session)
    return c.proof===proof && a?.proof===proof && a.host===c.host && a.session===c.session &&
      a.probe===c.probe && a.hardDeadline===true && a.hardBytes===true &&
      a.hardRequests===true && a.stopped===false && a.tlsVerified===true &&
      c.budget.wire_requests===1 && Date.now()<Date.parse(c.deadline)
  }
  return Object.freeze({ready,async spendOnce(g){
    check(!consumed)
    consumed=true
    cmd=structuredClone(g.single_action)
    check(await ready(cmd))
    const r=await engine.spend(g)
    check(r.command===cmd.command_sha256)
    fence=r.fence
    return r
  },async dispatchBounded(tab,act,budget,key){
    check(consumed && key && key===fence && tab.id===cmd.session && act.command===cmd.command_sha256 &&
      act.url===cmd.url && act.kind===cmd.action && act.deadline===cmd.deadline &&
      act.tab===cmd.session && act.index===cmd.control?.index && act.label===cmd.control?.label &&
      JSON.stringify(budget)===JSON.stringify(cmd.budget))
    fence=null
    check(await ready(cmd))
    check(tab.id===cmd.session && Date.now()<Date.parse(cmd.deadline))
    return host.dispatchAndSeal(tab,act,budget,key,structuredClone(cmd))
  }})
}
