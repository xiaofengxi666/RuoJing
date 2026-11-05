"""Read committed generated assets without mistaking a partial batch for completion."""
from .storage import content_revision


def committed_results(storage, pid, kind, provider, generation, *, partial=False):
    if not generation or not generation.recovering or not generation.final_task:
        return []
    results, counts = {}, set()
    for asset in storage.list_assets(pid):
        meta = asset.get("meta", {})
        if (asset["kind"] != kind or asset.get("source") != provider
                or meta.get("provider_task_id") != generation.final_task
                or meta.get("provider_generation_fingerprint") != generation.fingerprint):
            continue
        # Only legacy 3D assets predate batch metadata and are known singletons.
        count = meta.get("provider_result_count", 1 if kind == "model" else None)
        index = meta.get("provider_result_index", 0 if kind == "model" else None)
        if type(count) is not int or count < 1 or (kind != "image" and count != 1):
            continue
        if type(index) is not int or not 0 <= index < count:
            continue
        checksum = meta.get("provider_result_sha256") or (meta.get("provider_glb_sha256") if kind == "model" else None)
        try:
            path = storage.asset_path(pid, asset)
            if not checksum or not path.is_file() or content_revision(path.read_bytes()) != checksum:
                continue
        except OSError:
            continue
        counts.add(count)
        results.setdefault(index, asset)
    if len(counts) != 1 or (not partial and len(results) != next(iter(counts))):
        return []
    return [results[index] for index in sorted(results)]
