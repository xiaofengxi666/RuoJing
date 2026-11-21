"""Search the public AtomGit wiki at a fixed revision, without writing to storage."""
import base64
import hashlib
import json
import re
import threading
from urllib.parse import quote, urlsplit

from .knowledge_remote import Reader, _client, _sha
from .retrieval import rank

WIKI_URL = "https://atomgit.com/xiaofengxi/RuoJing-wiki"
API = "https://api.atomgit.com/api/v5/repos/xiaofengxi/RuoJing-wiki"
PLATFORMS = {"blender": "Blender", "unreal": "Unreal Engine", "cocos": "Cocos Creator", "godot": "Godot", "unity": "Unity"}
VERSIONS = {"blender": ("5.3", "4.5"), "unreal": ("5.8", "5.6", "5.4"), "cocos": ("4.0", "3.8", "2.4"),
            "godot": ("4.7", "4.6", "3.6"), "unity": ("6000.3", "6000.0", "2022.3")}
HOSTS = {"blender": {"docs.blender.org"}, "unreal": {"dev.epicgames.com"},
         "cocos": {"docs.cocos.com"}, "unity": {"docs.unity3d.com", "docs.unity.com"}, "godot": {"docs.godotengine.org"}}
_lock = threading.Lock()
_revision = ""
_indexes = {}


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
        docs.extend(part)
    if not docs:
        raise ValueError("云端 Wiki 索引格式异常")
    for doc in docs:
        if not isinstance(doc, dict) or not all(isinstance(doc.get(k), str) for k in ("title", "excerpt", "topic")):
            raise ValueError("云端 Wiki 条目格式异常")
        if "path" in doc:
            prefix = r"(?:knowledge/godot|wiki)" if platform == "godot" else f"engines/{platform}"
            if (not re.fullmatch(rf"{prefix}/(?:[\w@.+-]+/)*[\w@.+-]+\.md", doc["path"])
                    or any(p in {".", ".."} for p in doc["path"].split("/"))):
                raise ValueError("云端 Wiki 页面路径异常")
            doc["url"] = f"{WIKI_URL}/blob/{revision}/" + quote(doc["path"], safe="/@")
        else:
            url = urlsplit(doc["url"])
            if url.scheme != "https" or url.netloc not in HOSTS[platform]:
                raise ValueError("云端 Wiki 官方文档链接异常")
    return docs


def search(query, platform="godot", version=None):
    global _revision
    query = query.strip()
    if not query:
        raise ValueError("请输入游戏开发主题或 API 名称")
    if platform not in PLATFORMS:
        raise ValueError("请选择知识库支持的平台")
    version = version or VERSIONS[platform][0]
    if version not in VERSIONS[platform]:
        raise ValueError("请选择该平台已收录的文档版本")
    try:
        with _client() as client:
            reader = Reader(client, {}, lambda: None)
            revision = _sha(reader.get(API + "/branches/main")["commit"]["id"])
            with _lock:
                if _revision != revision:
                    _indexes.clear()
                    _revision = revision
                key = (platform, version)
                if key not in _indexes:
                    _indexes[key] = _load(reader, revision, platform, version)
                docs = _indexes[key]
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise RuntimeError("暂时无法读取 AtomGit 云端索引，请稍后重试或直接浏览 Wiki。") from error
    scores = rank(query, [f"{d['title']} {d['topic']} {d['excerpt']}" for d in docs])
    hits = sorted((i for i, score in enumerate(scores) if score > 0),
                  key=lambda i: (docs[i]["title"].casefold() != query.casefold(), -scores[i]))[:12]
    return {"revision": revision, "results": [
        {"title": docs[i]["title"], "url": docs[i]["url"],
         "excerpt": docs[i]["excerpt"] or docs[i]["topic"]} for i in hits
    ]}
