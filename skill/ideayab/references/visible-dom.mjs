// Sani 1.11.11. Trusted visible DOM host transcription.
// One prior market-host-next reservation is mandatory. This module never opens a
// browser, switches tabs, infers a URL, logs in, calls a service or clicks.
// The operator performs ONE permitted action and checks the live UI for a
// restriction or error before exporting. Reuse the same tab and previous array.
const check=(ok,msg)=>{if(!ok) throw Error(msg)}
const sha=async a=>Array.from(new Uint8Array(await crypto.subtle.digest(
  'SHA-256',new TextEncoder().encode(JSON.stringify(a))))).map(x=>x.toString(16).padStart(2,'0')).join('')

export async function readVisible(tab,store){
  return await tab.playwright.evaluate(market=>{
    const bz=market==='bazaar', main=document.querySelector('main')
    const sel=bz?'section#reviews[aria-labelledby="app-reviews-heading"]':'.user-review-wrapper'
    if(!main||!['myket','bazaar'].includes(market)||document.querySelectorAll('main').length!==1||
       main.querySelectorAll(sel).length!==1||main.querySelectorAll('h1').length!==1||
       /captcha|verify you are human|too many requests|access denied|من ربات نیستم/i.test(document.body.innerText))throw Error('stop: invalid or restricted page')
    const g=main.querySelector(sel)
    const reviewObject=e=>bz||!e.closest('.review-summary-wrapper')
    const arts=Array.from(g.querySelectorAll(bz?'article':'.comment-wrapper>.comment-box')).filter(reviewObject)
    const visible=x=>!!(x.clientHeight&&x.clientWidth)
    const rows=arts.map(a=>{
      const p=a.querySelector(':scope>p')
      if(!p||!visible(p)||a.querySelectorAll(':scope>p').length!==1||
         bz&&(!a.className.endsWith('__review')||!a.parentElement.className.endsWith('__reviewList'))||
         a.closest('aside,footer,template,nav,[hidden],[aria-hidden=true]')||
         a.querySelector('iframe,script,aside,a,p button,p summary')||
         a.querySelector('[data-package],[data-app-id],[data-product],[data-advertiser],[data-promotion],[data-review-for],[data-store]')||
         p.innerText.trim()!==p.textContent.trim())throw Error('unattested article')
      for(let n=a;n&&n!==main;n=n.parentElement){
        if(n.getAttribute('aria-busy')==='true'||n.matches('[data-package],[data-review-for],[data-promotion],[data-advertiser],[data-app-id],[data-product],[data-store]'))throw Error('unresolved article ancestry')
      }
      const m=a.querySelector(':scope>div[class$="__reviewMetadata"]')
      const rating=m?.querySelector('[role="img"],.rhyme-star-rating[aria-label]')?.getAttribute('aria-label')?.trim()
        .replace(/[۰-۹]/g,c=>'۰۱۲۳۴۵۶۷۸۹'.indexOf(c))
      const star=bz?Number(rating?.match(/(?:^|\s)([1-5])\s+(?:of|از)\s+5(?:\s+ستاره)?$/)?.[1]):
                    a.querySelector('.rating-stars')?.innerText.match(/★/g)?.length
      const date=bz?m?.querySelector(':scope>span:not(.rhyme-star-rating):not([role="img"])')?.innerText:a.querySelector('.date')?.innerText
      const clipped=p.scrollHeight>p.clientHeight+1||p.scrollWidth>p.clientWidth+1||p.getAttribute('data-truncated')==='true'||
                    /(?:^|\s)(?:excerpt|truncated|preview|short-text)(?:\s|$)/.test(p.className)
      return [p.innerText.trim(),star||null,date||null,a.getAttribute('data-app-version'),a.getAttribute('data-review-id'),clipped]
    })
    // Review prose can quote the service. Attribute each matching phrase
    // after validating the rows. No page is rewritten and all source-level
    // restriction checks stay in effect, including the independent guard.
    const errors=x=>(x.innerText.match(/خطا در دریافت/g)||[]).length
    const total=errors(document.body)
    if(total){
      let explained=0
      for(const a of arts){
        const p=a.querySelector(':scope>p')
        if(!p.childElementCount && !p.closest('[role="alert"],[role="status"],[aria-live],[role="button"],button'))
          explained+=errors(p)
      }
      for(const a of g.querySelectorAll('[role="alert"]')){
        if(!visible(a)||a.closest('article,.comment-box')||a.querySelector('[role="alert"],article,.comment-box'))continue
        explained+=errors(a)
      }
      if(explained!==total)throw Error('unattributed error')
    }
    const buttons=Array.from(g.querySelectorAll('button,a,[role="button"],summary,input')).filter(reviewObject).filter(visible).map(b=>{
      const owner=b.closest('article,.comment-box')
      if(owner&&arts.indexOf(owner)<0)throw Error('other context')
      return [b.tagName,b.innerText.trim(),b.getAttribute('aria-label'),owner?arts.indexOf(owner):null,
        !!(b.disabled||b.getAttribute('aria-disabled')==='true'||b.getAttribute('aria-busy')==='true')]
    })
    const headings=Array.from(main.querySelectorAll('h1,h2,h3,h4,[role="heading"]'))
    const idx=headings.findIndex(h=>h.closest('#reviews'))
    const after=bz?(idx>=0?headings[idx+1]?.innerText:null):g.nextElementSibling?.innerText.split('\n')[0]
    const title=main.querySelector('h1')
    // Prefer the version linked to this product heading. Presentation may
    // place price badges on that same line or in a separate flex box.
    const tags=bz?title.parentElement.querySelectorAll(':scope > [class$="__tags"] > a[href="#app-changelog"]'):[]
    if(tags.length>1 || tags.length && (
         !tags[0].getClientRects().length || tags[0].closest('[hidden],[aria-hidden=true],article,aside')
         || tags[0].innerText.trim()!==tags[0].textContent.trim()
         || !tags[0].innerText.trim().startsWith('نسخه ')))throw Error('ambiguous version')
    const version=tags.length?tags[0].innerText.trim():main.innerText.match(bz?/نسخه[^\n]+/:/نسخه [۰-۹.]+/)?.[0]
    return [title.innerText,version,
      g.querySelector(bz?'#app-reviews-heading':'.rating-title').innerText.trim(),after,buttons,rows,
      g.querySelectorAll('[aria-busy="true"],[role="alert"],progress').length,
      Array.from(g.querySelectorAll('[role="status"]')).filter(reviewObject).map(s=>s.innerText)]
  },store)
}

