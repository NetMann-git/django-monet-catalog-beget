// Loaded inside the matcher's closure in an offline Playwright page only.
window.loadFaces = signatures => {
  if (!available) throw Error('Несовместимая версия весов');
  index = signatures.map(([s,unit], id) => ({
    id, unit, signature:s, vector: features(Uint8Array.from(atob(s), c => c.charCodeAt(0)))
  }));
};
window.measure = async ([jpeg, truth, models, compare, mode]) => {
  const img = new Image();
  img.src = (jpeg.startsWith('iVBOR') ? 'data:image/png;base64,' : 'data:image/jpeg;base64,') + jpeg;
  await img.decode();
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = size;
  const legacy=mode==='old';
  const prepared = window.euroPrepare(img, canvas, legacy);
  const trace={};
  const metal = window.euroMetal(img,trace,legacy,!mode || mode==="373");
  const geometry={directions:trace.dense?.count, power:trace.dense?.power, found:!!prepared.found, metal:!!trace.o, samples:trace.samples||0,
    cuts:!!trace.cuts, peaks:trace.peaks?.length??null, hint:metal.text,
    stretch:prepared.ellipse?(prepared.ellipse.r/prepared.ellipse.minor).toFixed(2):null};
  if(mode && !models)return geometry;
  const queries = prepared.found ? scan(prepared.image) : [];
  try { queries.push(...scan(img)); }
  catch (error) { if (!queries.length) throw error; }
  const pairs = index.map(row => ({row, ...align(row.vector, queries)}));
  if (!models) {
    const negatives = pairs.filter(p => p.row.signature !== index[truth].signature)
      .sort((a,b) => b.base - a.base).slice(0,4);
    return [pairs[truth], ...negatives].map(item => neuralScore(item, true));
  }

  const positions=[];
  const ranked = models.map((weights,pass) => {
    Object.assign(network, weights);
    const all = pairs.map(item => {
      const adjustment = .12 * (neuralScore(item) - .5);
      const material = compare && !mode && pass===0 ? 0 : metal.bonus(item.row.unit);
      return {...item, adjustment, material, preliminary: item.base + adjustment + material};
    }).sort((a,b) => b.preliminary - a.preliminary);
    const scores=all.slice(0,32);
    for (const item of scores) {
      refine(item);
      item.rank = item.score + item.adjustment + item.material;
      if (!Number.isFinite(item.rank)) throw Error('Ошибка сравнения');
    }
    scores.sort((a,b) => b.rank - a.rank);
    if(compare) positions.push({initial:all.findIndex(p=>p.row.id===truth)+1,
      final:scores.findIndex(p=>p.row.id===truth)+1, total:all.length});
    if(mode==='373')geometry.top=scores.slice(0,5).map(p=>{
      const shape=metal.shape?.(p.row.unit)??(trace.cuts && !trace.bimetal ? p.material : 0);
      return {id:p.row.id,unit:p.row.unit,visual:p.score+p.adjustment,
        color:p.material-shape,shape,total:p.rank};
    });
    return scores.slice(0,5).map(p => p.row.id);
  });
  if(mode)return [geometry,ranked[0],positions[0]];
  return compare ? [ranked,metal.text,positions] : ranked;
};
