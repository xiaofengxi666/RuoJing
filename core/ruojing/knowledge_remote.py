"""Bounded, read-only adapters for explicitly configured public knowledge sources."""
import base64
import hashlib
import json
import re
import time
from html.parser import HTMLParser
from pathlib import PurePosixPath
from urllib.parse import quote, urljoin, urlsplit

import httpx

MAX_FILE_BYTES = 512 * 1024
MAX_FILES = 200
SKIP = {"node_modules", "dist", "build", "__pycache__", "venv"}


def _url(value, host):
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or parsed.netloc.lower() != host or parsed.username
            or parsed.password or parsed.fragment):
        raise ValueError(f"请使用 https://{host} 上的链接，不含账号或片段")
    return parsed


def normalize_config(config):
    """Canonical URLs also keep credentials out of saved provenance and errors."""
    provider = config.get("provider", "local")
    config.setdefault('author_url', '')
    config.setdefault('max_articles', 20)
    config.setdefault('app_id', '')
    config.setdefault('app_secret', '')
    if provider != 'juejin':
        config['author_url'] = ''
    if provider in {"github", "atomgit"}:
        host = "github.com" if provider == "github" else "atomgit.com"
        parsed = _url(config["url"], host)
        path = parsed.path.strip("/").removesuffix(".git")
        if parsed.query or not re.fullmatch(r"[\w.-]+/[\w.-]+", path, re.ASCII) or any(p in {".", ".."} for p in path.split("/")):
            raise ValueError("请输入仓库首页链接，例如 https://github.com/owner/repo")
        config["url"] = f"https://{host}/{path}"
        ref = config["ref"]
        if any(ord(c) < 32 for c in ref) or any(c in ref for c in "\\?#") or ".." in ref:
            raise ValueError("分支或提交版本无效")
        if provider == "atomgit" and not ref:
            raise ValueError("AtomGit 请填写实际分支名，例如 main 或 master")
        subdir = config["subdir"].strip("/")
        if subdir and ("\\" in subdir or any(p in {"", ".", ".."} for p in subdir.split("/")) or any(ord(c) < 32 for c in subdir)):
            raise ValueError("资料子目录须为仓库内的相对路径")
        config.update(subdir=subdir, root_dir="", article_urls=[])
    elif provider == "juejin":
        urls = []
        if config['author_url']:
            author = _url(config['author_url'], 'juejin.cn')
            if not re.fullmatch(r'/user/[0-9]{5,30}(?:/posts)?/?', author.path) or author.query:
                raise ValueError('请输入掘金作者主页链接 https://juejin.cn/user/用户编号/posts')
            if config['article_urls']:
                raise ValueError('掘金作者主页与指定文章请选择其中一种')
            config['author_url'] = 'https://juejin.cn' + author.path.rstrip('/').removesuffix('/posts') + '/posts'
        for url in config["article_urls"]:
            parsed = _url(url.strip(), "juejin.cn")
            if not re.fullmatch(r"/post/[0-9]{10,30}/?", parsed.path):
                raise ValueError("掘金仅支持 https://juejin.cn/post/文章编号 形式的公开文章链接")
            urls.append("https://juejin.cn" + parsed.path.rstrip("/"))
        if not urls and not config['author_url']:
            raise ValueError("请至少添加一个掘金公开文章链接")
        config.update(article_urls=list(dict.fromkeys(urls)), root_dir="", url="", ref="", subdir="")
    elif provider == 'feishu':
        urls = []
        for value in config['article_urls']:
            parsed = urlsplit(value.strip())
            if (parsed.scheme != 'https' or not re.fullmatch(r'[a-zA-Z0-9-]+\.feishu\.cn', parsed.netloc)
                    or not re.fullmatch(r'/(?:docx|wiki)/[a-zA-Z0-9_-]+/?', parsed.path)):
                raise ValueError('飞书仅支持租户下的 docx 文档或指向 docx 的 wiki 链接')
            urls.append('https://' + parsed.netloc.lower() + parsed.path.rstrip('/'))
        if not urls:
            raise ValueError('请至少添加一个飞书文档链接')
        if bool(config['app_id']) != bool(config['app_secret']):
            raise ValueError('飞书 App ID 和 App Secret 须同时填写或同时清除')
        config.update(article_urls=list(dict.fromkeys(urls)), root_dir='', url='', ref='', subdir='', author_url='')
    token = config.get("token", "")
    if token and (provider not in {"github", "atomgit", "feishu"} or not re.fullmatch(r"[!-~]{1,2000}", token)):
        raise ValueError("访问令牌格式无效，或此来源无需令牌")
    if (config['app_id'] or config['app_secret']) and (provider != 'feishu' or any(not re.fullmatch(r'[!-~]{1,2000}', config[key]) for key in ('app_id', 'app_secret'))):
        raise ValueError('飞书应用凭据格式无效，或此来源不支持应用凭据')
    return config