export async function beforeAction(tab,grant,last){
  const t=grant.task
  check(grant.max_tool_calls===1&&t.stage==='review'&&t.page_action&&grant.permit_sha256,'fresh reservation required')
  fresh(grant)
  if(t.page_action==='open'){arm(grant);return t.target_url}
  if(!last && grant.campaign)last=previousFrame(grant)
  const a=last.observation[0],v=await readVisible(tab,t.provider), c=t.visible_control
  const receipt=await sha(a)
  check(t.session===tab.id&&a[1]===tab.id&&a[0]===t.target_url&&await tab.url()===a[0]&&
    (!grant.campaign || a[8]===await sha(v[5]))&&a[7]===t.offset&&receipt===last.observation[1]&&
    (t.prior_frame_sha256 ? receipt===t.prior_frame_sha256 : a[8]===await sha(v[5]))&&
    JSON.stringify(a.slice(2,5))===JSON.stringify(v.slice(0,3))&&!v[6]&&
    v[4].filter(b=>b[3]===c.index).length===1&&
    v[4].filter(b=>b[0]==='BUTTON'&&b[1]===c.label&&(!b[2]||b[2]===c.label)&&b[3]===c.index&&!b[4]).length===1,
    'wrong receipt, listing, tab or control')
  if(t.page_action==='expand'&&t.prior_item_sha256)
    check(v[5][c.index]&&await sha(v[5][c.index])===t.prior_item_sha256,'target excerpt changed')
  arm(grant)
  return {label:c.label,index:c.index}
}

export async function observe(tab,grant,last){
  fresh(grant)
  if(grant.campaign){
    check(dispatched.has(grant.permit_sha256),'missing dispatch timing')
    if(!last&&grant.task.page_action!=='open')last=previousFrame(grant)
  }
  const t=grant.task, url=await tab.url()
  check(url===t.target_url&&grant.max_tool_calls===1&&(!t.session||t.session===tab.id),'unknown document')
  const v=await readVisible(tab,t.provider), rows=v[5]
  check(!v[6]&&url===await tab.url()&&rows.length<=20000,'busy, too large or navigated')
  if(t.page_action!=='open'){
    const a=last.observation[0]
    check(a[0]===url&&a[1]===tab.id&&await sha(a)===last.observation[1]&&
          (!t.prior_frame_sha256||t.prior_frame_sha256===last.observation[1])&&
          JSON.stringify(a.slice(2,5))===JSON.stringify(v.slice(0,3)),'changed product or prior grant')
  }
  const head=[url,tab.id,...v.slice(0,5),rows.length,await sha(rows),v[6],v[7],
              new Date().toISOString(),grant.permit_sha256]
  fresh(grant)
  return {observation:[head,await sha(head)],snapshot:rows,
    ...(grant.campaign?{dispatch_at:dispatched.get(grant.permit_sha256)}:{})}
}

