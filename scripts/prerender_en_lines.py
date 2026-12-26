"""Run from dronedesk with .venv:  .venv/Scripts/python.exe scripts/prerender_en_lines.py

Every English line Uzi says, command replies first: the catalog's fixed English, the stock replies, then her own lines."""
from pathlib import Path
import hashlib, json, re, sys
sys.path.insert(0, ".")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from dronedesk import i18n
from dronedesk.i18n_en import CATALOG
from dronedesk.voicelines import lines_for
from prerender_voices import REPLIES
i18n._state["lang"] = "en"
def walk(x, out):
    if isinstance(x, str): out.append(x)
    elif isinstance(x, dict):
        for v in x.values(): walk(v, out)
    elif isinstance(x, (list, tuple, set)):
        for v in x: walk(v, out)
stock = [i18n.localize(r) for r in REPLIES]  # the short replies of everyday commands: said most
catalog = [e for _, e in CATALOG if isinstance(e, str)]  # every fixed English sentence; many are rare errors
own = []; import os; CHAR = os.environ.get("DRONEDESK_CHAR", "uzi"); walk(lines_for(CHAR, "en"), own)
from dronedesk.voicelines.v3 import fixed
part_f = fixed("en")  # the fixed sentences of docs/V3_PLAN.md Part F ("always", the journal, watches): T(ru, en), not in CATALOG
texts = []
for s in dict.fromkeys(stock + own + part_f + catalog):  # in the order they are worth having first: a night may not be enough
    if "{label}" in s:
        texts += [s.replace("{label}", l) for l in ("YouTube", "Telegram", "browser")]
    elif "{where}" in s:
        texts += [s.replace("{where}", ""), s.replace("{where}", " on YouTube")]
    elif s:
        texts.append(s)
texts = [re.sub(r"\s+", " ", t).strip() for t in dict.fromkeys(texts)]
texts = list(dict.fromkeys(t for t in texts if re.search(r"[A-Za-z]", t)))
key = lambda t: hashlib.sha1(f"{t}|en|1.00".encode("utf-8")).hexdigest()
json.dump([{"key": key(t), "text": t} for t in texts], open(f"models/voices/{CHAR}/lines_en/lines.json", "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
print(len(texts), "lines,", sum(map(len, texts)), "chars")
