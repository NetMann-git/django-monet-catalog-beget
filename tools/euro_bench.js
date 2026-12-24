// Loaded inside the matcher's closure in an offline Playwright page only.
window.loadFaces = signatures => {
  if (!available) throw Error('Несовместимая версия весов');
  index = signatures.map(([s,unit], id) => ({
    id, unit, signature:s, vector: features(Uint8Array.from(atob(s), c => c.charCodeAt(0)))
  }));
};
window.measure = async ([jpeg, truth, models, compare]) => {
  const img = new Image();
  img.src = (jpeg.startsWith('iVBOR') ? 'data:image/png;base64,' : 'data:image/jpeg;base64,') + jpeg;
  await img.decode();
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = size;
  const prepared = window.euroPrepare(img, canvas);
  const queries = prepared.found ? scan(prepared.image) : [];
  try { queries.push(...scan(img)); }
  catch (error) { if (!queries.length) throw error; }
  const pairs = index.map(row => ({row, ...align(row.vector, queries)}));
  if (!models) {
    const negatives = pairs.filter(p => p.row.signature !== index[truth].signature)
      .sort((a,b) => b.base - a.base).slice(0,4);
    return [pairs[truth], ...negatives].map(item => neuralScore(item, true));
  }
  const metal = window.euroMetal(img);
  const positions=[];
  const ranked = models.map((weights,pass) => {
    Object.assign(network, weights);
    const all = pairs.map(item => {
      const adjustment = .12 * (neuralScore(item) - .5);
      const material = compare && pass===0 ? 0 : metal.bonus(item.row.unit);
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
    return scores.slice(0,5).map(p => p.row.id);
  });
  return compare ? [ranked,metal.text,positions] : ranked;
};
