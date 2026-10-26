"""PhaseNO and EdgePhase: pickers that look at all stations at once.

Ported from mutnovsky_picking_new_pickers.ipynb, which follows the authors' own code:

- PhaseNO, Phase Neural Operator (Sun et al. 2023, v1.0.1). 30 s windows with 10 s overlap;
  a 1 Hz high-pass, each trace standardised and divided by 10, and the station positions fed
  in as two more channels; stations within 30 km exchange information.
- EdgePhase (Feng et al. 2022): EQTransformer layers plus a graph layer between stations.
  60 s windows with 18 s overlap; a 1 to 45 Hz band-pass with a short taper, each trace
  standardised; stations within 1 degree are connected.

Those filters are the models' own training conditions, written into the authors' code, not a
choice made here; the other pickers get demeaned, unfiltered data.

The weights come from the authors' GitHub repositories and are used only if their SHA-256
fingerprint matches and every weight fits the network.
"""

import hashlib
import os
import urllib.request
from pathlib import Path

import numpy as np

FS = 100.0
MIN_PICK_SEP_S = 1.0
PHASENO_DIS_RANGE_KM = 30.0
EDGEPHASE_DIS_DEG = 1.0
AUTHOR_THRESH = {"PhaseNO": 0.30, "EdgePhase": 0.05}


def _km(a, b):
    la1, lo1, la2, lo2 = map(np.radians, (a[0], a[1], b[0], b[1]))
    h = np.sin((la2 - la1) / 2) ** 2 + np.cos(la1) * np.cos(la2) * np.sin((lo2 - lo1) / 2) ** 2
    return 6371.0 * 2 * np.arcsin(np.sqrt(h))


def phaseno_link_km(coords, stations=None):
    """The authors' 30 km, widened only where a station would otherwise have no neighbour to exchange information
    with, and then only far enough to reach its nearest one."""
    stas = [s for s in (stations if stations is not None else coords) if s in coords]
    if len(stas) < 2:
        return PHASENO_DIS_RANGE_KM
    nearest = max(min(_km(coords[a], coords[b]) for b in stas if b != a) for a in stas)
    return max(PHASENO_DIS_RANGE_KM, nearest * 1.0001)


def phaseno_notes(coords):
    """What the log should say about PhaseNO on this network."""
    notes = []
    r = phaseno_link_km(coords)
    if r > PHASENO_DIS_RANGE_KM:
        notes.append(f"PhaseNO: at least one station has no neighbour within the authors' "
                     f"{PHASENO_DIS_RANGE_KM:g} km, so links reach {r:.1f} km for this network")
    lats, lons = [v[0] for v in coords.values()], [v[1] for v in coords.values()]
    if lats and (max(lats) - min(lats) > 2 or max(lons) - min(lons) > 2):
        notes.append("PhaseNO: the network is wider than the 2-degree box the model's coordinates are scaled to; "
                     "it is working outside the range it was trained on")
    return notes
EDGE_CHUNK = 256

CKPTS = {
    "PhaseNO": dict(
        file="phaseno_epoch19_step1140000.ckpt", size=38434979,
        sha256="cc07dffb0fc796d6f27f5895c420a3b5c0f391099255e7e8baa34a5d18b917d9",
        urls=["https://raw.githubusercontent.com/sun-hongyu/PhaseNO/master/models/epoch%3D19-step%3D1140000.ckpt",
              "https://github.com/sun-hongyu/PhaseNO/raw/master/models/epoch%3D19-step%3D1140000.ckpt"]),
    "EdgePhase": dict(
        file="edgephase_step52121.ckpt", size=4259285,
        sha256="da71b94121195af49e6148bab2dd756e2ae12c8fe861eb9604c04e6934187748",
        urls=["https://raw.githubusercontent.com/lovelytt0/EdgePhase/main/models/Edgephase_step%3D52121.ckpt",
              "https://github.com/lovelytt0/EdgePhase/raw/main/models/Edgephase_step%3D52121.ckpt"]),
}


