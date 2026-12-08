#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PushUP RPG — генерация арта через локальный ComfyUI (HTTP API).

Только стандартная библиотека Python, ничего ставить не нужно.
Читает prompts.json и config.json рядом со скриптом, отправляет задания
в ComfyUI по одному, скачивает картинки в out/<категория>/<id>_v<N>.png.
Уже готовые файлы пропускаются, так что запуск можно прерывать и повторять.

Примеры:
  python generate_art.py                      # всё
  python generate_art.py --only items         # одна категория (brand, ui, items, backgrounds)
  python generate_art.py --id app_icon    # один ассет
  python generate_art.py --variants 4         # по 4 варианта на ассет
  python generate_art.py --list               # показать список и выйти
  python generate_art.py --dry                # собрать задания, ничего не отправлять
"""
import argparse, copy, hashlib, json, os, sys, time, urllib.error, urllib.parse, urllib.request, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
# локальный ComfyUI не должен идти через системный прокси Windows
urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({})))


def load(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return json.load(f)


# ---------- воркфлоу ----------
def default_workflow(cfg):
    """Простой txt2img для SDXL/SD1.5: checkpoint → 2× CLIPTextEncode → KSampler → VAEDecode → SaveImage."""
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": cfg["checkpoint"]}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["1", 1]}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["1", 1]}},
        "4": {"class_type": "EmptyLatentImage", "inputs": {"width": 1024, "height": 1024, "batch_size": 1}},
        "5": {"class_type": "KSampler", "inputs": {
            "model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0], "latent_image": ["4", 0],
            "seed": 0, "steps": cfg["steps"], "cfg": cfg["cfg"], "sampler_name": cfg["sampler"],
            "scheduler": cfg["scheduler"], "denoise": 1.0}},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": "pushup"}},
    }


SAMPLERS = ("KSampler", "KSamplerAdvanced", "SamplerCustom", "SamplerCustomAdvanced")
LATENTS = ("EmptyLatentImage", "EmptySD3LatentImage", "EmptyHunyuanLatentVideo", "EmptyFluxLatentImage")


def find_text_nodes(wf):
    """Определяет, какие узлы — позитивный и негативный промпт, по связям сэмплера.
    Поддерживает KSampler, SamplerCustom(Advanced) с CFGGuider/BasicGuider, Flux-цепочки через FluxGuidance."""
    pos, neg = set(), set()

    def trace(link, bucket, depth=0):
        if not isinstance(link, list) or depth > 6:
            return
        nid = str(link[0]); node = wf.get(nid)
        if not node:
            return
        ct = node.get("class_type", "")
        if ct.startswith("CLIPTextEncode"):
            bucket.add(nid); return
        for k, v in node.get("inputs", {}).items():
            if isinstance(v, list) and k in ("conditioning", "positive", "negative", "conditioning_1", "conditioning_2", "cond"):
                trace(v, bucket if k != "negative" else neg, depth + 1)

    for nid, node in wf.items():
        ct = node.get("class_type", ""); inp = node.get("inputs", {})
        if ct in SAMPLERS or ct.endswith("Guider"):
            if "positive" in inp: trace(inp["positive"], pos)
            if "negative" in inp: trace(inp["negative"], neg)
            if "conditioning" in inp: trace(inp["conditioning"], pos)
            if "guider" in inp and isinstance(inp["guider"], list):
                g = wf.get(str(inp["guider"][0]), {}).get("inputs", {})
                if "positive" in g: trace(g["positive"], pos)
                if "negative" in g: trace(g["negative"], neg)
                if "conditioning" in g: trace(g["conditioning"], pos)
    neg -= pos
    return pos, neg


def set_text(node, text):
    inp = node["inputs"]
    hit = False
    for k in ("text", "clip_l", "t5xxl", "text_g", "text_l", "prompt"):
        if k in inp and not isinstance(inp[k], list):
            inp[k] = text; hit = True
    return hit


def patch_workflow(wf, pos_text, neg_text, w, h, seed, prefix):
    wf = copy.deepcopy(wf)
    pos, neg = find_text_nodes(wf)
    if not pos:
        raise SystemExit("В воркфлоу не нашёл узел позитивного промпта (CLIPTextEncode…), проверь workflow в config.json.")
    for nid in pos: set_text(wf[nid], pos_text)
    for nid in neg: set_text(wf[nid], neg_text)
    for node in wf.values():
        ct = node.get("class_type", ""); inp = node.get("inputs", {})
        if ct in LATENTS or (ct.startswith("Empty") and "width" in inp):
            if "width" in inp: inp["width"] = w
            if "height" in inp: inp["height"] = h
            if "batch_size" in inp: inp["batch_size"] = 1
        if "seed" in inp and not isinstance(inp["seed"], list): inp["seed"] = seed
        if "noise_seed" in inp and not isinstance(inp["noise_seed"], list): inp["noise_seed"] = seed
        if ct == "SaveImage": inp["filename_prefix"] = prefix
        if ct in ("ModelSamplingFlux",) and "width" in inp:
            inp["width"] = w; inp["height"] = h
    return wf


# ---------- ComfyUI API ----------
def api(base, path, data=None, raw=False, timeout=60):
    url = base.rstrip("/") + path
    req = urllib.request.Request(url, data=json.dumps(data).encode("utf-8") if data is not None else None,
                                 headers={"Content-Type": "application/json"} if data is not None else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read()
    return body if raw else json.loads(body.decode("utf-8"))


def run_job(base, wf, client_id, timeout_s):
    try:
        res = api(base, "/prompt", {"prompt": wf, "client_id": client_id})
    except urllib.error.HTTPError as e:
        raise RuntimeError("ComfyUI отклонил задание: " + e.read().decode("utf-8", "replace")[:800])
    pid = res["prompt_id"]
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        time.sleep(1.5)
        hist = api(base, "/history/" + pid)
        if pid in hist:
            entry = hist[pid]
            st = entry.get("status", {})
            if st.get("status_str") == "error":
                raise RuntimeError("Ошибка в ComfyUI: " + json.dumps(st.get("messages", []), ensure_ascii=False)[:800])
            imgs = []
            for out in entry.get("outputs", {}).values():
                imgs += out.get("images", [])
            if imgs:
                return imgs
            if st.get("completed"):
                raise RuntimeError("Задание завершилось без картинок (в воркфлоу нет SaveImage?)")
    raise RuntimeError("Таймаут ожидания %d с" % timeout_s)


def download(base, img, dest):
    q = urllib.parse.urlencode({"filename": img["filename"], "subfolder": img.get("subfolder", ""), "type": img.get("type", "output")})
    data = api(base, "/view?" + q, raw=True, timeout=120)
    tmp = dest + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, dest)


def stable_seed(s, base):
    return (int(hashlib.md5(s.encode("utf-8")).hexdigest()[:8], 16) + base) % (2 ** 32)


# ---------- main ----------
def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="Генерация арта PushUP RPG в ComfyUI")
    ap.add_argument("--only", help="категория или несколько через запятую")
    ap.add_argument("--id", help="id ассета или несколько через запятую")
    ap.add_argument("--variants", type=int, help="вариантов на ассет (по умолчанию из config.json)")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--dry", action="store_true", help="ничего не отправлять, сохранить задания в out/_dry")
    ap.add_argument("--force", action="store_true", help="перегенерировать даже готовые файлы")
    a = ap.parse_args()

    cfg = load("config.json"); P = load("prompts.json")
    assets = P["assets"]
    if a.only:
        cats = set(x.strip() for x in a.only.split(","))
        assets = [x for x in assets if x["category"] in cats]
    if a.id:
        ids = set(x.strip() for x in a.id.split(","))
        assets = [x for x in assets if x["id"] in ids]
    if a.list:
        for x in assets: print("%-12s %-18s %s" % (x["category"], x["id"], x["name_ru"]))
        print("Всего:", len(assets)); return
    if not assets:
        print("Нечего генерировать: проверь --only / --id"); return

    variants = a.variants or cfg.get("variants", 2)
    base = cfg.get("comfy_url", "http://127.0.0.1:8188")
    out_root = os.path.join(HERE, cfg.get("out_dir", "out"))

    if cfg.get("workflow"):
        wf_path = cfg["workflow"] if os.path.isabs(cfg["workflow"]) else os.path.join(HERE, cfg["workflow"])
        with open(wf_path, encoding="utf-8") as f:
            wf0 = json.load(f)
        if "nodes" in wf0 and "links" in wf0:
            raise SystemExit("Это воркфлоу в обычном формате. В ComfyUI включи Dev mode и сохрани через «Save (API Format)» / «Export (API)».")
        print("Воркфлоу:", wf_path)
    else:
        wf0 = None
    if not a.dry:
        try:
            api(base, "/system_stats", timeout=5)
        except Exception as e:
            raise SystemExit("ComfyUI не отвечает по адресу %s (%s). Запусти ComfyUI и повтори." % (base, e))

    if not cfg.get("workflow"):
        if not a.dry:
            try:
                info = api(base, "/object_info/CheckpointLoaderSimple")
                ckpts = info["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"][0]
            except Exception:
                ckpts = []
            if cfg.get("checkpoint", "auto") == "auto" or (ckpts and cfg["checkpoint"] not in ckpts):
                if not ckpts:
                    raise SystemExit("В ComfyUI не нашёл ни одного чекпоинта в models/checkpoints. Укажи workflow в config.json.")
                if cfg.get("checkpoint", "auto") != "auto":
                    print("Чекпоинта", cfg["checkpoint"], "нет в ComfyUI.")
                print("Доступные чекпоинты:\n  " + "\n  ".join(ckpts))
                bad = ("pixel", "lora", "lcm", "turbo", "lightning", "inpaint", "refiner", "vae")
                good = [c for c in ckpts if not any(x in c.lower() for x in bad)] or ckpts
                pref = [c for c in good if "xl" in c.lower()] or good
                cfg["checkpoint"] = pref[0]
                print("Беру:", cfg["checkpoint"], "(поменяй \"checkpoint\" в config.json, если нужен другой)")
        wf0 = default_workflow(cfg)
        print("Воркфлоу: встроенный txt2img, чекпоинт", cfg["checkpoint"])

    style, neg = cfg.get("style_override") or P["style"], P["negative"]
    extra_pos, extra_neg = cfg.get("prompt_suffix", ""), cfg.get("negative_suffix", "")
    client_id = str(uuid.uuid4())
    total = len(assets) * variants; done = skipped = failed = 0
    manifest_path = os.path.join(out_root, "manifest.json")
    os.makedirs(out_root, exist_ok=True)
    manifest = {}
    if os.path.exists(manifest_path):
        try:
            with open(manifest_path, encoding="utf-8") as f: manifest = json.load(f)
        except Exception: manifest = {}
    t_start = time.time()

    for x in assets:
        w, h = P["sizes"][x["kind"]]
        if x["kind"] == "texture":
            pos_text = x["prompt"] + ", realistic texture, muted palette, highly detailed"
        else:
            pos_text = x["prompt"] + ", " + style
        if extra_pos: pos_text += ", " + extra_pos
        neg_text = neg + (", " + extra_neg if extra_neg else "")
        folder = os.path.join(out_root, x["category"]); os.makedirs(folder, exist_ok=True)
        for v in range(1, variants + 1):
            dest = os.path.join(folder, "%s_v%d.png" % (x["id"], v))
            n = done + skipped + failed + 1
            if os.path.exists(dest) and not a.force:
                skipped += 1; continue
            seed = stable_seed(x["id"] + ":" + str(v), cfg.get("seed_base", 0))
            wf = patch_workflow(wf0, pos_text, neg_text, w, h, seed, "pushup/%s/%s_v%d" % (x["category"], x["id"], v))
            if a.dry:
                os.makedirs(os.path.join(out_root, "_dry"), exist_ok=True)
                with open(os.path.join(out_root, "_dry", "%s_v%d.json" % (x["id"], v)), "w", encoding="utf-8") as f:
                    json.dump(wf, f, ensure_ascii=False, indent=1)
                done += 1; continue
            print("[%d/%d] %s — %s, вариант %d (%dx%d, seed %d) ..." % (n, total, x["id"], x["name_ru"], v, w, h, seed), flush=True)
            try:
                t0 = time.time()
                imgs = run_job(base, wf, client_id, cfg.get("timeout_s", 600))
                download(base, imgs[0], dest)
                done += 1
                manifest["%s_v%d" % (x["id"], v)] = {"file": os.path.relpath(dest, out_root).replace("\\", "/"), "category": x["category"],
                    "id": x["id"], "name_ru": x["name_ru"], "seed": seed, "w": w, "h": h, "prompt": pos_text}
                with open(manifest_path, "w", encoding="utf-8") as f:
                    json.dump(manifest, f, ensure_ascii=False, indent=1)
                print("    готово за %.0f с → %s" % (time.time() - t0, os.path.relpath(dest, HERE)), flush=True)
            except Exception as e:
                failed += 1
                print("    ОШИБКА:", e, flush=True)
                if failed >= 3 and done == 0:
                    raise SystemExit("Три ошибки подряд в самом начале — останавливаюсь. Проверь чекпоинт в config.json и консоль ComfyUI. «Could not detect model type» значит, что файл в checkpoints — не полноценная модель (часто это LoRA).")

    print("\nИтого: сгенерировано %d, пропущено готовых %d, ошибок %d, %.1f мин." % (done, skipped, failed, (time.time() - t_start) / 60))
    print("Картинки:", out_root)


if __name__ == "__main__":
    main()
