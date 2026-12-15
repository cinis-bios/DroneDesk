"""Voice conversion with an RVC model, kept loaded. RUNS ONLY INSIDE .venv-rvc (torch, faiss, infer-rvc-python).

DroneDesk's own environment never imports this: it talks to scripts/rvc_worker.py, which does. The
conversion turns Piper's speech into the same words in another voice (here: Uzi Doorman, Russian
dub). Nothing leaves the machine; models are read from models/rvc.

infer-rvc-python was written for one-shot files: it reloads the model on every call and shells
out to ffmpeg. This module loads everything once and replaces the ffmpeg step with soundfile.
"""

from __future__ import annotations

import os
import tempfile
import warnings

import numpy as np

warnings.filterwarnings("ignore")


# infer-rvc-python pads every phrase with 1 s of mirrored audio on both sides when running on a CPU and
# pushes all of it through the voice network, so even "Готово." costs ~2 s extra. Measured on this laptop
# (11.4 s answer / 2.1 s / 0.8 s phrase): 13.6 / 4.4 / 3.2 s with 1 s padding vs 8.7 / 2.0 / 1.0 s with 0.15 s,
# at a spectral difference (0.75) close to the model's own run-to-run noise (0.45). 0.2 s is kept for safety.
PAD_SECONDS = 0.2


class RvcEngine:
    def __init__(self, folder: str, pitch: int = 3, f0: str = "rmvpe", index_rate: float = 0.5, threads: int = 4,
                 pad: float = PAD_SECONDS, device: str = "auto") -> None:
        import faiss
        import infer_rvc_python.main as rvc
        import soundfile as sf
        import soxr
        import torch

        torch.set_num_threads(threads)
        self.sf, self.soxr, self.torch = sf, soxr, torch

        def load_audio(file, sr):  # replaces the ffmpeg call inside the package
            x, rate = sf.read(file, dtype="float32", always_2d=True)
            x = x.mean(axis=1)
            return (soxr.resample(x, rate, sr) if rate != sr else x).astype(np.float32)

        rvc.load_audio = load_audio
        models = os.path.join(folder, "..")
        if os.path.basename(os.path.normpath(models)) == "en":  # models/rvc/en/<id>: the shared HuBERT and RMVPE are in models/rvc
            models = os.path.join(models, "..")
        model_file = next(f for f in os.listdir(folder) if f.endswith(".pth"))
        index_file = next((f for f in os.listdir(folder) if f.endswith(".index")), "")

        on_cpu = device == "cpu" or not torch.cuda.is_available()
        self.device = "cpu" if on_cpu else "cuda"
        self.loader = rvc.BaseLoader(only_cpu=on_cpu, hubert_path=os.path.join(models, "hubert_base"),
                                     rmvpe_path=os.path.join(models, "rmvpe.pt"))
        self.loader.hu_bert_model = rvc.load_hu_bert(self.loader.config, self.loader.hubert_path)
        self.loader._load_rmvpe()
        (self.n_spk, self.tgt_sr, self.net_g, self.pipe, self.cpt, self.version) = rvc.load_trained_model(
            os.path.join(folder, model_file), self.loader.config)
        self.pipe.model_rmvpe = self.loader.model_pitch_estimator
        window = 160  # samples per pitch frame at 16 kHz; padding must be a whole number of frames
        self.pipe.t_pad = int(round(16000 * pad / window)) * window
        self.pipe.t_pad2 = self.pipe.t_pad * 2
        self.pipe.t_pad_tgt = int(self.pipe.t_pad * self.tgt_sr / 16000)
        self.if_f0 = self.cpt.get("f0", 1)
        self.index = self.big_npy = None
        if index_file and index_rate:
            self.index = faiss.read_index(os.path.join(folder, index_file))
            self.big_npy = self.index.reconstruct_n(0, self.index.ntotal) if self.index.ntotal else None
            if self.big_npy is None:
                self.index = None
        self.index_rate = index_rate if self.index is not None else 0
        self.params = {"file_model": model_file, "pitch_algo": f0, "pitch_lvl": int(pitch), "file_index": index_file,
                       "index_influence": self.index_rate, "respiration_median_filtering": 3, "envelope_ratio": 0.25,
                       "consonant_breath_protection": 0.33, "resample_sr": 0, "file_pitch_algo": "", "result": []}
        self.loader.model_config["voice"] = self.params
        self.tmp = tempfile.mkdtemp(prefix="dronedesk_rvc_")

    def convert(self, audio: np.ndarray, rate: int, out_rate: int = 24000) -> np.ndarray:
        """float32 mono speech in, float32 mono speech out at `out_rate`."""
        source = os.path.join(self.tmp, "in.wav")
        self.sf.write(source, audio.astype(np.float32), rate)
        self.params["result"].clear()
        self.loader.output_list = []
        self.loader.infer("voice", self.params, self.n_spk, self.tgt_sr, self.net_g, self.pipe, self.cpt, self.version,
                          self.if_f0, self.index_rate, self.index, self.big_npy, None, source, False, "wav")
        result = os.path.join(self.tmp, "in_edited.wav")
        out, sr = self.sf.read(result, dtype="float32", always_2d=True)
        out = out.mean(axis=1)
        for path in (source, result):
            try:
                os.remove(path)
            except OSError:
                pass
        return (self.soxr.resample(out, sr, out_rate) if sr != out_rate else out).astype(np.float32)
