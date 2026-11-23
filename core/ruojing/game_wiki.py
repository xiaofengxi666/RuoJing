"""Search the public AtomGit wiki at a fixed revision."""
import base64
import hashlib
import json
import re
import threading
import time
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

from . import knowledge_remote
from .knowledge_remote import Reader, _sha
from .retrieval import rank
from .storage import _atomic_write

WIKI_URL = "https://atomgit.com/xiaofengxi/RuoJing-wiki"
API = "https://api.atomgit.com/api/v5/repos/xiaofengxi/RuoJing-wiki"
PLATFORMS = {"blender": "Blender", "unreal": "Unreal Engine", "cocos": "Cocos Creator", "godot": "Godot", "unity": "Unity"}
VERSIONS = {"blender": ("5.3", "4.5"), "unreal": ("5.8", "5.6", "5.4"), "cocos": ("4.0", "3.8", "2.4"),
            "godot": ("4.7", "4.6", "3.6"), "unity": ("6000.3", "6000.0", "2022.3")}
HOSTS = {"blender": {"docs.blender.org"}, "unreal": {"dev.epicgames.com"},
         "cocos": {"docs.cocos.com"}, "unity": {"docs.unity3d.com", "docs.unity.com"}, "godot": {"docs.godotengine.org"}}
_lock = threading.Lock()
_head = ("", 0.0)
HEAD_CACHE_SECONDS = 60
UNAVAILABLE = "暂时无法读取 AtomGit 云端索引，请稍后重试或直接浏览 Wiki。"


def _client():
    return knowledge_remote._client()


def resolve_revision(*, max_age=0):
    """Freeze the latest known commit. Only settings-page searches reuse a fresh branch lookup."""
    global _head
    started = time.monotonic()
    with _lock:
        if max_age and _head[0] and started - _head[1] < max_age:
            return _head[0]
    try:
        with _client() as client:
            reader = Reader(client, {}, lambda: None)
            revision = _sha(reader.get(API + "/branches/main")["commit"]["id"]).lower()
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        with _lock:
            if _head[0]:
                return _head[0]
        raise RuntimeError(UNAVAILABLE) from error
    with _lock:
        if started >= _head[1]:
            _head = (revision, started)
    return revision


def _official_url(value, platform, version):
    url = urlsplit(value)
    if url.scheme != "https" or url.netloc not in HOSTS[platform]:
        raise ValueError("云端 Wiki 官方文档链接异常")
    # Preserve explicit release and package links supplied by the index. Resolve
    # moving aliases using the documentation host's own versioned URL scheme.
    path = url.path
    if platform == "godot":
        path = re.sub(r"^(/[\w-]+/)(?:stable|latest|master|\d+\.x)(?=/|$)", rf"\g<1>{version}", path)
    elif platform == "blender":
        path = re.sub(r"^(/(?:manual/[\w-]+|api)/)(?:latest|current|dev)(?=/|$)", rf"\g<1>{version}", path)
    elif platform == "cocos":
        path = re.sub(r"^/creator/(?:latest/)?(?=(?:manual|api)(?:/|$))", f"/creator/{version}/", path)
    elif platform == "unity" and url.netloc == "docs.unity3d.com":
        path = re.sub(r"^/(?=(?:Manual|ScriptReference)/)", f"/{version}/Documentation/", path)
        path = re.sub(r"^(/[\w-]+/)current/(?=(?:Manual|ScriptReference)/)", rf"\g<1>{version}/", path)
    elif platform == "unreal" and path.startswith("/documentation/"):
        params = parse_qsl(url.query, keep_blank_values=True)
        if not any(k == "application_version" and re.fullmatch(r"\d+\.\d+", v) for k, v in params):
            params = [(k, v) for k, v in params if k != "application_version"]
            return url._replace(query=urlencode([*params, ("application_version", version)])).geturl()
    return url._replace(path=path).geturl()


def _json_file(reader, revision, path):
    file = reader.get(API + "/contents/" + path, params={"ref": revision}, limit=2 * 1024 * 1024)
    if file.get("type") != "file" or file.get("encoding") != "base64" or file.get("path") != path:
        raise ValueError("云端 Wiki 索引格式异常")
    raw = base64.b64decode("".join(file["content"].split()), validate=True)
    blob = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
    if blob != file.get("sha"):
        raise ValueError("云端 Wiki 索引校验失败")
    return json.loads(raw)


