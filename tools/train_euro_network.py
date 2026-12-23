"""Offline training only. Requires NumPy on the training computer, never on the web host."""
import argparse
import base64
import json
import os
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "apps/products/static/products/js/euro-network.js"


def relief(v):
    radial = np.pad(v, ((0, 0), (1, 1), (0, 0)), mode="edge")
    lap = v - (radial[:, 2:] + radial[:, :-2] + np.roll(v, 2, 2) + np.roll(v, -2, 2)) / 4
    lap = lap.clip(-40, 40)
    return lap / np.maximum(np.linalg.norm(lap, axis=(1, 2), keepdims=True), .001)


def distort(v, rng):
    shape = (len(v), 1, 1)
    def rand(lo, hi):
        return rng.uniform(lo, hi, shape)
    r = np.arange(20)[None, :, None]
    a = np.arange(72)[None, None, :]
    theta = a * np.pi / 36 + rand(0, 6.28)
    # Subpixel rotation, residual ellipticity, translation, scale error.
    radius = (r + 2.4) * (1 + rand(-.04, .04) + rand(0, .055)*np.cos(2*theta))
    rr = (radius - 2.4 + rand(-1.25, 1.25)*np.sin(theta)).clip(0, 18.999)
    aa = a + rand(-36, 36) + rand(-1.6, 1.6)*np.cos(theta)*10/(r+5)
    i = rr.astype(int)
    j = np.floor(aa).astype(int)
    batch = np.arange(len(v))[:, None, None]
    def interp(row):
        return v[batch, row, j % 72]*(1-aa+j) + v[batch, row, (j+1) % 72]*(aa-j)
    image = interp(i)*(1-rr+i) + interp(i+1)*(rr-i)
    image = image*rand(.55, 1.4) + rand(0, 60)*np.sin(theta)
    image += rng.normal(size=image.shape)*rand(1, 13)
    return image.clip(0, 255)


def compare(ref, q):
    # The JS shortlist already supplies the best rotation.
    cross = (np.fft.rfft(q) * np.fft.rfft(ref).conj()).sum(axis=1)
    rot = np.fft.irfft(cross).argmax(axis=1)
    q = np.take_along_axis(q, (np.arange(72)+rot[:, None, None]) % 72, axis=2)
    def zones(x):
        return x.reshape(len(ref), 5, -1)
    def cos(x, y):
        x, y = zones(x), zones(y)
        return (x*y).sum(2)/np.sqrt((x*x).sum(2)*(y*y).sum(2)+1e-14)
    def gradient(x):
        return np.roll(x, 1, axis=2)-np.roll(x, -1, axis=2)
    return np.concatenate([cos(ref, q), cos(abs(ref), abs(q)),
                           cos(gradient(ref), gradient(q)),
                           np.sign(zones(ref*q)).mean(axis=2)], axis=1)


def pairs(data, rng, rounds):
    batches = []
    for _ in range(rounds):
        order = rng.permutation(len(data))
        for start in range(0, len(data), 64):
            ids = order[start:start+64]
            ref = relief(data[ids])
            q = relief(distort(data[ids], rng))
            pos = compare(ref, q)
            alternatives = []
            for _ in range(3):
                other = (ids + rng.integers(1, len(data), size=len(ids))) % len(data)
                alternatives.append(compare(relief(data[other]), q))
            negatives = np.stack(alternatives, axis=1)
            hard = negatives[np.arange(len(ids)), negatives[:, :, :5].mean(axis=2).argmax(axis=1)]
            batches.extend([np.c_[pos, np.ones(len(ids))], np.c_[hard, np.zeros(len(ids))]])
    return np.concatenate(batches)


def train(data, rng):
    x, y = data[:, :-1], data[:, -1:]
    mean, std = x.mean(axis=0), x.std(axis=0).clip(.01)
    x = (x-mean)/std
    w = rng.normal(0, .2, (20, 16))
    b = np.zeros(16)
    v = rng.normal(0, .2, (16, 1))
    c = np.zeros(1)
    for epoch in range(38):
        order = rng.permutation(len(x))
        for start in range(0, len(x), 128):
            ids = order[start:start+128]
            h = np.tanh(x[ids] @ w + b)
            err = (1/(1+np.exp(-(h@v+c))) - y[ids])/len(ids)
            dh = (err@v.T)*(1-h*h)
            lr = .12/(1+epoch/30)
            w -= lr*(x[ids].T@dh+.0003*w)
            b -= lr*dh.sum(axis=0)
            v -= lr*(h.T@err+.0003*v)
            c -= lr*err.sum(axis=0)
    return dict(mean=mean, std=std, w=w.T, b=b, v=v.ravel(), c=c)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, default=ROOT/"media/euro-faces-v1.json")
    parser.add_argument("--output", type=Path, default=MODEL)
    args = parser.parse_args()
    rows = json.loads(args.index.read_text(encoding="utf-8"))
    samples = sorted({base64.b64decode(r["signature"], validate=True) for r in rows})
    if len(samples) < 16 or any(len(s)!=1440 for s in samples):
        parser.error("Нужно не менее 16 разных эталонов формата euro-faces-v1.")
    data = np.frombuffer(b"".join(samples), dtype=np.uint8).reshape(-1,20,72).astype(float)
    rng = np.random.default_rng(361)
    rng.shuffle(data)
    holdout = max(4, len(data)//6)
    train_pairs = pairs(data[holdout:], rng, 10)
    test = pairs(data[:holdout], rng, 4)
    model = train(train_pairs, rng)
    h = np.tanh(((test[:,:-1]-model['mean'])/model['std']) @ model['w'].T + model['b'])
    prediction = h @ model['v'] + model['c'][0]
    accuracy = np.mean((prediction>=0)==test[:,-1])
    print(f"Эталонов: {len(data)}, обучение: {len(data)-holdout}, проверка: {holdout}. "
          f"Пар: {len(train_pairs)}. Правильных решений на {len(test)} проверочных парах: {accuracy:.1%}")
    if not np.isfinite(prediction).all() or accuracy < .60:
        parser.error("Проверка модели не пройдена. Файл не изменён.")
    export = {k:a.round(8).tolist() for k,a in model.items()}
    export.update(version=1, references=len(data)-holdout)
    tmp=args.output.with_suffix('.tmp')
    tmp.write_text('// Generated by tools/train_euro_network.py\nwindow.euroWeights = '+
                   json.dumps(export, allow_nan=False)+';\n', encoding='utf-8')
    tmp.replace(args.output)


if __name__ == "__main__":
    main()
