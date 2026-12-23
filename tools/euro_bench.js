// Loaded inside the matcher's closure in an offline Playwright page only.
window.loadFaces = signatures => {
  if (!available) throw Error('Несовместимая версия весов');
  index = signatures.map((s, id) => ({
    id, vector: features(Uint8Array.from(atob(s), c => c.charCodeAt(0)))
  }));
};
window.measure = async ([jpeg, truth, models]) => {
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
    const negatives = pairs.filter(p => p.row.id !== truth)
      .sort((a,b) => b.base - a.base).slice(0,4);
    return [pairs[truth], ...negatives].map(item => neuralScore(item, true));
  }
  return models.map(weights => {
    Object.assign(network, weights);
    const scores = pairs.map(item => {
      const adjustment = .12 * (neuralScore(item) - .5);
      return {...item, adjustment, preliminary: item.base + adjustment};
    }).sort((a,b) => b.preliminary - a.preliminary).slice(0,32);
    for (const item of scores) {
      refine(item);
      item.rank = item.score + item.adjustment;
      if (!Number.isFinite(item.rank)) throw Error('Ошибка сравнения');
    }
    return scores.sort((a,b) => b.rank - a.rank).slice(0,5).map(p => p.row.id);
  });
};
