"""Local-only coverage and incremental embeddings. No API, shell or mutation tools."""
from __future__ import annotations

import argparse
import collections
import hashlib
import io
import json
import os
import sqlite3
import time
from pathlib import Path

from workflowy_importer.pkm_backup import digest, encode, index, private_directory, require, save
from workflowy_semantic_discover import display, embed, load_tokenizer

# Retrieval probes, not a taxonomy or a license to edit notes.
PROBES = {
    "action": "Un compito da svolgere, qualcosa che devo fare o ricordarmi di fare.",
    "waiting": "In attesa di una risposta, di una consegna o della conferma di qualcuno.",
    "calendar": "Una data, un appuntamento, un evento in giornata, un orario preciso.",
    "journal": "Oggi mi è successo qualcosa, diario personale, ricordi e pensieri.",
    "idea": "Un'idea da esplorare, una domanda, una possibilità o un desiderio futuro.",
    "decision": "Ho scelto questa soluzione per questi motivi, rispetto alle alternative.",
    "howto": "Istruzioni pratiche da riutilizzare, passaggi per risolvere un problema.",
    "source": "Risorsa da leggere, link, libro, articolo, documento di riferimento.",
    "technical": "Sviluppo software, progetto Git, programmazione, codice e configurazione del computer.",
    "conversation": "Messaggio, chat, scambio di domande e risposte, conversazione con una persona.",
    "assistant": "Prompt e risposte di un assistente di intelligenza artificiale.",
    "record": "Record strutturato, elenco di dati, registro di eventi o transazioni, misurazioni.",
    "everyday": "Organizzazione della vita quotidiana, casa, acquisti e commissioni.",
    "people": "Persone, famiglia, relazioni, amicizie e incontri.",
    "health": "Salute, visita medica, terapia, benessere, attività fisica.",
    "finance": "Fatture, denaro, contratti, documenti amministrativi e spese.",
    "media": "Video, foto, musica, cinema e contenuti multimediali.",
    "learning": "Studio, lettura, formazione, imparare una lingua o una competenza.",
    "misc": "Informazioni generiche, titolo breve, testo senza contesto.",
}


def windows(text, tokenizer, prefix="passage: "):
    """Split at word boundaries until every token fits the shared 96-token encoder."""
    text = text.strip()
    if not text:
        return
    full = prefix + text
    if len(full) < 4000 and len(tokenizer.encode(full).ids) <= 96:
        yield full
        return
    middle = len(text) // 2
    require(middle > 0, "Invalid token window")
    split = text.rfind(" ", middle // 2, middle + 1)
    if split <= 0:
        split = middle
    yield from windows(text[:split], tokenizer, prefix)
    yield from windows(text[split:], tokenizer, prefix)


def documents(rows, extracts):
    """No title length filters and no expansion of mirrors, including self-references."""
    for node in rows:
        key = node["id"]
        mirror = node["data"].get("mirror", {})
        if "origin_id" in mirror:
            continue
        parts = [display(node.get(k) or "") for k in ("name", "note")]
        evidence = extracts.get(key, {})
        if evidence.get("kind") == "pdf" or (
            evidence.get("kind") == "ocr" and evidence.get("score", 0) >= 60
        ):
            parts.append(evidence["text"])
        text = " ".join(x for x in parts if x).strip()
        if not text:
            # Includes link-only anchors, empty layout containers and file-only nodes.
            text = " ".join(x for x in (node.get("name"), node.get("note")) if x).strip()
        yield key, text


def model_id(model: Path):
    from importlib.metadata import version

    h = hashlib.sha256(b"workflowy-pkm-window-v1")
    tokenizer_version = version("tokenizers")
    if not tokenizer_version.startswith("0."):
        h.update(b"\0tokenizers\0" + tokenizer_version.encode())
    for f in ("tokenizer.json", "model_quantized.onnx"):
        with (model / f).open("rb") as stream:
            h.update(hashlib.file_digest(stream, "sha256").digest())
    return h.hexdigest()


def read_vectors(db, model, texts, threads):
    import numpy as np
    fingerprint = model_id(model)
    db.execute("CREATE TABLE IF NOT EXISTS embeddings (key TEXT PRIMARY KEY, vec BLOB, sha TEXT)")
    keys = {digest((fingerprint + text).encode()): text for text in texts}
    cached = {}
    for key in keys:
        row = db.execute("SELECT vec,sha FROM embeddings WHERE key=?", (key,)).fetchone()
        if row:
            require(digest(row[0]) == row[1], "Invalid vector checksum")
            cached[keys[key]] = np.frombuffer(row[0], dtype="<f4")
    missing = sorted((k for k in keys if keys[k] not in cached), key=lambda k: len(keys[k]))
    for offset in range(0, len(missing), 2048):
        batch = missing[offset:offset + 2048]
        vectors = embed([keys[k] for k in batch], model, batch_size=32, threads=threads)
        with db:
            for k, vector in zip(batch, vectors, strict=True):
                blob = vector.astype("<f4").tobytes()
                db.execute("INSERT INTO embeddings VALUES(?,?,?)", (k, blob, digest(blob)))
                cached[keys[k]] = vector
    require(all(v.shape == (384,) and np.isfinite(v).all() for v in cached.values()),
            "Unexpected embedding")
    return cached, len(missing), fingerprint


def normalized(v):
    import numpy as np
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-10)