// One serial supervisor owns reservations. These local checks issue no grant.
const dispatched = new Map()
function fresh(g) {
  if (!g.campaign) return
  const now=Date.now(), c=g.campaign
  check(Date.parse(c.host_ready_at)<=now && now<Date.parse(c.deadline) &&
    Date.parse(c.deadline)<=Date.parse(c.valid_until),'expired reservation or clock mismatch')
}
function arm(g) {
  if (!g.campaign) return
  fresh(g)
  check(!dispatched.has(g.permit_sha256),'already attempted; reconcile this reservation')
  dispatched.set(g.permit_sha256,new Date().toISOString())
}
// A private host may restore the exact previous header after restarting its CLI.
// A changed tab, page, review sequence or button must never trigger a reload.
export function previousFrame(grant) {
  const observation=grant.campaign?.previous_observation
  check(observation&&grant.task.page_action!=='open','no sealed prior observation')
  return {observation}
}
export async function stableObservation(tab,grant,last,delay) {
  check(typeof delay==='function' && grant.campaign && dispatched.has(grant.permit_sha256),
        'a bounded host timer and one executed campaign action are required')
  let prior=null
  const prev=last|| (grant.task.page_action==='open'?null:previousFrame(grant))
  for (;;) {
    fresh(grant)
    const busy=await tab.playwright.evaluate(()=>{
      if(/captcha|verify you are human|too many requests|access denied|من ربات نیستم/i.test(document.body.innerText))
        throw Error('stop: restricted page')
      return !!document.querySelector('main [aria-busy="true"],main progress')
    })
    if(busy===true){
      check(Date.parse(grant.campaign.deadline)-Date.now()>300,'busy at deadline')
      await delay(250)
      prior=null
      continue
    }
    const snap=await observe(tab,grant,prev)
    const h=snap.observation[0]
    const stamp=JSON.stringify(h.slice(0,11))
    const old=prev?.observation[0]
    const changed=!old||old[8]!==h[8]||JSON.stringify(old[6])!==JSON.stringify(h[6])||
      JSON.stringify(old[10])!==JSON.stringify(h[10])
    if (changed && prior===stamp) {
      fresh(grant)
      return snap
    }
    prior=stamp
    const ms=Date.parse(grant.campaign.deadline)-Date.now()
    check(ms>300,'no stable changed view; reconcile without another click')
    await delay(250)
  }
}


// One adapter for file-capable hosts. The supervisor owns the CLI, exact digest,
// isolated tabs and local persistence. These callbacks MUST NOT retry internally.
// resume() only locates a previously retained tab. It never navigates.
// Before reserving, authorize no action unless the expected head still matches.
export async function drainCampaign(host,plan) {
  check(/^[a-f0-9]{64}$/.test(plan),'exact campaign digest required')
  const settled=new Set()
  for(;;) {
    const p=await host.progress()
    check(p.plan_sha256===plan && !p.outstanding && !p.grants_authority,'changed scope or pending outcome')
    check(!p.supervision_required, 'use market-review-run for a continuous runtime, never a manual grant')
    if(p.status!=='host_required'||!p.next_turn)return p
    const t=p.next_turn
    const tab=await host.resume(t)
    if(tab===null && t.session) {
      // Explicit supervisor confirmation of local tab loss, never a remote error.
      check(await host.confirmLost(t)===true,'cannot infer loss on a different host')
      await host.defer(p.checkpoint_sha256,t.listing_id,'tab_lost')
      continue
    }
    check(tab && (!t.session || tab.id===t.session),'wrong tab')
    const g=await host.reserve(plan,p.checkpoint_sha256,t.id)
    check(g.campaign.plan_sha256===plan && g.task.id===t.id &&
          g.task.listing_id===t.listing_id && g.task.page_action===t.page_action &&
          !settled.has(g.permit_sha256),'reservation mismatch')
    // Exceptions after this point leave an outstanding durable reservation.
    // The next launch must reconcile it. No fallback click or implicit reopen.
    await host.persistGrant(g)
    const last=t.page_action==='open'?null:previousFrame(g)
    let snap
    try {
      const control=await beforeAction(tab,g,last)
      fresh(g)
      await host.performOne(tab,g,control)
      await host.checkRestrictions(tab,g)
      snap=await stableObservation(tab,g,last,ms=>host.delay(ms))
      await host.checkRestrictions(tab,g)
    } catch(error) {
      // A supervisor may only attest a failure. It cannot synthesize a success.
      const failure=await host.classifyFailure(g,error)
      check(failure && ['unavailable','blocked','interrupted_unknown'].includes(failure.status),
            'reconcile outcome with supervisor')
      if(failure.status==='unavailable')
        check(failure.confirmed_local===true && failure.tool_calls===0 && !dispatched.has(g.permit_sha256),
              'cannot downgrade an uncertain dispatch')
      await host.commitFailure(g,failure)
      settled.add(g.permit_sha256)
      if(failure.status!=='unavailable')return await host.progress()
      continue
    }
    await host.persistSnapshot(g,snap)
    await host.commit(g,snap)
    settled.add(g.permit_sha256)
    await host.releaseFinished(tab,g)
  }
}