def _load(reader, revision, platform, version):
    directory = f"search/{platform}"
    if version != VERSIONS[platform][0]:
        directory += "/" + version
    paths = ["search/index.json"]
    if directory != "search/godot":
        paths = _json_file(reader, revision, directory + "/manifest.json")
        if (not isinstance(paths, list) or not 1 <= len(paths) <= 64 or len(set(paths)) != len(paths)
                or not all(re.fullmatch(re.escape(directory) + r"/[0-9]+\.json", p) for p in paths)):
            raise ValueError("云端 Wiki 分卷目录异常")
    docs = []
    for path in paths:
        part = _json_file(reader, revision, path)
        if not isinstance(part, list) or len(part) > 10000:
            raise ValueError("云端 Wiki 索引格式异常")
        # Some publishers (e.g. Unity Services) have no release-specific
        # page URL. The verified index is the immutable source for the excerpt.
        index_url = f"{WIKI_URL}/blob/{revision}/{path}"
        for doc in part:
            if not isinstance(doc, dict):
                raise ValueError("云端 Wiki 条目格式异常")
            doc["index_url"] = index_url
            docs.append(doc)
    if not docs:
        raise ValueError("云端 Wiki 索引格式异常")
    for doc in docs:
        if not all(isinstance(doc.get(k), str) for k in ("title", "excerpt", "topic")):
            raise ValueError("云端 Wiki 条目格式异常")
        if "path" in doc:
            prefix = r"(?:knowledge/godot|wiki)" if platform == "godot" else f"engines/{platform}"
            if (not re.fullmatch(rf"{prefix}/(?:[\w@.+-]+/)*[\w@.+-]+\.md", doc["path"])
                    or any(p in {".", ".."} for p in doc["path"].split("/"))):
                raise ValueError("云端 Wiki 页面路径异常")
            doc["url"] = f"{WIKI_URL}/blob/{revision}/" + quote(doc["path"], safe="/@")
        else:
            doc["url"] = _official_url(doc["url"], platform, version)
    return docs


@lru_cache(maxsize=24)
def _index(revision, platform, version):
    # lru_cache synchronizes cache access but runs misses outside its lock.
    # Old and new task snapshots can therefore coexist across branch updates.
    with _client() as client:
        return _load(Reader(client, {}, lambda: None), revision, platform, version)


@lru_cache(maxsize=24)
def _task_index(revision, platform, version, cache_dir):
    path = Path(cache_dir) / revision / platform / (version + ".cache")
    identity = f"wiki-v1/{revision}/{platform}/{version}\n".encode("ascii")
    if path.is_file():
        try:
            digest, payload = path.read_bytes().split(b"\n", 1)
            if hashlib.sha256(identity + payload).hexdigest().encode("ascii") == digest:
                return json.loads(payload)
        except (OSError, ValueError):
            pass
    docs = _index(revision, platform, version)
    payload = json.dumps(docs, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    try:
        _atomic_write(path, hashlib.sha256(identity + payload).hexdigest().encode("ascii") + b"\n" + payload)
    except OSError:
        pass  # The verified in-memory result is still usable on a read-only volume.
    return docs


def search(query, platform="godot", version=None, *, revision=None, cache_dir=None):
    query = query.strip()
    if not query:
        raise ValueError("请输入游戏开发主题或 API 名称")
    if platform not in PLATFORMS:
        raise ValueError("请选择知识库支持的平台")
    version = version or VERSIONS[platform][0]
    if version not in VERSIONS[platform]:
        raise ValueError("请选择该平台已收录的文档版本")
    revision = resolve_revision(max_age=HEAD_CACHE_SECONDS) if revision is None else _sha(revision).lower()
    try:
        docs = (_task_index(revision, platform, version, cache_dir) if cache_dir is not None
                else _index(revision, platform, version))
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise RuntimeError(UNAVAILABLE) from error
    scores = rank(query, [f"{d['title']} {d['topic']} {d['excerpt']}" for d in docs])
    hits = sorted((i for i, score in enumerate(scores) if score > 0),
                  key=lambda i: (docs[i]["title"].casefold() != query.casefold(), -scores[i]))[:12]
    return {"revision": revision, "platform": platform, "version": version, "results": [
        {"title": docs[i]["title"], "url": docs[i]["url"], "index_url": docs[i]["index_url"],
         "excerpt": docs[i]["excerpt"] or docs[i]["topic"]} for i in hits
    ]}