def weights_dir():
    d = Path.home() / ".catalogue_workbench" / "weights"
    d.mkdir(parents=True, exist_ok=True)
    return d


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def fetch(name):
    info = CKPTS[name]
    path = weights_dir() / info["file"]
    if path.exists() and sha256(path) == info["sha256"]:
        return path
    errors = []
    for url in info["urls"]:
        try:
            tmp = str(path) + ".part"
            urllib.request.urlretrieve(url, tmp)
            if sha256(tmp) == info["sha256"]:
                os.replace(tmp, path)
                return path
            errors.append(f"{url}: fingerprint does not match")
        except Exception as exc:
            errors.append(f"{url}: {type(exc).__name__}: {exc}")
    raise RuntimeError(f"Could not get the {name} weights. Download {info['urls'][1]} by hand and save it as "
                       f"{path}. ({'; '.join(errors)})")


def _torch():
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
    return torch, nn, F


def build_networks():
    """Define the two networks (deferred so PyTorch is only imported when needed)."""
    torch, nn, F = _torch()
    import seisbench.models as sbm

    class Feedforward(nn.Module):
        def __init__(self, channel_size, hidden_size):
            super().__init__()
            self.fc1 = nn.Linear(channel_size * 2 + 4, hidden_size)
            self.fc2 = nn.Linear(hidden_size, channel_size)

        def forward(self, x):
            return self.fc2(F.gelu(self.fc1(x.permute(0, 2, 1)))).permute(0, 2, 1)

    class FeedforwardAggre(nn.Module):
        def __init__(self, channel_size, hidden_size):
            super().__init__()
            self.fc1 = nn.Linear(channel_size * 2, hidden_size)
            self.fc2 = nn.Linear(hidden_size, channel_size)

        def forward(self, x):
            return self.fc2(F.gelu(self.fc1(x.permute(0, 2, 1)))).permute(0, 2, 1)

    class GNO(nn.Module):
        def __init__(self, in_channels):
            super().__init__()
            hidden = in_channels * 2 * 2
            self.edge = Feedforward(in_channels, hidden)
            self.aggre = FeedforwardAggre(in_channels, hidden)

        def forward(self, x, edge_index):
            src, dst, xloc = edge_index[0].long(), edge_index[1].long(), edge_index[2:]
            N, C, T = x.shape
            acc = torch.zeros_like(x)
            for k in range(0, src.numel(), EDGE_CHUNK):
                s, d, loc = src[k:k + EDGE_CHUNK], dst[k:k + EDGE_CHUNK], xloc[:, k:k + EDGE_CHUNK]
                e = s.numel()
                loc_a = loc[0:2].T.reshape(e, 2, 1).expand(e, 2, T)
                loc_b = loc[2:4].T.reshape(e, 2, 1).expand(e, 2, T)
                acc.index_add_(0, d, self.edge(torch.cat([x[d], loc_a, x[s], loc_b], dim=1)))
            deg = torch.bincount(dst, minlength=N).clamp(min=1).to(x.dtype).view(N, 1, 1)
            return self.aggre(torch.cat([acc / deg, x], dim=1))

    class SpectralConv1d(nn.Module):
        def __init__(self, in_channels, out_channels, dim1, modes1):
            super().__init__()
            self.out_channels, self.modes1, self.dim1 = out_channels, modes1, dim1
            self.scale = 1 / (in_channels * out_channels)
            self.weights1 = nn.Parameter(self.scale * torch.rand((in_channels, out_channels, modes1), dtype=torch.cfloat))

        def forward(self, x):
            x_ft = torch.fft.rfft(x, norm="forward")
            out_ft = torch.zeros(x.shape[0], self.out_channels, self.dim1 // 2 + 1, dtype=torch.cfloat, device=x.device)
            out_ft[:, :, :self.modes1] = torch.einsum("bix,iox->box", x_ft[:, :, :self.modes1], self.weights1)
            return torch.fft.irfft(out_ft, n=self.dim1, norm="forward")

    class PointwiseOp1D(nn.Module):
        def __init__(self, in_codim, out_codim, dim1):
            super().__init__()
            self.conv = nn.Conv1d(int(in_codim), int(out_codim), 1)
            self.dim1 = int(dim1)

        def forward(self, x):
            return F.interpolate(self.conv(x), size=self.dim1, mode="linear", align_corners=True)

    class FNO1D(nn.Module):
        def __init__(self, in_codim, out_codim, modes1, dim1, Normalize=True, Non_Lin=True):
            super().__init__()
            self.conv = SpectralConv1d(in_codim, out_codim, int(dim1), int(modes1))
            self.w = PointwiseOp1D(in_codim, out_codim, int(dim1))
            self.normalize, self.non_lin = Normalize, Non_Lin
            if Normalize:
                self.normalize_layer = nn.InstanceNorm1d(int(out_codim), affine=True)

        def forward(self, x):
            x = self.conv(x) + self.w(x)
            if self.normalize:
                x = self.normalize_layer(x)
            return F.gelu(x) if self.non_lin else x

    class PhaseNO(nn.Module):
        def __init__(self, modes=24, width=48):
            super().__init__()
            self.modes1, self.width, self.padding = modes, width, 50
            self.fc0 = nn.Linear(6, width)
            self.fno0 = FNO1D(width, width, modes, 3000 + 100)
            self.gno0 = GNO(width)
            self.fno1 = FNO1D(width, width * 2, modes / 2, 750)
            self.gno1 = GNO(width * 2)
            self.fno2 = FNO1D(width * 2, width * 4, modes / 3, 200)
            self.gno3 = GNO(width * 4)
            self.fno4 = FNO1D(width * 8, width * 2, modes / 3, 750)
            self.gno4 = GNO(width * 2)
            self.fno5 = FNO1D(width * 4, width, modes / 2, 3000 + 100)
            self.gno5 = GNO(width)
            self.fno6 = FNO1D(width * 2, width, modes, 3000 + 100)
            self.fno7 = FNO1D(width, width, modes, 3000 + 100, Non_Lin=False)
            self.fc1 = nn.Linear(width, width * 2)
            self.fc2 = nn.Linear(width * 2, 2)

        def forward(self, x, edge_index):
            grid = torch.linspace(0, 1, x.shape[-1], device=x.device).view(1, 1, -1).expand(x.shape[0], 1, -1)
            x = F.pad(torch.cat((x, grid), dim=1), [self.padding, self.padding], mode="reflect")
            x = self.fc0(x.permute(0, 2, 1)).permute(0, 2, 1)
            x0 = self.fno0(x)
            x = self.gno0(x0, edge_index)
            x1 = self.fno1(x)
            x = self.gno1(x1, edge_index)
            x2 = self.fno2(x)
            x = self.gno3(x2, edge_index)
            x = torch.cat([x2, x], dim=1)
            x = self.fno4(x)
            x = self.gno4(x, edge_index)
            x = torch.cat([x1, x], dim=1)
            x = self.fno5(x)
            x = self.gno5(x, edge_index)
            x = torch.cat([x0, x], dim=1)
            x = self.fno7(self.fno6(x))[..., self.padding:-self.padding]
            return self.fc2(F.gelu(self.fc1(x.permute(0, 2, 1)))).permute(0, 2, 1)

    def conv_block(n_in, n_out, k, stride, padding, activation, dropout=0):
        return nn.Sequential(nn.Conv1d(n_in, n_out, k, stride=stride, padding=padding), activation,
                             nn.Dropout(p=dropout))

    class EdgeConv(nn.Module):
        def __init__(self, in_channels):
            super().__init__()
            act = nn.GELU()
            self.deconv1 = conv_block(in_channels * 2, in_channels * 2, 3, 1, 1, act, 0.1)
            self.deconv2 = conv_block(in_channels * 2, in_channels * 2, 3, 1, 1, act, 0.1)
            self.deconv3 = conv_block(in_channels * 2, in_channels, 3, 1, 1, act, 0.1)
            self.deconv4 = conv_block(in_channels, in_channels, 3, 1, 1, act, 0.1)
            self.deconv5 = conv_block(in_channels, in_channels, 3, 1, 1, act, 0.1)

        def forward(self, x, edge_index):
            src, dst = edge_index[0].long(), edge_index[1].long()
            msg = torch.cat([x[dst], x[src]], dim=1)
            msg = self.deconv5(self.deconv4(self.deconv3(self.deconv2(self.deconv1(msg)))))
            out = torch.full_like(x, float("-inf"))
            out.scatter_reduce_(0, dst.view(-1, 1, 1).expand_as(msg), msg, reduce="amax", include_self=True)
            return torch.where(torch.isinf(out), torch.zeros_like(out), out)

    class EdgePhaseNet(nn.Module):
        def __init__(self):
            super().__init__()
            eqt = sbm.EQTransformer(in_samples=6000, original_compatible="conservative")
            self.edgeconv1 = EdgeConv(16)
            for n in ["encoder", "res_cnn_stack", "bi_lstm_stack", "transformer_d0", "transformer_d",
                      "pick_lstms", "pick_attentions", "pick_decoders", "pick_convs", "dropout"]:
                setattr(self, n, getattr(eqt, n))

        def forward(self, x, edge_index):
            x = self.encoder(x)
            x = self.res_cnn_stack(x)
            x = self.bi_lstm_stack(x)
            x, _ = self.transformer_d0(x)
            x, _ = self.transformer_d(x)
            x = self.edgeconv1(x, edge_index)
            out = []
            for i in range(2):
                px = self.pick_lstms[i](x.permute(2, 0, 1))[0]
                px = self.dropout(px).permute(1, 2, 0)
                px, _ = self.pick_attentions[i](px)
                out.append(self.pick_convs[i](self.pick_decoders[i](px)))
            return torch.cat(out, 1)

    return PhaseNO, EdgePhaseNet


def load_ckpt(model, path):
    torch, _, _ = _torch()
    try:
        ck = torch.load(path, map_location="cpu", weights_only=True)
    except Exception:
        ck = torch.load(path, map_location="cpu", weights_only=False)   # fingerprint already verified
    sd = {k: v for k, v in ck["state_dict"].items() if not k.startswith("criterion.")}
    missing, unexpected = model.load_state_dict(sd, strict=False)
    missing = [k for k in missing if not k.endswith("num_batches_tracked")]
    if missing or unexpected:
        raise RuntimeError(f"The checkpoint does not fit the network. Missing: {missing[:10]}; "
                           f"unexpected: {unexpected[:10]}")
    return model


def load(name, device="auto"):
    torch, _, _ = _torch()
    PhaseNO, EdgePhaseNet = build_networks()
    net = PhaseNO() if name == "PhaseNO" else EdgePhaseNet()
    load_ckpt(net, fetch(name))
    dev = "cuda" if device == "cuda" or (device == "auto" and torch.cuda.is_available()) else "cpu"
    return net.to(dev).eval()


# ---------------------------------------------------------------- data to arrays

ENZ = [("E", "1"), ("N", "2"), ("Z",)]


def to_array(st, t0, n, stations):
    """[stations, 3 (E,N,Z), n] on a 100 Hz grid starting at t0; gaps are zero."""
    from obspy import UTCDateTime
    keep, arrs = [], []
    for sta in stations:
        s = st.select(station=sta)
        trs = [next((tr for tr in s if tr.stats.channel[-1] in opts), None) for opts in ENZ]
        if any(t is None for t in trs):
            continue
        a = np.zeros((3, n), np.float32)
        for c, tr in enumerate(trs):
            tr = tr.copy().trim(UTCDateTime(t0), UTCDateTime(t0 + (n - 1) / FS), pad=True, fill_value=0,
                                nearest_sample=True)
            d = np.asarray(np.ma.filled(tr.data, 0), np.float32)[:n]
            a[c, :len(d)] = d
        keep.append(sta)
        arrs.append(a)
    return keep, (np.stack(arrs) if arrs else None)


def run_windows(X, win, step, predict, nbatch):
    N, _, n = X.shape
    if n < win:
        return np.zeros((N, 2, n), np.float32)
    starts = list(range(0, n - win + 1, step))
    if starts[-1] + win < n:
        starts.append(n - win)
    acc = np.zeros((N, 2, n), np.float32)
    cnt = np.zeros(n, np.float32)
    for i in range(0, len(starts), nbatch):
        ss = starts[i:i + nbatch]
        out = predict(np.stack([X[:, :, s:s + win] for s in ss]))
        for s, o in zip(ss, out):
            acc[:, :, s:s + win] += o
            cnt[s:s + win] += 1
    return acc / np.maximum(cnt, 1)


def picks_from_prob(prob, stations, t0, a, b, thresh):
    """thresh: one value for both phases, or (P, S)."""
    from scipy.signal import find_peaks
    rows, dist = [], int(MIN_PICK_SEP_S * FS)
    pt, st = (thresh, thresh) if np.isscalar(thresh) else thresh
    for k, sta in enumerate(stations):
        for ph, lab in ((0, "P"), (1, "S")):
            idx, props = find_peaks(prob[k, ph], height=pt if ph == 0 else st, distance=dist)
            for i, h in zip(idx, props["peak_heights"]):
                t = t0 + i / FS
                if a <= t < b:
                    rows.append((sta, lab, t, float(h)))
    return rows


def _graph_stations(coords, st):
    have = {tr.stats.station for tr in st}
    return sorted(s for s in coords if s in have)


def pick_phaseno(net, st, coords, a, b, pad, thresh=None, windows=4):
    """st: demeaned, unfiltered 100 Hz stream for [a - pad, b + pad]. coords: {sta: (lat, lon, ...)}."""
    torch, _, _ = _torch()
    stations = _graph_stations(coords, st)
    if len(stations) < 2:
        return []
    lat_c = np.mean([coords[s][0] for s in stations])
    lon_c = np.mean([coords[s][1] for s in stations])
    t0 = a - pad
    n = int(round((b - a + 2 * pad) * FS))
    s_ = st.copy()
    s_.filter("highpass", freq=1.0)
    stations, X = to_array(s_, t0, n, stations)
    del s_
    if X is None or len(stations) < 2:
        return []
    # PhaseNO's own convention: a 2-degree box around the network centre, scaled to 0 to 1
    xy = np.array([[(coords[s][1] - (lon_c - 1)) / 2, (coords[s][0] - (lat_c - 1)) / 2] for s in stations],
                  np.float32)
    d = np.sqrt(((xy[:, None, :] - xy[None, :, :]) ** 2).sum(-1))
    i, j = np.nonzero(d <= phaseno_link_km(coords, stations) / 222)
    base = np.stack([i, j, xy[i, 0], xy[i, 1], xy[j, 0], xy[j, 1]]).astype(np.float32)
    dev = next(net.parameters()).device
    N = len(stations)

    def predict(w):
        B, _, _, W = w.shape
        w = (w - w.mean(-1, keepdims=True)) / (w.std(-1, keepdims=True) + 1e-6) / 10
        Xin = np.empty((B, N, 5, W), np.float32)
        Xin[:, :, :3] = w
        Xin[:, :, 3] = xy[None, :, 0, None]
        Xin[:, :, 4] = xy[None, :, 1, None]
        blocks = []
        for k in range(B):
            e = base.copy()
            e[0:2] += k * N
            blocks.append(e)
        edges = torch.tensor(np.concatenate(blocks, 1), device=dev)
        with torch.no_grad():
            y = torch.sigmoid(net(torch.from_numpy(Xin.reshape(B * N, 5, W)).to(dev), edges))
        return y.view(B, N, 2, W).cpu().numpy()

    prob = run_windows(X, 3000, 2000, predict, windows)
    return picks_from_prob(prob, stations, t0, a, b, AUTHOR_THRESH["PhaseNO"] if thresh is None else thresh)


def pick_edgephase(net, st, coords, a, b, pad, thresh=None, windows=4):
    torch, _, _ = _torch()
    from obspy.geodetics import locations2degrees
    stations = _graph_stations(coords, st)
    if len(stations) < 2:
        return []
    t0 = a - pad
    n = int(round((b - a + 2 * pad) * FS))
    s_ = st.copy()
    s_.filter("bandpass", freqmin=1.0, freqmax=45, corners=2, zerophase=True)
    s_.taper(max_percentage=0.001, type="cosine", max_length=2)
    stations, X = to_array(s_, t0, n, stations)
    del s_
    if X is None or len(stations) < 2:
        return []
    N = len(stations)
    d = np.array([[locations2degrees(coords[p][0], coords[p][1], coords[q][0], coords[q][1]) for q in stations]
                  for p in stations])
    i, j = np.nonzero(d < EDGEPHASE_DIS_DEG)
    base = np.stack([i, j])
    dev = next(net.parameters()).device

    def predict(w):
        B, _, _, W = w.shape
        w = w - w.mean(-1, keepdims=True)
        sd = w.std(-1, keepdims=True)
        sd[sd == 0] = 1
        w = (w / sd).astype(np.float32)
        edges = torch.tensor(np.concatenate([base + k * N for k in range(B)], 1), dtype=torch.long, device=dev)
        with torch.no_grad():
            y = torch.sigmoid(net(torch.from_numpy(w.reshape(B * N, 3, W)).to(dev), edges))
        return y.view(B, N, 2, W).cpu().numpy()

    prob = run_windows(X, 6000, 4200, predict, windows)
    return picks_from_prob(prob, stations, t0, a, b, AUTHOR_THRESH["EdgePhase"] if thresh is None else thresh)