def _client():
    # Do not forward a repository credential through environment proxies or redirects.
    return httpx.Client(timeout=httpx.Timeout(15, connect=10), trust_env=False, follow_redirects=False)


class Reader:
    def __init__(self, client, source, check):
        self.client, self.source, self.check = client, source, check
        self.deadline, self.total = time.monotonic() + 120, 0
        self.token = source.get('token', '')

    def get(self, url, *, params=None, limit=4 * 1024 * 1024, as_json=True, payload=None):
        self.check()
        if time.monotonic() > self.deadline:
            raise ValueError("同步超过 2 分钟，请缩小资料范围后重试")
        headers = {"User-Agent": "RuoJing-Knowledge/1.0", "Accept": "application/json" if as_json else "text/html"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        try:
            with self.client.stream("POST" if payload is not None else "GET", url, params=params, headers=headers, json=payload) as response:
                if response.status_code != 200:
                    reason = {401: "请配置有效的只读访问令牌", 403: "权限不足、访问受限或请求额度已用完",
                              404: "资料不存在或当前账号无权访问", 429: "请求过于频繁，请稍后同步"}.get(response.status_code, "远端暂不可用或返回了重定向")
                    raise ValueError(f"同步失败（HTTP {response.status_code}）：{reason}；本轮知识未修改")
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    self.check()
                    size += len(chunk)
                    self.total += len(chunk)
                    if size > limit or self.total > 32 * 1024 * 1024:
                        raise ValueError("远端资料超过本轮大小限制，请缩小资料范围")
                    if time.monotonic() > self.deadline:
                        raise ValueError("同步超过 2 分钟，请缩小资料范围后重试")
                    chunks.append(chunk)
                raw = b"".join(chunks)
            if as_json:
                value = json.loads(raw)
                if not isinstance(value, dict):
                    raise ValueError("远端返回了无法识别的数据，本轮未提交")
                return value
            return raw.decode("utf-8")
        except (httpx.HTTPError, UnicodeError, json.JSONDecodeError):
            # Never persist an exception that contains a URL, response body or token.
            raise ValueError("无法读取远端资料，请检查网络、访问权限或稍后重试") from None


def _sha(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[a-fA-F0-9]{40}|[a-fA-F0-9]{64})", value):
        raise ValueError("远端返回了无效的版本标识，本轮未提交")
    return value


def _text(raw):
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError("文档超过 512 KB，请拆分后同步")
    try:
        content = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").strip()
    except UnicodeError:
        raise ValueError("文档不是 UTF-8 编码") from None
    if not content or "\0" in content:
        raise ValueError("文档为空或不是文本")
    return {"hash": hashlib.sha256(raw).hexdigest(), "content": content}


def repository(reader, source):
    github = source["provider"] == "github"
    repo = urlsplit(source["url"]).path
    base = ("https://api.github.com/repos" if github else "https://api.atomgit.com/api/v5/repos") + repo
    ref = source["ref"] or "HEAD"
    if re.fullmatch(r"[a-fA-F0-9]{40,64}", ref):
        revision = ref
    elif github:
        revision = _sha(reader.get(base + "/commits/" + quote(ref, safe="")).get("sha"))
    else:
        branch = reader.get(base + "/branches/" + quote(ref, safe=""))
        revision = _sha(branch.get("commit", {}).get("id"))
    tree_sha, prefix = revision, source["subdir"]
    # Resolve GitHub subdirectories first so a large unrelated tree cannot truncate it.
    if github and prefix:
        for part in prefix.split("/"):
            listing = reader.get(base + "/git/trees/" + tree_sha)
            if listing.get("truncated") or not isinstance(listing.get("tree"), list):
                raise ValueError("仓库目录列表不完整，本轮未提交")
            node = next((item for item in listing["tree"] if item.get("path") == part and item.get("type") == "tree"), None)
            if node is None:
                raise ValueError("资料子目录不存在，请检查路径")
            tree_sha = _sha(node.get("sha"))
    nodes, seen = [], set()
    for page in range(1, 102):
        params = {"recursive": "1"} if github else {"recursive": 1, "page": page, "per_page": 100}
        listing = reader.get(base + "/git/trees/" + tree_sha, params=params)
        tree = listing.get("tree")
        if listing.get("truncated") or not isinstance(tree, list):
            raise ValueError("仓库目录列表不完整，本轮未提交，请缩小范围")
        for node in tree:
            path = node.get("path")
            if (not isinstance(path, str) or not path or path in seen or "\\" in path
                    or any(part in {"", ".", ".."} for part in path.split("/"))
                    or node.get("type") not in {"blob", "tree", "commit"}
                    or node.get("mode") not in {"100644", "100755", "120000", "160000", "040000", "40000"}):
                raise ValueError("仓库目录分页重复或格式无效，本轮未提交")
            seen.add(path)
            nodes.append(node)
        if len(nodes) > 10000:
            raise ValueError("仓库目录超过 10000 项，请选择更小的资料仓库")
        if github or len(tree) < 100:
            break
    else:
        raise ValueError("仓库目录分页超限，本轮未提交")
    files = []
    for node in nodes:
        path = node["path"]
        if any(p in {"", ".", ".."} or p.startswith(".") or p.lower() in SKIP for p in path.split("/")) or "\\" in path:
            continue
        if not github and prefix and not path.startswith(prefix + "/"):
            continue
        if node.get("type") != "blob" or node.get("mode") not in {"100644", "100755"} or PurePosixPath(path).suffix.lower() not in {".md", ".txt"}:
            continue
        files.append(node)
    if len(files) > MAX_FILES:
        raise ValueError(f"来源超过 {MAX_FILES} 个文档，请缩小资料范围")
    found = {}
    for node in files:
        reader.check()
        path = (prefix + "/" if github and prefix else "") + node["path"]
        sha = _sha(node.get("sha"))
        if isinstance(node.get("size"), int) and node["size"] > MAX_FILE_BYTES:
            found[path] = {"error": "文档超过 512 KB，请拆分后同步"}
            continue
        blob = reader.get(base + "/git/blobs/" + sha, limit=MAX_FILE_BYTES * 2)
        if blob.get("encoding") != "base64" or not isinstance(blob.get("content"), str) or blob.get("sha") != sha:
            raise ValueError("仓库返回了无法识别的文件版本或编码，本轮未提交")
        try:
            raw = base64.b64decode(re.sub(r"\s", "", blob["content"]), validate=True)
        except ValueError:
            raise ValueError("仓库文件编码无效，本轮未提交") from None
        try:
            found[path] = {**_text(raw), "url": source["url"] + "/blob/" + revision + "/" + quote(path, safe="/"), "revision": revision}
        except ValueError as error:
            found[path] = {"error": str(error)}
    return found


class ArticleParser(HTMLParser):
    """Extract the public article body only; scripts, navigation and comments stay out."""
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
    BLOCK = {"p", "div", "section", "blockquote", "ul", "ol", "table", "tr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.content, self.title = [], [], []
        self.body_depth = self.title_depth = self.skip_depth = None
        self.complete = False
        self.links = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        depth = len(self.stack) + 1
        if tag not in self.VOID:
            self.stack.append(tag)
        if tag == "h1" and "article-title" in classes:
            self.title_depth = depth
        if self.body_depth is None and not self.complete and (attrs.get("id") in {"article-root", "article-content"} or "article-content" in classes):
            self.body_depth = depth
        if self.body_depth is not None:
            if tag in {"script", "style", "noscript", "button", "svg"} and self.skip_depth is None:
                self.skip_depth = depth
            if self.skip_depth is not None:
                return
            if tag in self.BLOCK or tag == "br":
                self.content.append("\n")
            elif re.fullmatch(r"h[1-6]", tag):
                self.content.append("\n" + "#" * int(tag[1]) + " ")
            elif tag == "li":
                self.content.append("\n- ")
            elif tag == "pre":
                self.content.append("\n```\n")
            elif tag == "a":
                href = urljoin("https://juejin.cn", attrs.get("href", ""))
                # Preserve references as text; never fetch linked documents or images.
                if urlsplit(href).scheme in {"https", "http"}:
                    self.links.append((depth, href))
            elif tag == "img" and attrs.get("alt"):
                self.content.append("[图片：" + attrs["alt"] + "]")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag not in self.stack:
            return
        depth = len(self.stack) - self.stack[::-1].index(tag)
        if self.body_depth is not None and self.skip_depth is None:
            if tag == "pre":
                self.content.append("\n```\n")
            elif tag in self.BLOCK or re.fullmatch(r"h[1-6]", tag):
                self.content.append("\n")
            if tag == "a" and self.links and self.links[-1][0] == depth:
                self.content.append(" (" + self.links.pop()[1] + ")")
        if self.skip_depth is not None and depth <= self.skip_depth:
            self.skip_depth = None
        if self.body_depth is not None and depth <= self.body_depth:
            self.body_depth, self.complete = None, True
        if self.title_depth is not None and depth <= self.title_depth:
            self.title_depth = None
        self.stack = self.stack[:depth - 1]

    def handle_data(self, data):
        if self.title_depth is not None:
            self.title.append(data)
        if self.body_depth is not None and self.skip_depth is None:
            self.content.append(data)

    def document(self):
        title = " ".join("".join(self.title).split())
        body = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", "".join(self.content)).strip()
        if not title or not body or not self.complete:
            raise ValueError("未能读取掘金公开文章正文；页面可能已移除、需要登录或验证，或格式已变化")
        return _text(("# " + title + "\n\n" + body).encode("utf-8"))


class SourceScan(dict):
    # A recent-article window is not an authoritative listing of historical articles.
    retain_unseen = True


def juejin_articles(reader, source):
    urls = source['article_urls']
    if not source.get('author_url'):
        return urls
    user_id = urlsplit(source['author_url']).path.split('/')[2]
    urls, cursor, cursors, ids = [], '0', set(), set()
    for _ in range(20):
        if cursor in cursors:
            raise ValueError('掘金作者列表分页重复，本轮未提交')
        cursors.add(cursor)
        data = reader.get('https://api.juejin.cn/content_api/v1/article/query_list',
                          payload={'user_id': user_id, 'cursor': cursor, 'sort_type': 2})
        if data.get('err_no') != 0 or not isinstance(data.get('data'), list) or type(data.get('has_more')) is not bool:
            raise ValueError('掘金作者列表不可用或访问受限，本轮未提交')
        for item in data['data']:
            article_id = item.get('article_id')
            owner = item.get('article_info', {}).get('user_id')
            if owner is not None and str(owner) != user_id:
                raise ValueError('掘金作者列表包含其他作者的文章，本轮未提交')
            if not isinstance(article_id, str) or not re.fullmatch(r'[0-9]{10,30}', article_id):
                raise ValueError('掘金作者列表格式已变化，本轮未提交')
            if article_id in ids:
                continue  # Pinned articles may occur again in the chronological page.
            ids.add(article_id)
            urls.append('https://juejin.cn/post/' + article_id)
            if len(urls) >= source.get('max_articles', 20):
                return urls
        if not data['has_more']:
            return urls
        cursor = data.get('cursor')
        if not isinstance(cursor, str) or not cursor or not data['data']:
            raise ValueError('掘金作者列表分页不完整，本轮未提交')
    raise ValueError('掘金作者列表分页超限，本轮未提交')


def feishu_documents(reader, source):
    base = 'https://open.feishu.cn/open-apis'
    def data(path, **options):
        result = reader.get(base + path, **options)
        if result.get('code') != 0 or not isinstance(result.get('data'), dict):
            raise ValueError('飞书读取失败：请核对应用权限、令牌有效期，并将文档授权给应用；本轮未提交')
        return result['data']
    if source.get('app_id') and source.get('app_secret'):
        result = reader.get(base + '/auth/v3/tenant_access_token/internal',
                            payload={'app_id': source['app_id'], 'app_secret': source['app_secret']})
        if result.get('code') != 0 or not isinstance(result.get('tenant_access_token'), str) or not result['tenant_access_token']:
            raise ValueError('无法获取飞书应用访问令牌，请核对 App ID 和 App Secret')
        reader.token = result['tenant_access_token']
    if not reader.token:
        raise ValueError('请配置飞书 App ID 与 App Secret，或有效的访问令牌')
    found = {}
    for url in source['article_urls']:
        kind, token = urlsplit(url).path.strip('/').split('/')
        doc_token = token
        if kind == 'wiki':
            node = data('/wiki/v2/spaces/get_node', params={'token': token}).get('node', {})
            if node.get('obj_type') != 'docx' or not isinstance(node.get('obj_token'), str):
                raise ValueError('此飞书知识库节点不是可读取的 docx 文档')
            doc_token = node['obj_token']
        path = '/docx/v1/documents/' + quote(doc_token, safe='')
        before = data(path).get('document', {})
        content = data(path + '/raw_content').get('content')
        after = data(path).get('document', {})
        if not isinstance(content, str) or not isinstance(before.get('title'), str) or 'revision_id' not in before:
            raise ValueError('飞书文档内容或版本信息不完整，本轮未提交')
        if before['revision_id'] != after.get('revision_id'):
            raise ValueError('飞书文档在采集期间发生变化，请重新同步')
        found[kind + '/' + token + '.md'] = {**_text(('# ' + before['title'] + '\n\n' + content).encode('utf-8')),
                                            'url': url, 'revision': str(before['revision_id'])}
    return found


def _scan_remote(source, check):
    with _client() as client:
        reader = Reader(client, source, check)
        if source["provider"] in {"github", "atomgit"}:
            return repository(reader, source)
        if source['provider'] == 'feishu':
            return feishu_documents(reader, source)
        found = SourceScan() if source.get('author_url') else {}
        for url in juejin_articles(reader, source):
            parser = ArticleParser()
            parser.feed(reader.get(url, as_json=False))
            found[urlsplit(url).path.rsplit("/", 1)[-1] + ".md"] = {**parser.document(), "url": url}
        return found


def scan_remote(source, check):
    try:
        return _scan_remote(source, check)
    except (TypeError, KeyError, AttributeError):
        raise ValueError("远端数据格式已变化，本轮知识未修改") from None
