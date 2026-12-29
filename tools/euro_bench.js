// Loaded inside the matcher's closure in an offline Playwright page only.
window.loadFaces = signatures => {
  if (!available) throw Error('Несовместимая версия весов');
  index = signatures.map(([s,unit,country,title], id) => ({
    id, unit, country, title, signature:s, vector: features(Uint8Array.from(atob(s), c => c.charCodeAt(0)))
  }));
};
window.measure = async ([jpeg, truth, models, compare, mode, unit381, weight]) => {
  const started=performance.now();
  const img = new Image();
  img.src = (jpeg.startsWith('iVBOR') ? 'data:image/png;base64,' : 'data:image/jpeg;base64,') + jpeg;
  await img.decode();
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = size;
  const legacy=mode==='old';
  const prepared = window.euroPrepare(img, canvas, legacy);
  const registration=mode==='base381'||mode==='paired' || mode==='scale' || mode==='multi' || mode==='wide' || mode==='register' || mode==='audit';
  const experiment=mode==="network388";
  const fixed=mode==="geometry394"||experiment||mode==='fixed381';
  const joint=registration || mode==='joint' || !mode ? window.euroJoint(img) : null;
  const trace=joint?.fine||{};
  const metal = fixed ? {bonus:()=>0} : joint || window.euroMetal(img,trace,legacy,!mode || mode==="373");
  const geometry={directions:trace.dense?.count, power:trace.dense?.power, found:!!prepared.found, metal:!!trace.o, samples:trace.samples||0,
    cuts:!!trace.cuts, peaks:trace.peaks?.length??null, hint:metal.text,
    stretch:prepared.ellipse?(prepared.ellipse.r/prepared.ellipse.minor).toFixed(2):null};
  const triple=mode==='joint';
  const traces=triple?[joint.coarse,joint.fine,joint.fine]:[trace];
  const methods=triple?[joint.a,joint.b,joint]:[metal];
  const measurements=methods.map((m,i)=>{
    const t=traces[i];
    return {...geometry, samples:t.samples||0, peaks:t.peaks?.length??null,
      directions:t.dense?.count, power:t.dense?.power, cuts:m.cuts??!!t.cuts, hint:m.text,
      reason:m.reason,strength:m.strength};
  });
  if(mode && !models)return triple?measurements:geometry;
  const queries = prepared.found ? scan(prepared.image) : [];
  try { queries.push(...scan(img)); }
  catch (error) { if (!queries.length) throw error; }
  const pool=fixed?index.filter(r=>Number(r.unit)===unit381):index;
  if(!pool.length)throw Error('Нет эталонов этого номинала');
  const pairs = pool.map(row => ({row, ...align(row.vector, queries)}));
  if (!models) {
    const negatives = pairs.filter(p => p.row.signature !== index[truth].signature)
      .sort((a,b) => b.base - a.base).slice(0,4);
    return [pairs[truth], ...negatives].map(item => neuralScore(item, true));
  }

  const positions=[];
  const ranked = await Promise.all(models.map(async (weights,pass) => {
    const method=triple?methods[pass]:metal;
    Object.assign(network, weights);
    const all = pairs.map(item => {
      const adjustment = experiment && weight===0 ? 0 : (experiment ? weight : .12) * (neuralScore(item) - .5);
      const material = compare && !mode && pass===0 ? 0 : method.bonus(item.row.unit);
      return {...item, adjustment, material, preliminary: item.base + adjustment + material};
    }).sort((a,b) => b.preliminary - a.preliminary);
    const scores=fixed||mode==='base381'?[]:all.slice(0,32);
    for (const item of scores) {
      refine(item);
      item.rank = item.score + item.adjustment + item.material;
      if (!Number.isFinite(item.rank)) throw Error('Ошибка сравнения');
    }
    if(method===joint && !(compare && !mode && pass===0))rankDenominations(scores,joint);
    scores.sort((a,b) => b.rank - a.rank);
    if(fixed||mode==='base381'||mode==='scale'||mode==='paired'){
      // No labels or expected IDs are supplied in the large benchmark.
      const {merged}=await multi378(img,prepared.ellipse,all);
      const initial=merged.slice(0,32);
      for(const item of initial)refine(item);
      rankDenominations(initial,joint);
      initial.sort((a,b)=>b.rank-a.rank);
      const {selected}=await expand377(img,prepared.ellipse,initial,merged,joint,
        row=>window.referenceData(row.id),false,()=>true,()=>{},false,mode==='paired'||mode==='base381');
      if(mode==='geometry394'){
        const old_ms=Math.round(performance.now()-started);
        const retry=await retryGeometry(img,prepared.ellipse,selected,pool,true,()=>null,
          row=>window.referenceData(row.id),()=>true,()=>{});
        if(retry.report.error)throw Error(retry.report.error);
        const final=retry.selected;
        return {previous:selected.items.map(p=>p.row.id),order:final.items.map(p=>p.row.id),
          old_ms,ms:Math.round(performance.now()-started),limit:final.limit,valid:final.valid,
          geometry:retry.report,candidates:[],reason:'Контур · '+retry.report.chosen};
      }
      if(experiment){
        const ms=Math.round(performance.now()-started);
        return {ms,limit:selected.limit,valid:selected.valid,ellipse:!!prepared.ellipse,
          order:selected.items.map(p=>p.row.id),
          details:selected.items.map(p=>({pre:merged.indexOf(p)+1,delta:p.adjustment,
            similarity:selected.matches.find(m=>m.id===p.row.id)?.similarity??null})),
          shortlist:merged.map(p=>p.row.id)};
      }
      if(mode==='base381'){
        const {items}=denomination380(selected,joint);
        return {order:items.map(p=>p.row.id),ms:Math.round(performance.now()-started)};
      }
      if(mode==='paired'){
        const before=performance.now()-started;
        const {items,candidates,reason}=denomination380(selected,joint);
        return {order:items.map(p=>p.row.id),previous:selected.items.map(p=>p.row.id),
          candidates,reason,limit:selected.limit,valid:selected.valid,old_ms:Math.round(before),
          ms:Math.round(performance.now()-started)};
      }
      return {order:selected.items.map(p=>p.row.id),limit:selected.limit,
        valid:selected.valid,ms:Math.round(performance.now()-started)};
    }
    if(mode==='multi'){
      const common=performance.now()-started;
      const fetch=row=>window.referenceData(row.id);
      const run=async(pool,initial)=>{
        const search=await expand377(img,prepared.ellipse,initial,pool,joint,fetch,true,
          ()=>true,()=>{},true);
        return search.selected;
      };
      const prior=await run(all,scores);
      const start=performance.now();
      const {lists,merged}=await multi378(img,prepared.ellipse,all);
      const initial=merged.slice(0,32).map(p=>({...p}));
      initial.forEach(refine);
      rankDenominations(initial,joint);
      initial.sort((a,b)=>b.rank-a.rank);
      const extra=performance.now()-start;
      const selected=await run(merged,initial);
      // Freeze both answers before looking up the known reference.
      const passes=[prior,selected].map((s,i)=>({
        limit:377+i,depth:s.limit,count:s.items.length,valid:s.valid,best:s.best,gap:s.gap,
        time:Math.round(common+s.elapsed+(i?extra:0)),ids:s.items.map(p=>p.row.id),
        detail:s.matches.find(m=>m.id===truth)?.place||null,
        available:s.matches.filter(m=>!m.unavailable).length
      }));
      const matches=selected.ordered.slice(0,8).map((r,i)=>{
        const {preview,...fit}=selected.matches[r.place-1];
        return {...fit,...(preview?preview():{}),final:i+1,total:r.points.margin};
      });
      const position=items=>items.findIndex(p=>p.row.id===truth)+1;
      const methods=lists.map(l=>({name:l.name,position:position(l.items)}));
      methods.push({name:'378 · объединение',position:position(merged)});
      const [forced]=await window.euroRegister(img,prepared.ellipse,
        [{row:index[truth],rank:0}],fetch,true);
      return {initial:position(merged),total:all.length,methods,forced:forced||{unavailable:true},
        refined:position(initial),passes,chosen:378,matches};
    }
    if(mode==='wide'){
      const common=performance.now()-started;
      const {stages,selected}=await expand377(img,prepared.ellipse,scores,all,joint,
        row=>window.referenceData(row.id),true);
      const passes=stages.map(s=>({
        limit:s.limit,count:s.items.length,valid:s.valid,best:s.best,gap:s.gap,
        time:Math.round(common+s.elapsed),ids:s.items.map(p=>p.row.id),
        detail:s.matches.find(m=>m.id===truth)?.place||null,
        available:s.matches.filter(m=>!m.unavailable).length
      }));
      const matches=selected.ordered.slice(0,8).map((r,i)=>{
        const {preview,...fit}=selected.matches[r.place-1];
        return {...fit,...(preview?preview():{}),final:i+1,total:r.points.margin};
      });
      return {initial:all.findIndex(p=>p.row.id===truth)+1,total:all.length,
        refined:scores.findIndex(p=>p.row.id===truth)+1,passes,chosen:selected.limit,matches};
    }
    if(registration){
      const ids=()=>scores.slice(0,5).map(p=>p.row.id);
      const position=()=>scores.findIndex(p=>p.row.id===truth)+1;
      const before=ids(),old=position();
      const matches=await window.euroRegister(img,prepared.ellipse,scores,
        row=>window.referenceData(row.id),mode==='register');
      return {before,after:ids(),old,place:position(),matches};
    }
    if(compare) positions.push({initial:all.findIndex(p=>p.row.id===truth)+1,
      final:scores.findIndex(p=>p.row.id===truth)+1, total:all.length});
    if(triple){
      const t=traces[pass];
      const parts=p=>{
        const shape=method.shape?.(p.row.unit)??(t.cuts && !t.bimetal ? p.material : 0);
        return {id:p.row.id,unit:p.row.unit,visual:p.score+p.adjustment,color:p.material-shape,
          shape,family:p.family||0,total:p.rank};
      };
      const ref=scores.find(p=>p.row.id===truth);
      measurements[pass].top=scores.slice(0,5).map(parts);
      measurements[pass].expected=ref?parts(ref):null;
      measurements[pass].bonus=method.bonus(index[truth].unit);
    }
    if(mode==='373')geometry.top=scores.slice(0,5).map(p=>{
      const shape=metal.shape?.(p.row.unit)??(trace.cuts && !trace.bimetal ? p.material : 0);
      return {id:p.row.id,unit:p.row.unit,visual:p.score+p.adjustment,
        color:p.material-shape,shape,total:p.rank};
    });
    return scores.slice(0,5).map(p => p.row.id);
  }));
  if(fixed||registration)return ranked[0];
  if(triple)return [measurements,ranked,positions,{coarse:joint.coarse,fine:joint.fine,
    ellipse:prepared.ellipse,hint:prepared.hint,fixed:canvas.toDataURL('image/png')}];
  if(mode)return [geometry,ranked[0],positions[0]];
  return compare ? [ranked,metal.text,positions] : ranked;
};
