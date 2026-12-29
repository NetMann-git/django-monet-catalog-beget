(() => {
  const box = document.querySelector('#em');
  if (!box) return;
  const list = box.querySelector('.em-list'), status = box.querySelector('p[role=status]');
  const unit=document.querySelector('#em-unit');
  const verdict=box.querySelector('.em-confidence');
  unit.addEventListener('change',()=>{ if(current) search(current); });

  const metal=document.querySelector('#em-metal'), hintMetal=document.querySelector('#em-metal-hint');
  metal?.addEventListener('change',()=>{if(current)search(current);});
  let current, version = 0, index;
  const N = 72, size = 240;
  const cos = [], sin = [];
  for (let j=0;j<N;j++) {
    cos.push(Math.cos(j*2*Math.PI/N));
    sin.push(Math.sin(j*2*Math.PI/N));
  }
  // Estimate the outline using the intensity change across the circumference.
  function scan(img) {
    const canvas = document.createElement('canvas');
    const iw=img.naturalWidth||img.width, ih=img.naturalHeight||img.height;
    const ratio = size / Math.max(iw,ih);
    const w = canvas.width = Math.round(iw*ratio);
    const h = canvas.height = Math.round(ih*ratio);
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#fff';
    ctx.fillRect(0,0,w,h);
    ctx.drawImage(img,0,0,w,h);
    const rgba = ctx.getImageData(0,0,w,h).data;
    const gray = new Float32Array(w*h);
    for(let i=0;i<gray.length;i++) gray[i]=.299*rgba[i*4]+.587*rgba[i*4+1]+.114*rgba[i*4+2];
    const short = Math.min(w,h);
    if(short<70) throw Error('crop');
    const pixel = (x,y) => gray[Math.min(w-1,Math.max(0,Math.round(x)))+
      w*Math.min(h-1,Math.max(0,Math.round(y)))];
    let best = -1, circle;
    function score(x,y,r,step) {
      let sum = 0;
      for(let a=0;a<N;a+=step) {
        const u=x+r*cos[a], v=y+r*sin[a];
        sum+=Math.min(95,Math.abs(pixel(u-3*cos[a],v-3*sin[a])-pixel(u+2*cos[a],v+2*sin[a])));
      }
      const s=sum*step/N + r*.04;
      if(s>best) { best=s; circle=[x,y,r]; }
    }
    for(let r=short/2;r>short*.16;r-=3)
      for(let y=r-1;y<=h-r+1;y+=4)
        for(let x=r-1;x<=w-r+1;x+=4) score(x,y,r,3);
    const [cx,cy,cr]=circle;
    best=-1;
    for(let y=cy-4;y<=cy+4;y++)
      for(let x=cx-4;x<=cx+4;x++)
        for(let r=cr-4;r<=cr+4;r++) score(x,y,r,1);
    const [x,y,r]=circle;
    const result=[];
    for(const scale of [1,.97,1.03]) {
      const values=[];
      for(let i=0;i<20;i++) {
        const radius=r*scale*(.10+.042*i);
        for(let a=0;a<N;a++) {
          const u=x+radius*cos[a], v=y+radius*sin[a];
          let sum=0;
          for(let dx=-1;dx<=1;dx++) for(let dy=-1;dy<=1;dy++) sum+=pixel(u+dx,v+dy);
          values.push(sum/9);
        }
      }
      result.push(features(values));
    }
    return result;
  }
  // Local contrast suppresses lighting gradients. Compare all rotations at 5° intervals.
  function features(v) {
    const f=new Float32Array(v.length);
    let norm=0;
    for(let i=0;i<v.length;i++) {
      const j=i%N;
      const d=v[i]-(v[i-j+(j+2)%N]+v[i-j+(j+N-2)%N]+
        v[i<N?i:i-N]+v[i>=19*N?i:i+N])/4;
      f[i]=Math.max(-40,Math.min(40,d));
      norm+=f[i]*f[i];
    }
    if(norm<1000) throw Error('contrast');
    norm=Math.sqrt(norm);
    for(let i=0;i<f.length;i++) f[i]/=norm;
    return f;
  }
  // Shortlist by rotational correlation, then inspect the aligned relief.
  function align(ref, queries) {
    let high=-Infinity, query, rotation;
    for(const q of queries) for(let shift=0;shift<N;shift++) {
      let sum=0;
      for(let start=0;start<ref.length;start+=N) {
        let k=start+shift;
        for(let j=start;j<start+N;j++) {
          sum+=ref[j]*q[k++];
          if(k===start+N) k=start;
        }
      }
      if(sum>high) { high=sum; query=q; rotation=shift; }
    }
    return {base:high,query,rotation};
  }

  // Wrap angular coordinates inside the same ring.
  const at=(i,offset)=>i-i%N+(i%N+offset+N)%N;
  function describe(v) {
    const dx=new Float32Array(v.length),dy=new Float32Array(v.length);
    for(let i=N;i<v.length-N;i++) {
      dx[i]=v[at(i,1)]-v[at(i,-1)];
      dy[i]=v[i+N]-v[i-N];
    }
    // Minimum eigenvalue of the gradient matrix in a 3x3 neighbourhood.
    const corners=[];
    for(let i=3*N;i<v.length-3*N;i++){
      let a=0,b=0,c=0;
      for(let r=-1;r<=1;r++) for(let t=-1;t<=1;t++) {
        const j=at(i+r*N,t);
        a+=dx[j]*dx[j]; b+=dx[j]*dy[j]; c+=dy[j]*dy[j];
      }
      const strength=a+c-Math.hypot(a-c,2*b);
      if(strength>1e-5) corners.push({i,strength});
    }
    corners.sort((a,b)=>b.strength-a.strength);
    const points=[];
    for(const {i} of corners) {
      if(points.every(j=>{
        const angle=Math.abs(i%N-j%N);
        return Math.abs(Math.floor(i/N)-Math.floor(j/N))>2 || Math.min(angle,N-angle)>3;
      })) points.push(i);
      if(points.length===32) break;
    }
    return {v,dx,dy,points};
  }

  function detailScore(a,i,b,j) {
    let aa=0,bb=0,ab=0;
    for(let r=-1;r<=1;r++) for(let t=-2;t<=2;t++){
      const u=a[at(i+r*N,t)],v=b[at(j+r*N,t)];
      aa+=u*u;bb+=v*v;ab+=u*v;
    }
    return ab/Math.sqrt(aa*bb+1e-14);
  }

  function refine(item) {
    const ref=describe(item.row.vector);
    let best=-Infinity;
    for(const half of [-.5,0,.5]) {
      const aligned=item.query.map((_,i)=>{
        const t=item.rotation+half, k=Math.floor(t);
        return item.query[at(i,k)]*(1-t+k)+item.query[at(i,k+1)]*(t-k);
      });
      const q=describe(aligned);
      let aa=0,bb=0,ab=0,center=0,x=0,y=0;
      for(let i=N;i<aligned.length-N;i++) {
        // Outer stars and rim are shared by many unrelated designs.
        const weight=i<14*N?1:.32;
        aa+=weight*(ref.dx[i]**2+ref.dy[i]**2);
        bb+=weight*(q.dx[i]**2+q.dy[i]**2);
        ab+=weight*(ref.dx[i]*q.dx[i]+ref.dy[i]*q.dy[i]);
        if(i<14*N) {
          center+=ref.v[i]*q.v[i];
          x+=ref.v[i]**2; y+=q.v[i]**2;
        }
      }
      const contours=ab/Math.sqrt(aa*bb+1e-14);
      const middle=center/Math.sqrt(x*y+1e-14);
      let texture=0,hits=0;
      const used=new Set();
      for(const i of ref.points) {
        let peak=0, candidate;
        for(let r=-1;r<=1;r++) for(let t=-1;t<=1;t++) {
          const j=at(i+r*N,t);
          peak=Math.max(peak,detailScore(ref.v,i,q.v,j));
        }
        texture+=peak;
        for(const j of q.points) {
          const d=Math.abs(i%N-j%N);
          if(used.has(j) || Math.min(d,N-d)>2 ||
             Math.abs(Math.floor(i/N)-Math.floor(j/N))>1) continue;
          if(detailScore(ref.v,i,q.v,j)>.54) { candidate=j; break; }
        }
        if(candidate!==undefined) { used.add(candidate); hits++; }
      }
      const count=Math.max(1,ref.points.length);
      const score=.38*item.base+.21*contours+.18*middle+.14*(texture/count)+.09*(hits/count);
      if(score>best) {
        best=score;
        Object.assign(item,{score,hits,contours,middle});
      }
    }
  }

  // Pair classifier trained on aligned catalogue signatures; see tools/train_euro_network.py.
  const network=window.euroWeights, toggle=document.querySelector('#em-network');
  const label=document.querySelector('#em-network-status');
  const available=network?.version===1 && network.mean?.length===20 &&
    network.std?.every(s=>s>0) && network.std.length===20 &&
    network.w?.length===16 && network.w.every(w=>w.length===20) &&
    network.b?.length===16 && network.v?.length===16 && network.c?.length===1;
  toggle.disabled=!available;
  toggle.checked=!!available;
  toggle.addEventListener('change',()=>{if(current) search(current);});

  function neuralScore(item) {
    const ref=item.row.vector, query=item.query, rotation=item.rotation;
    const inputs=new Float64Array(20);
    for(let zone=0;zone<5;zone++) {
      let dot=0, abs=0, rr=0, qq=0, sign=0, grad=0, xx=0, yy=0;
      for(let i=zone*4*N;i<(zone+1)*4*N;i++) {
        const j=at(i,rotation), a=ref[i], b=query[j];
        const dx=ref[at(i,-1)]-ref[at(i,1)];
        const dy=query[at(j,-1)]-query[at(j,1)];
        dot+=a*b; abs+=Math.abs(a*b); sign+=Math.sign(a*b);
        rr+=a*a; qq+=b*b; grad+=dx*dy; xx+=dx*dx; yy+=dy*dy;
      }
      const norm=Math.sqrt(rr*qq+1e-14);
      inputs[zone]=dot/norm;
      inputs[5+zone]=abs/norm;
      inputs[10+zone]=grad/Math.sqrt(xx*yy+1e-14);
      inputs[15+zone]=sign/(4*N);
    }
    for(let j=0;j<inputs.length;j++) inputs[j]=(inputs[j]-network.mean[j])/network.std[j];
    let logit=network.c[0];
    for(let i=0;i<16;i++) {
      let sum=network.b[i];
      for(let j=0;j<20;j++) sum+=inputs[j]*network.w[i][j];
      logit+=Math.tanh(sum)*network.v[i];
    }
    return Number.isFinite(logit)?1/(1+Math.exp(-logit)):.5;
  }

  // Only compare denominations within one named motif and country. Retain
  // separate candidates, including when a unit has several dated designs.
  function rankDenominations(scores,geo){
    const motif=row=>{
      const parts=(row.title||'').split('·').slice(1).map(s=>s.trim().toLowerCase())
        .filter(s=>s && !/^[0-9 –—-]+$/.test(s));
      return row.country && parts.length ? row.country+'|'+parts.join('|') : '';
    };
    for(const item of scores){
      item.visual=item.score+item.adjustment;
      item.family=0;
      const group=motif(item.row);
      if(geo?.strength && group && Number(item.row.unit)===20){
        const others=scores.filter(p=>[10,50].includes(Number(p.row.unit)) && motif(p.row)===group);
        if(others.length){
          const gap=Math.max(...others.map(p=>p.score+p.adjustment))-item.visual;
          // Bound the boost. Weak shape evidence alone cannot rescue a poor match.
          if(gap>0 && gap<=.23){
            item.family=Math.min(.103, gap*.52)*geo.strength;
            item.related=true;
          }
        }
      }
      item.rank=item.visual+(item.info?.bonus||0)+item.material+item.family;
    }
  }

  // Preserve the original feature vectors for the classifier and the detail pass.
  function contrast378(v,edge=false){
    const f=Float32Array.from(v,x=>edge?Math.abs(x):Math.tanh(34*x));
    const mean=edge?f.reduce((s,x)=>s+x,0)/f.length:0;
    let norm=0;
    for(let i=0;i<f.length;i++){f[i]-=mean;norm+=f[i]*f[i];}
    norm=Math.sqrt(norm)||1;
    return f.map(x=>x/norm);
  }

  async function multi378(img,ellipse,all,active=()=>true){
    const lists=[{name:'377 · исходный порядок',items:all}];
    if(!ellipse)return {lists,merged:all};
    const frame=window.euroFrame378(img,ellipse);
    const raw=[],light=[],glare=[],relief=[];
    for(let i=0;i<20;i++)for(let a=0;a<N;a++){
      const radius=148*(.10+.042*i);
      const k=Math.round(160+radius*cos[a])+320*Math.round(160+radius*sin[a]);
      const gray=frame.gray[k];
      raw.push(gray);
      light.push(128+95*frame.smooth[k]);
      // Downweight saturated highlights and crushed shadows locally.
      glare.push(128+100*frame.detail[k]*Math.max(.15,Math.min(1,gray/40,(255-gray)/40)));
      relief.push(128+100*frame.detail[k]);
    }
    const variants=[
      ['Исправление наклона',raw],['Выравнивание освещения',light],
      ['Подавление бликов и теней',glare],['Рельеф',relief],
      ['Контуры',raw,true],['Нормализация контраста',raw,false,true]
    ];
    for(const [name,values,edge,clip] of variants){
      let query;
      try{query=features(values);}catch{continue;}
      if(edge||clip)query=contrast378(query,edge);
      const ranked=[];
      for(let i=0;i<all.length;i++){
        if(i%100===0){
          if(!active())return null;
          await new Promise(resolve=>setTimeout(resolve,0));
        }
        const item=all[i],ref=item.row.vector;
        const value=align(edge||clip?contrast378(ref,edge):ref,[query]).base;
        ranked.push({item,value:value+(item.info?.bonus||0)+item.material});
      }
      lists.push({name,items:ranked.sort((a,b)=>b.value-a.value).map(r=>r.item)});
    }
    // Reserve slots for the original search and allow each representation a vote.
    const merged=[],seen=new Set(),offsets=lists.map(()=>0);
    const order=[0,0,0,...lists.slice(1).map((_,i)=>i+1)];
    while(merged.length<all.length){
      for(const i of order){
        const list=lists[i].items;
        while(offsets[i]<list.length && seen.has(list[offsets[i]].row))offsets[i]++;
        if(offsets[i]===list.length)continue;
        const item=list[offsets[i]++];
        seen.add(item.row);merged.push(item);
      }
    }
    return {lists,merged};
  }

  // Keep the 376 shortlist unchanged. Only the last pass needs additional refinement.
  async function expand377(img,ellipse,initial,all,geo,fetchRef,audit,active=()=>true,progress=()=>{},stopEarly=false,zones=false){
    const stages=[], cache=new Map();
    let selected, pool=initial, elapsed=0;
    for(const limit of [8,16,32,64]){
      const start=performance.now();
      if(limit===64 && all.length>32){
        pool=all.slice(0,64).map(item=>({...item}));
        for(const item of pool.slice(32))refine(item);
        rankDenominations(pool,geo);
        pool.sort((a,b)=>b.rank-a.rank);
      }
      const group=pool.slice(0,limit);
      progress(group.length);
      const needed=group.filter(p=>!cache.has(p.row));
      for(let i=0;ellipse && i<needed.length;i+=8){
        if(!active())return null;
        const batch=needed.slice(i,i+8);
        const fits=await window.euroRegister(img,ellipse,batch.map(p=>({...p})),fetchRef,false,active,audit,zones);
        if(!active())return null;
        for(const fit of fits)cache.set(batch[fit.place-1].row,fit);
      }
      const matches=group.map((p,i)=>({
        ...(cache.get(p.row)||{unavailable:true}),id:p.row.id,place:i+1,base:p.rank
      }));
      const ranking=window.euroRank376(matches);
      const ordered=ranking.rows.slice().sort((a,b)=>a.ranks.margin-b.ranks.margin);
      const items=ordered.map(r=>group[r.place-1]);
      const strong=ranking.valid && ranking.best>=.75 && ranking.gap>=.10 &&
        matches[ordered[0].place-1].similarity===ranking.best;
      elapsed+=performance.now()-start;
      const stage={limit,items,matches,ordered,strong,elapsed,valid:ranking.valid,
        best:ranking.best,gap:ranking.gap};
      stages.push(stage);
      if(!selected || (!selected.strong && !selected.locked && ranking.valid))selected=stage;
      if((!audit||stopEarly) && (strong || !ellipse || group.length===all.length || !ranking.valid))break;
      if(!ranking.valid && !selected.strong)selected.locked=true;
      if(selected.locked && !audit)break;
    }
    return {selected,stages};
  }

  // Reorder only the first five. Never inspect a label from the test set.
  function denomination380(stage,geo){
    const items=stage.items.slice(), candidates=[];
    const first=items[0].row;
    const motif=r=>(r.title||'').split('·').slice(1).map(s=>s.trim().toLowerCase())
      .filter(s=>s&&!/^[0-9 –—-]+$/.test(s)).join('|');
    const decision={items,candidates,reason:'Нет похожих монет разных номиналов'};
    if(!stage.valid){decision.reason='Неполное совмещение';return decision;}
    for(const [i,p] of items.slice(0,5).entries()){
      const match=stage.matches[stage.ordered[i].place-1];
      if(p.row.country!==first.country || !match.zones380)continue;
      const same=!!motif(first)&&motif(first)===motif(p.row);
      if(i && !same && match.similarity<.66)continue;
      const {center,outer,rim}=match.zones380();
      if(center===null||outer===null)continue;
      const metal=geo?.bonus(p.row.unit)||0;
      const shape=geo?.shape?.(p.row.unit)||0;
      const original=stage.ordered[i].points.margin;
      const visual=.38*match.similarity+.24*center+.28*outer+.10*(rim??outer);
      const total=.90*visual+.10*original+.22*metal;
      candidates.push({i,unit:p.row.unit,title:p.row.title,center,outer,rim,metal,shape,
        similarity:match.similarity,original,visual,total});
    }
    if(!candidates.length||candidates[0].i!==0||
        !candidates.some(c=>c.unit!==first.unit))return decision;
    const sorted=candidates.slice().sort((a,b)=>b.total-a.total);
    const best=sorted[0],leader=candidates[0];
    if(best.i===0||best.unit===first.unit)decision.reason='Сохранён лидер 378';
    else if(best.similarity<.54||best.total-sorted[1].total<.018||
            best.visual-leader.visual<.015||best.outer<leader.outer-.035)
      decision.reason='Недостаточный перевес по деталям';
    else{
      items.unshift(...items.splice(best.i,1));
      decision.reason='Изменён номинал по совмещённому рельефу и ободку';
    }
    return decision;
  }

  // Shared by the public finder and the offline benchmark. Only photo evidence
  // can replace the original result. No target ID enters this decision.
  async function retryGeometry(img,ellipse,base,pool,enabled,info,fetchRef,active,notify){
    const leader=s=>s?.matches[s.ordered[0]?.place-1]?.similarity??0;
    const attempts=[];
    let selected=base,choice=null;
    const initial=leader(base);
    const report={initial,attempts,options:[],chosen:'Исходный',similarity:initial};
    try{
      const geometry=window.coinGeometry(img,ellipse,window.euroFitRim,window.euroOutline);
      report.options=geometry.options;
      if(ellipse && initial>=.50)return {selected,choice,report};
      for(const option of geometry.choices.slice(0,2)){
        if(!active())return null;
        notify(option.name);
        const canvas=document.createElement('canvas');
        canvas.width=canvas.height=240;
        const prepared=window.euroPrepare(img,canvas,false,option.e);
        const queries=[...scan(prepared.image)];
        try{queries.push(...scan(img));}catch{}
        const all=[];
        for(let i=0;i<pool.length;i++){
          if(i%40===0){
            await new Promise(resolve=>setTimeout(resolve,0));
            if(!active())return null;
          }
          const row=pool[i];
          const item={row,info:info(row),material:0,...align(row.vector,queries)};
          item.adjustment=enabled ? .12*(neuralScore(item)-.5):0;
          item.preliminary=item.base+item.adjustment+(item.info?.bonus||0);
          all.push(item);
        }
        all.sort((a,b)=>b.preliminary-a.preliminary);
        const multi=await multi378(img,option.e,all,active);
        if(!multi||!active())return null;
        const scores=multi.merged.slice(0,32);
        for(const item of scores)refine(item);
        rankDenominations(scores,null);
        scores.sort((a,b)=>b.rank-a.rank);
        const search=await expand377(img,option.e,scores,multi.merged,null,fetchRef,false,active);
        if(!search||!active())return null;
        const candidate=search.selected,value=leader(candidate);
        attempts.push({name:option.name,value,quality:option.quality,valid:candidate.valid});
        if(candidate.valid && value>=.50 && value>report.similarity+.07 &&
           value>=candidate.best-.001 && candidate.gap>=.04){
          selected=candidate;choice=option;
          report.chosen=choice.name;report.similarity=value;
          if(candidate.strong)break;
        }
      }
    }catch(error){
      report.error=String(error.message||error).slice(0,120);
    }
    return {selected,choice,report};
  }

  function confidence(scores) {
    const first=scores[0];
    if(scores.length===1) return 'Уверенность не оценена — только один эталон. Сверьте рисунок.';
    const gap=first.visual-Math.max(...scores.slice(1).map(s=>s.visual));
    if(first.score<.23 || first.hits<2 || first.middle<.1)
      return 'Низкая уверенность. Попробуйте переснять монету без бликов.';
    if(gap<.04) return 'Низкая уверенность. Несколько похожих вариантов — сравните детали.';
    if(first.score>=.46 && gap>=.09 && first.hits>=7 && first.contours>.3)
      return 'Высокая уверенность. Сверьте первый вариант.';
    return 'Средняя уверенность. Сравните первые варианты.';
  }
  let hints={};
  const normalize=s=>s.toUpperCase().normalize('NFD').replace(/[^A-Z0-9]/g,'');
  function evidence(row) {
    const {year,country,mint}=hints;
    const issues=row.issues||{}, years=Object.keys(issues);
    const labels=[];
    let bonus=0;
    if(country) {
      const codes=(row.marks||'').split('·').map(normalize);
      const extras={germany:['D','DEUTSCHLAND'],italy:['ITALIA'],belgium:['BE'],finland:['FI']};
      codes.push(...(extras[row.country]||[]));
      if(codes.some(c=>c===country || (country.length>=4 && c.includes(country)))) {
        bonus+=.12;labels.push('Страна · '+country);
      }
    }
    const exact=year && Object.hasOwn(issues,year);
    if(exact) {bonus+=.07;labels.push(year);}
    else if(year && years.length) bonus-=.045;
    const mints=(year?(issues[year]||[]):Object.values(issues).flat());
    if(mint && mints.some(m=>normalize(m.split(/[ —–-]/)[0])===mint)) {
      bonus+=.04;labels.push('Двор · '+mint);
    }
    return {bonus,labels,exact:exact?year:''};
  }
  function show(row,info) {
    const button=document.createElement('button');
    button.type='button';
    const img=new Image();
    img.src=row.url;
    img.alt=row.label;
    const title=document.createElement('b');
    title.textContent=row.name+' · '+row.label;
    button.append(img,title,document.createTextNode([row.title,row.years].filter(Boolean).join(' · ')));
    if(info.labels.length) {
      const note=document.createElement('span');
      note.className='eo-note';
      note.textContent=info.labels.join(' · ');
      button.append(note);
    }
    button.onclick=()=>document.dispatchEvent(new CustomEvent('euro:choose',{detail:{...row,matchedYear:info.exact}}));
    list.append(button);
  }
  async function search(img) {
    const ticket=++version;
    const chosen=unit.value;
    if(!chosen)img=null;
    current=img;
    list.replaceChildren();
    verdict.textContent='';
    if(hintMetal) hintMetal.textContent='';
    box.hidden=!img;
    if(!img) {
      const canvas=document.querySelector('#ev-result canvas');
      canvas.getContext('2d').clearRect(0,0,canvas.width,canvas.height);
      return;
    }
    const enabled=available && toggle.checked;
    label.textContent=enabled?'Нейросеть и сравнение рисунка · на устройстве':
      available?'Сравнение рисунка без нейросети':'Модель не загружена. Работает сравнение рисунка.';
    status.textContent='Ищем похожие рисунки…';
    try {
      let ellipse;
      const queries=[];
      const preview=document.querySelector('#ev-result');
      preview.hidden=true;
      try {
        const prepared=window.euroPrepare(img, preview.querySelector('canvas'));
        ellipse=prepared.ellipse;
        preview.querySelector('p').textContent=prepared.hint;
        preview.hidden=false;
        if(prepared.found) queries.push(...scan(prepared.image));
      } catch { /* The unmodified photo remains available. */ }
      try { queries.push(...scan(img)); }
      catch (error) { if(!queries.length) throw error; }
      await new Promise(resolve=>setTimeout(resolve,30));
      if(ticket!==version) return;
      if(!index) {
        const response=await fetch(box.dataset.index,{cache:'no-cache'});
        if(!response.ok) throw Error('index');
        const rows=await response.json();
        if(ticket!==version) return;
        index=[];
        for (const {signature,...row} of rows) {
          try {
            const bytes=Uint8Array.from(atob(signature),c=>c.charCodeAt(0));
            if (bytes.length===20*N) index.push({...row,vector:features(bytes)});
          } catch { /* Skip a damaged or low-contrast reference. */ }
        }
        if (!index.length) { index=null; throw Error('index'); }
      }
      const pool=index.filter(row=>String(row.unit)===chosen);
      if(!pool.length) {
        status.textContent='Для этого номинала нет эталонов. Проверьте выбранный номинал.';
        return;
      }
      const geo=metal?.checked && !unit.value && window.euroJoint?.(img);
      if(hintMetal) hintMetal.textContent=geo ? geo.text : unit.value ? 'Поиск только среди монет выбранного номинала.' : '';
      const aligned=[];
      for(let i=0;i<pool.length;i++) {
        if(i%20===0) {
          await new Promise(resolve=>setTimeout(resolve,0));
          if(ticket!==version) return;
          status.textContent='Сравниваем с каталогом · '+i+' из '+pool.length;
        }
        const item={row:pool[i],info:evidence(pool[i]),...align(pool[i].vector,queries)};
        // Bounded contribution: illustration detail and OCR still affect the final order.
        item.adjustment=enabled ? .12*(neuralScore(item)-.5):0;
        item.material=geo ? geo.bonus(item.row.unit) : 0;
        item.preliminary=item.base+item.adjustment+item.info.bonus+item.material;
        aligned.push(item);
      }
      aligned.sort((a,b)=>b.preliminary-a.preliminary);
      status.textContent='Сравниваем освещение, контуры и рельеф…';
      const multi=await multi378(img,ellipse,aligned,()=>ticket===version);
      if(!multi || ticket!==version)return;
      const scores=multi.merged.slice(0,32);
      for(let i=0;i<scores.length;i++) {
        if(i%6===0) {
          await new Promise(resolve=>setTimeout(resolve,0));
          if(ticket!==version) return;
          status.textContent='Сверяем контуры и детали…';
        }
        refine(scores[i]);
      }
      rankDenominations(scores,geo);
      scores.sort((a,b)=>b.rank-a.rank);
      if(window.euroRegister){
        status.textContent='Совмещаем фото с эталонами…';
        const search=await expand377(img,ellipse,scores,multi.merged,geo,undefined,false,
          ()=>ticket===version,n=>{status.textContent='Совмещаем фото · до '+n+' кандидатов…';},false,false);
        if(ticket!==version || !search)return;
        const retry=await retryGeometry(img,ellipse,search.selected,pool,enabled,evidence,undefined,
          ()=>ticket===version,name=>{status.textContent='Уточняем контур · '+name.toLowerCase()+'…';});
        if(!retry||ticket!==version)return;
        if(retry.choice){
          search.selected=retry.selected;
          window.euroPrepare(img,preview.querySelector('canvas'),false,retry.choice.e);
          preview.hidden=false;
          preview.querySelector('p').textContent='Контур уточнён · '+retry.choice.name.toLowerCase();
        }
        if(ellipse||retry.choice)scores.splice(0,scores.length,...search.selected.items);
        if(retry.report.similarity<.35 && pool.length>1)
          verdict.textContent='Слабое совпадение. Проверьте рисунок или переснимите монету на контрастном фоне.';
        if(search.selected.strong)verdict.textContent='Совмещение выделило один вариант. Проверьте номинал и год.';
      }
      if(!verdict.textContent)verdict.textContent=confidence(scores);
      status.textContent='Проверено эталонов: '+pool.length+'. Нажмите на вариант для сравнения.';
      if(Object.values(hints).some(Boolean)) {
        const any=scores.slice(0,5).some(item=>item.info.labels.length);
        status.textContent+=any?' Совпадения подписаны на карточках.':' Подтверждённых совпадений по надписям нет.';
        if(!pool.some(row=>row.issues)) status.textContent+=' Обновите индекс фотографий для сверки надписей.';
      }
      scores.slice(0,5).forEach(item=>show(item.row,item.info));
    } catch (err) {
      if(ticket!==version) return;
      status.textContent=['crop','contrast'].includes(err.message)
        ? 'Не хватает деталей. Снимите монету крупнее, без бликов.'
        : 'Индекс фотографий недоступен. Можно сравнить вручную.';
    }
  }
  document.addEventListener('euro:photo',e=>{hints={};search(e.detail);});
  document.addEventListener('euro:marks',e=>{hints=e.detail;if(current) search(current);});
  document.querySelector('#em-retry').onclick=()=>{ index=null; search(current); };
  document.addEventListener('click', event => {
    if (!event.target.closest('[data-show-matches]')) return;
    document.querySelector('#ef-view')?.close();
    box.scrollIntoView({block:'center'});
  });
})();