def analyze(source: Path, cache: Path, report: Path, model: Path, extracts, threads):
    import numpy as np
    start = time.monotonic()
    rows = json.loads(source.read_text())["nodes"]
    by = index(rows)
    require(set(extracts) <= by.keys(), "Attachment outside snapshot")
    folder = private_directory(report)
    private_directory(cache.parent)
    require(not cache.is_symlink(), "Invalid vector cache")
    tokenizer = load_tokenizer(model, bounded=False)
    parts = {k: list(windows(text, tokenizer)) for k, text in documents(rows, extracts)}
    probes = {label: "query: " + query for label, query in PROBES.items()}
    texts = list(dict.fromkeys([*probes.values(), *(piece for seq in parts.values() for piece in seq)]))
    require(all(len(tokenizer.encode(t).ids) <= 96 for t in texts), "Truncated window")
    db = sqlite3.connect(cache)
    try:
        vectors, encoded, model_hash = read_vectors(db, model, texts, threads)
        require(db.execute("PRAGMA quick_check").fetchone() == ("ok",), "Vector cache corruption")
    finally:
        db.close()
    known = {key: normalized(np.mean([vectors[t] for t in seq], axis=0))
             for key, seq in parts.items() if seq}
    flags = collections.Counter()
    result = []
    kinds = []
    for n in rows:
        key = n["id"]
        mirror = n["data"].get("mirror", {})
        origin = mirror.get("origin_id", key)
        kind = "mirror" if "origin_id" in mirror else "text"
        if origin is None or origin not in by:
            kind = "unresolved_mirror"
            vec = np.zeros(384, np.float32)
        elif origin in known:
            vec = known[origin]
        else:
            ancestor = by[origin].get("parent_id")
            seen = set()
            while ancestor and ancestor not in known:
                require(ancestor in by and ancestor not in seen, "Broken ancestry")
                seen.add(ancestor)
                ancestor = by[ancestor].get("parent_id")
            kind = "context" if ancestor else "empty"
            vec = known[ancestor] if ancestor else np.zeros(384, np.float32)
        flags[kind] += 1
        kinds.append(kind)
        result.append(vec)
    buf = io.BytesIO()
    np.savez_compressed(buf, ids=np.array(list(by)), vectors=np.asarray(result),
                        kinds=np.asarray(kinds), probes=np.array(list(probes)),
                        probe_vectors=np.stack([vectors[t] for t in probes.values()]))
    save(folder / "vectors.npz", buf.getvalue())
    stats = {"nodes": len(by), "types": dict(flags), "windows": sum(map(len, parts.values())),
             "unique_windows_with_probes": len(texts), "computed": encoded,
             "max_node_windows": max(map(len, parts.values()), default=0),
             "elapsed_s": round(time.monotonic()-start, 3)}
    save(folder / "embedding.json", encode(dict(stats, model=model_hash,
         source=digest(source.read_bytes()), vectors=digest(buf.getvalue()),
         extracts=digest(encode(extracts)))))
    return stats


def main():
    os.umask(0o077)
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("export", type=Path)
    ap.add_argument("report", type=Path)
    ap.add_argument("--cache", type=Path, required=True)
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--extracts", type=Path)
    ap.add_argument("--threads", type=int, default=3, choices=range(1, 9))
    args = ap.parse_args()
    extracts = json.loads(args.extracts.read_text()) if args.extracts else {}
    print(json.dumps(analyze(args.export, args.cache, args.report, args.model, extracts, args.threads)))


if __name__ == "__main__":
    main()
