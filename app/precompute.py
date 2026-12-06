"""Pre-compute the app's preset views so they load instantly (data/processed/app_cache/).

Drives the real app headlessly, so cached requests match exactly what the app asks for:
every preset at default settings (all 8 markets, BASE curve, -2.5, 60 months, 40 runs),
with and without the calibration-range band. Re-run after any model or config change
(stale files are ignored automatically, since their keys include a model fingerprint).

Run:  python app/precompute.py
"""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = Path(__file__).with_name("streamlit_app.py")
CACHE = Path(__file__).resolve().parents[1] / "data" / "processed" / "app_cache"
PRESETS = ["a2", "baseline", "a1", "b", "c1", "c2"]

if __name__ == "__main__":
    os.environ["FIBERSIM_WRITE_CACHE"] = "1"
    shutil.rmtree(CACHE, ignore_errors=True)        # drop files from older model versions
    for preset in PRESETS:
        for show_range in (False, True):
            t = time.perf_counter()
            at = AppTest.from_file(str(APP), default_timeout=900)
            at.query_params["preset"] = preset
            at.run()
            if show_range:
                next(w for w in at.sidebar.toggle if w.label.startswith("Show calibration")).set_value(True).run()
            assert not at.exception, at.exception
            print(f"{preset:9s} range={show_range!s:5s} {time.perf_counter() - t:5.1f}s  "
                  + " | ".join(m.value for m in at.metric))
    files = list(CACHE.glob("*.parquet"))
    print(f"{len(files)} files, {sum(f.stat().st_size for f in files) / 1e6:.1f} MB in {CACHE}")
