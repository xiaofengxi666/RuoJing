import { useConfirm } from '../shared/ConfirmDialog'
import { useEffect, useRef, useState } from 'react'
import { Copy, Download, ExternalLink, Eye, Heart, LoaderCircle, MessageCircle, Pencil, Play, Plus, Send, Store, Tag, Trash2, Upload } from 'lucide-react'
import { api, coreUrl, errMsg, saveDownload } from '../../api'
import type { CommunityPost, CommunityRelease, Comment, CoverChoice, Project } from '../../types'
import { hasWebDelivery, publicationInfo, publicationIssues, type PublicationInfo } from '../../publishing'
import { engineIcon, fmtPrice, useToast, type Tab } from '../../ui'
import Modal from '../shared/Modal'
import CoverPicker from '../project/CoverPicker'
import { ResourceLink } from '../shared/Resource'
import PublishedRelease from './PublishedRelease'
import CommunitySale from './CommunitySale'
import './community.css'

function isLoopbackShareUrl(value: string) {
  try {
    const hostname = new URL(value).hostname.toLowerCase()
    return hostname === 'localhost' || hostname.endsWith('.localhost') || /^127\.\d+\.\d+\.\d+$/.test(hostname) || hostname === '[::1]'
  } catch {
    return false
  }
}

type CommunityPageProps = {
  projects: Project[]
  onOpenProject: (pid: string, tab?: Tab) => void
  initialProjectId?: string
  initialScope?: 'full' | 'trial'
}

/** 下载项目的独立 Vibe Pay 商店包（与商业化页相同的导出流程）。 */
async function exportStore(post: CommunityPost) {
  const blob = await api.downloadStorefront(post.project_id)
  const url = URL.createObjectURL(blob), link = document.createElement('a')
  link.href = url; link.download = `${post.project_id}-storefront.zip`; link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function StoreBadge({ post }: { post: CommunityPost }) {
  if (!post.project_available) return <span className="post-badge muted">项目已移除</span>
  if (post.price_cents === null) return null
  return <span className={'post-badge' + (post.store_ready ? ' ready' : '')}>独立商店 {fmtPrice(post.price_cents)}</span>
}

export default function CommunityPage({ projects, onOpenProject, initialProjectId, initialScope }: CommunityPageProps) {
  const confirm = useConfirm()
  const [posts, setPosts] = useState<CommunityPost[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [selectedTag, setSelectedTag] = useState<string | null>(null)
  const [composer, setComposer] = useState<{ post?: CommunityPost; projectId?: string; scope?: 'full' | 'trial'; mode: 'publish' | 'edit' | 'release' } | null>(null)
  const [selectedPost, setSelectedPost] = useState<CommunityPost | null>(null)
  const [comments, setComments] = useState<Comment[]>([])
  const notify = useToast()

  const loadPosts = async (tag?: string) => {
    setLoading(true)
    setError('')
    try {
      setPosts(await api.getCommunityPosts({ tag: tag || undefined, limit: 50 }))
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void loadPosts(selectedTag || undefined)
  }, [selectedTag])

  useEffect(() => {
    if (initialProjectId) setComposer({ projectId: initialProjectId, scope: initialScope, mode: 'publish' })
  }, [initialProjectId, initialScope])

  const replacePost = (post: CommunityPost) => setPosts((prev) => prev.map((p) => (p.id === post.id ? post : p)))

  const handleLike = async (post: CommunityPost) => {
    try {
      const result = await api.likePost(post.id)
      replacePost({ ...post, ...result })
      if (selectedPost?.id === post.id) setSelectedPost({ ...post, ...result })
    } catch (e) {
      notify(errMsg(e))
    }
  }

  const handleViewPost = async (post: CommunityPost) => {
    setSelectedPost(post)
    setComments([])
    try {
      // 读取详情会累计浏览次数，并带回最新的商店状态。
      const [fresh, list] = await Promise.all([api.getPost(post.id), api.getComments(post.id)])
      setSelectedPost(fresh)
      replacePost(fresh)
      setComments(list)
    } catch (e) {
      notify(errMsg(e))
    }
  }

  const handleDelete = async (post: CommunityPost) => {
    if (!await confirm(`撤下作品「${post.title}」？分享链接会失效，作品的评论、玩家账号、云存档、成绩和房间会一并删除。`)) return
    try {
      await api.deletePost(post.id)
      setPosts((prev) => prev.filter((p) => p.id !== post.id))
      setSelectedPost(null)
      notify('作品已撤下')
    } catch (e) {
      notify(errMsg(e))
    }
  }

  const allTags = Array.from(new Set(posts.flatMap((p) => p.tags)))

  return (
    <div className="page">
      <div className="page-head">
        <h1>社区</h1>
        <p>发布 Web 或 DSL 游戏版本。作品资料保存在本机，链接的外部访问范围取决于 Core 的网络部署。</p>
        <ResourceLink className="btn" href="/community/play" target="_blank"><ExternalLink size={16} />浏览公开作品</ResourceLink>
        <button className="primary" onClick={() => setComposer({ mode: 'publish' })} disabled={loading || !!error || !projects.some(hasWebDelivery)}>
          <Plus size={16} />
          发布作品
        </button>
      </div>

      {allTags.length > 0 && (
        <div className="community-filters" role="group" aria-label="按标签筛选">
          <button className={selectedTag === null ? 'tag-filter active' : 'tag-filter'} aria-pressed={selectedTag === null} onClick={() => setSelectedTag(null)}>
            全部
          </button>
          {allTags.map((tag) => (
            <button key={tag} className={selectedTag === tag ? 'tag-filter active' : 'tag-filter'} aria-pressed={selectedTag === tag} onClick={() => setSelectedTag(tag)}>
              <Tag size={14} />
              {tag}
            </button>
          ))}
        </div>
      )}

      {loading ? (
        <div className="empty-state">加载中...</div>
      ) : error ? (
        <div className="empty-state" role="alert">
          <p>{error}</p>
          <button className="btn" onClick={() => void loadPosts(selectedTag || undefined)}>重试</button>
        </div>
      ) : posts.length === 0 ? (
        <div className="empty-state">
          <p>{projects.some(hasWebDelivery) ? '还没有发布作品。选择一个 Web 或 DSL 项目，发布版本并生成分享链接。' : '先创建或打开一个 Web 或 DSL 项目，再发布版本并分享给玩家。'}</p>
        </div>
      ) : (
        <div className="community-grid">
          {posts.map((post) => {
            const Icon = engineIcon(post.engine ?? 'web')
            return (
              <article key={post.id} className="community-card">
                <button type="button" className="post-cover" onClick={() => void handleViewPost(post)} aria-label={`查看作品「${post.title}」`}>
                  {post.cover_url ? <img src={coreUrl(post.cover_url)} alt="" loading="lazy" /> : <Icon size={34} strokeWidth={1.3} />}
                  <StoreBadge post={post} />
                </button>
                <div className="post-content">
                  <h3><button type="button" className="post-title" onClick={() => void handleViewPost(post)}>{post.title}</button></h3>
                  <p className="post-description">{post.description}</p>
                  <div className="post-tags">
                    {post.tags.map((tag) => <span key={tag} className="tag">{tag}</span>)}
                  </div>
                  <div className="post-meta">
                    <div className="post-stats">
                      <button type="button" className={'stat-button' + (post.liked ? ' liked' : '')} aria-pressed={post.liked} aria-label={post.liked ? '取消点赞' : '点赞'} onClick={() => void handleLike(post)}>
                        <Heart size={16} fill={post.liked ? 'currentColor' : 'none'} />
                        {post.likes}
                      </button>
                      <span className="stat" aria-label={`${post.comments} 条评论`}><MessageCircle size={16} />{post.comments}</span>
                      <span className="stat" aria-label={`${post.views} 次浏览`}><Eye size={16} />{post.views}</span>
                    </div>
                    <button type="button" className="btn post-play" disabled={!post.playable} onClick={() => onOpenProject(post.project_id, 'play')}>
                      <Play size={14} />试玩
                    </button>
                  </div>
                </div>
              </article>
            )
          })}
        </div>
      )}

      {composer && <CommunityPublishDialog
        projects={projects}
        initialPost={composer.post}
        initialProjectId={composer.projectId}
        initialScope={composer.scope}
        mode={composer.mode}
        onClose={() => setComposer(null)}
        onSaved={(post, released) => {
          setPosts((prev) => [post, ...prev.filter((p) => p.id !== post.id)])
          setSelectedPost((current) => current?.id === post.id ? post : current)
          setComposer(null)
          if (released && composer.projectId) void handleViewPost(post)
          notify(released ? '新版本已发布，可复制分享链接' : '作品资料已更新')
        }}
      />}

      {selectedPost && (
        <PostDetailDialog
          post={selectedPost}
          comments={comments}
          onClose={() => setSelectedPost(null)}
          onOpenProject={onOpenProject}
          onLike={() => void handleLike(selectedPost)}
          onDelete={() => void handleDelete(selectedPost)}
          canRelease={projects.some((item) => item.id === selectedPost.project_id && hasWebDelivery(item))}
          onEdit={() => setComposer({ post: selectedPost, mode: 'edit' })}
          onRelease={() => setComposer({ post: selectedPost, mode: 'release' })}
          onPostUpdated={post => { replacePost(post); setSelectedPost(post) }}
          onCommentAdded={(comment) => {
            setComments((prev) => [...prev, comment])
            const updated = { ...selectedPost, comments: selectedPost.comments + 1 }
            setSelectedPost(updated)
            replacePost(updated)
          }}
        />
      )}
    </div>
  )
}

function CommunityPublishDialog({
  projects,
  initialPost,
  initialProjectId,
  initialScope,
  mode,
  onClose,
  onSaved,
}: {
  projects: Project[]
  initialPost?: CommunityPost
  initialProjectId?: string
  initialScope?: 'full' | 'trial'
  mode: 'publish' | 'edit' | 'release'
  onClose: () => void
  onSaved: (post: CommunityPost, released: boolean) => void
}) {
  const [title, setTitle] = useState(initialPost?.title ?? '')
  const [description, setDescription] = useState(initialPost?.description ?? '')
  const [projectId, setProjectId] = useState(initialPost?.project_id ?? initialProjectId ?? '')
  const [tags, setTags] = useState(initialPost?.tags.join(', ') ?? '')
  const [savedPost, setSavedPost] = useState<CommunityPost | null>(initialPost ?? null)
  const [publishRelease, setPublishRelease] = useState(mode !== 'edit')
  const [publication, setPublication] = useState<PublicationInfo | null>(null)
  const [scope, setScope] = useState<'full' | 'trial'>('full')
  const [cover, setCover] = useState<CoverChoice | null | undefined>(undefined)
  const [confirmed, setConfirmed] = useState(false)
  const [loadingPublication, setLoadingPublication] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const projectRequest = useRef(0)
  const project = projects.find((item) => item.id === projectId)
  const canRelease = !!project && hasWebDelivery(project)
  const releaseIssues = publication ? publicationIssues(publication, scope) : []

  useEffect(() => {
    if (!projectId || initialPost?.project_id === projectId) return
    const request = ++projectRequest.current
    const selected = projects.find((item) => item.id === projectId)
    if (selected) {
      setTitle(selected.name)
      setDescription((selected.description || '').slice(0, 500))
      setTags('')
    }
    setSavedPost(null)
    setError('')
    void api.getCommunityPosts({ project_id: projectId, limit: 1 }).then((items) => {
      if (request !== projectRequest.current || !items[0]) return
      const post = items[0]
      setSavedPost(post)
      setTitle(post.title)
      setDescription(post.description)
      setTags(post.tags.join(', '))
    }).catch((cause) => {
      if (request === projectRequest.current) setError(errMsg(cause))
    })
    return () => { projectRequest.current += 1 }
  }, [projectId, initialPost, projects])

  useEffect(() => {
    if (!projectId || !publishRelease || !canRelease) {
      setPublication(null)
      setLoadingPublication(false)
      return
    }
    let active = true
    setError('')
    setLoadingPublication(true)
    setPublication(null)
    setCover(undefined)
    setConfirmed(false)
    void publicationInfo(projectId).then((info) => {
      if (!active) return
      setPublication(info)
      setScope(project?.engine !== 'dsl' && info.trial ? (projectId === initialProjectId ? initialScope ?? 'trial' : 'trial') : 'full')
    }).catch((cause) => {
      if (active) setError(errMsg(cause))
    }).finally(() => { if (active) setLoadingPublication(false) })
    return () => { active = false }
  }, [projectId, publishRelease, canRelease, project?.engine, initialProjectId, initialScope])

  const chooseProject = (pid: string) => {
    setProjectId(pid)
    setPublication(null)
    setCover(undefined)
    setConfirmed(false)
  }

  const chooseCover = (next: CoverChoice | null, automatic = false) => {
    setCover(next)
    if (!automatic) setConfirmed(false)
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!title.trim() || !description.trim() || !projectId || submitting) return
    if (publishRelease && (!publication || releaseIssues.length || !confirmed || loadingPublication)) return
    setSubmitting(true)
    setError('')
    try {
      const details = {
        title: title.trim(),
        description: description.trim(),
        project_id: projectId,
        tags: tags.split(/[,，]/).map((t) => t.trim()).filter(Boolean),
      }
      const saved = savedPost
        ? await api.updatePost(savedPost.id, details)
        : await api.createPost(details)
      setSavedPost(saved)
      if (publishRelease) {
        const released = await api.publishCommunityRelease(saved.id, {
          expected_revision: publication!.current_revision,
          scope,
          public_content_confirmed: true,
          cover: cover ?? null,
        })
        onSaved(released, true)
      } else onSaved(saved, false)
    } catch (cause) {
      setError(errMsg(cause))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Modal wide title={savedPost ? publishRelease ? '发布作品新版本' : '编辑作品资料' : '发布作品'} onClose={() => { if (!submitting) onClose() }}>
      <form onSubmit={handleSubmit} className="form-stack community-publish-form">
        <label>
          选择项目
          <select value={projectId} onChange={(e) => chooseProject(e.target.value)} required disabled={!!initialPost || submitting}>
            <option value="">请选择项目</option>
            {projects.filter((p) => hasWebDelivery(p) || p.id === initialPost?.project_id).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </label>
        {savedPost && <p className="form-hint">提交后会更新原作品，保留点赞与评论。</p>}

        <label>
          标题
          <input type="text" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="给作品起个名字" required maxLength={100} disabled={submitting} />
        </label>

        <label>
          描述
          <textarea value={description} onChange={(e) => setDescription(e.target.value)} placeholder="介绍一下这个作品..." rows={4} required maxLength={500} disabled={submitting} />
        </label>

        <label>
          标签
          <input type="text" value={tags} onChange={(e) => setTags(e.target.value)} placeholder="用逗号分隔，如：休闲,2D,益智（最多 6 个）" maxLength={140} disabled={submitting} />
        </label>

        {savedPost && canRelease && <label className="community-release-toggle">
          <input type="checkbox" checked={publishRelease} onChange={(event) => setPublishRelease(event.target.checked)} disabled={submitting} />
          同时发布当前工程版本
        </label>}

        {publishRelease && <section className="community-release-settings" aria-label="公开版本设置">
          {loadingPublication ? <p role="status">正在检查工程版本…</p> : publication ? <>
            <div className="community-release-version"><strong>{publication.title}</strong><small>版本 {publication.current_revision.slice(0, 12)}</small></div>
            {publication.issues.length ? publication.issues.map((issue) => <p className="form-error" role="alert" key={issue}>{issue}</p>) : <>
              <label>公开范围
                <select value={scope} onChange={(event) => { setScope(event.target.value as 'full' | 'trial'); setConfirmed(false) }} disabled={submitting}>
                  {project?.engine !== 'dsl' && <option value="trial" disabled={!publication.trial}>免费试玩版{publication.trial ? '' : '（尚未制作）'}</option>}
                  <option value="full">完整游戏免费公开</option>
                </select>
              </label>
              {releaseIssues.map(issue => <p className="form-error" role="alert" key={issue}>{issue}</p>)}
              {!releaseIssues.length && <>
                <CoverPicker pid={projectId} name={publication.title} revision={publication.current_revision} value={cover} onChange={chooseCover} disabled={submitting} />
                <label className="publish-confirm"><input type="checkbox" checked={confirmed} disabled={submitting} onChange={(event) => setConfirmed(event.target.checked)} />确认所选内容及封面可以公开访问。</label>
              </>}
            </>}
          </> : <p role="status">当前项目无法发布新版本。</p>}
        </section>}

        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="secondary" onClick={onClose} disabled={submitting}>取消</button>
          <button type="submit" className="primary" disabled={submitting || (publishRelease && (!publication || !!releaseIssues.length || !confirmed || loadingPublication))}>
            {submitting ? <><LoaderCircle size={15} className="spin" />提交中…</> : publishRelease ? <><Upload size={15} />{savedPost ? '更新并发布版本' : '发布作品'}</> : <><Pencil size={15} />保存资料</>}
          </button>
        </div>
      </form>
    </Modal>
  )
}

function PostDetailDialog({
  post,
  comments,
  onClose,
  onOpenProject,
  onLike,
  onDelete,
  canRelease,
  onEdit,
  onRelease,
  onPostUpdated,
  onCommentAdded,
}: {
  post: CommunityPost
  comments: Comment[]
  onClose: () => void
  onOpenProject: (pid: string, tab?: Tab) => void
  onLike: () => void
  onDelete: () => void
  canRelease: boolean
  onEdit: () => void
  onRelease: () => void
  onPostUpdated: (post: CommunityPost) => void
  onCommentAdded: (comment: Comment) => void
}) {
  const [commentText, setCommentText] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [copied, setCopied] = useState(false)
  const [playerDownload, setPlayerDownload] = useState<string | null>(null)
  const notify = useToast()
  const shareUrl = post.share_url || post.latest_release?.url
  const localOnlyShare = shareUrl ? isLoopbackShareUrl(shareUrl) : false

  const downloadPlayer = async (release: CommunityRelease) => {
    setPlayerDownload(release.id)
    try {
      saveDownload(await api.downloadPlayerRelease(post.id, release.id), `${post.id}-${release.version}-player.zip`)
      notify('已下载玩家包，解压后按 README 启动')
    } catch (error) {
      notify(errMsg(error))
    } finally {
      setPlayerDownload(null)
    }
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!commentText.trim()) return
    setSubmitting(true)
    try {
      onCommentAdded(await api.addComment(post.id, commentText.trim()))
      setCommentText('')
    } catch (e) {
      notify(errMsg(e))
    } finally {
      setSubmitting(false)
    }
  }

  const handleExport = async () => {
    setExporting(true)
    try {
      await exportStore(post)
      notify('独立商店已导出，解压后按 README 验证与部署')
    } catch (e) {
      notify(errMsg(e))
    } finally {
      setExporting(false)
    }
  }

  return (
    <Modal title={post.title} onClose={onClose} wide>
      <div className="post-detail">
        {post.cover_url && <img className="detail-cover" src={coreUrl(post.cover_url)} alt="" />}
        <div className="detail-content">
          <p className="detail-description">{post.description}</p>
          <div className="post-tags">{post.tags.map((tag) => <span key={tag} className="tag">{tag}</span>)}</div>
          <div className="detail-meta">
            <span>作者：{post.author}</span>
            <span>发布：{new Date(post.created_at).toLocaleString('zh-CN')}</span>
            <span>{post.views} 次浏览</span>
          </div>
        </div>

        {post.latest_release && <section className="community-share">
          <div className="community-share-info">
            <strong>试玩链接 · {post.latest_release.scope === 'trial' ? '免费试玩' : '完整游戏'}</strong>
            <ResourceLink href={shareUrl} target="_blank" rel="noreferrer" className="community-share-link">
              {shareUrl}
            </ResourceLink>
            <small>{localOnlyShare ? '此地址默认只能在运行若境的电脑访问。' : '链接访问范围取决于 Core 的部署和网络配置。'}</small>
            <small>版本 {post.latest_release.revision.slice(0, 12)} · {new Date(post.latest_release.created_at).toLocaleString('zh-CN')}</small>
          </div>
          <button type="button" className="btn" onClick={() => {
            if (!shareUrl) return
            void navigator.clipboard.writeText(shareUrl).then(() => {
              setCopied(true)
              window.setTimeout(() => setCopied(false), 2000)
            }).catch(() => notify('复制失败，请选中分享链接后复制'))
          }}>{copied ? <><Copy size={14} />已复制</> : <><Copy size={14} />复制链接</>}</button>
          <ResourceLink className="btn" href={shareUrl} target="_blank" rel="noreferrer"><ExternalLink size={14} />打开</ResourceLink>
          <button type="button" className="btn" disabled={!!playerDownload} onClick={() => post.latest_release && void downloadPlayer(post.latest_release)}>
            <Download size={14}/>{playerDownload === post.latest_release.id ? '正在打包…' : '下载玩家包'}
          </button>
        </section>}
        {post.latest_release && <PublishedRelease key={post.latest_release.url} postId={post.id}
          release={post.latest_release} onUpdated={onPostUpdated} />}

        {post.latest_release && <CommunitySale key={`${post.id}-${post.latest_release.id}`} post={post} />}

        {!!post.releases?.length && <details className="community-release-history">
          <summary>版本历史（{post.releases.length}）</summary>
          <ul>{post.releases.map((release) => <li key={release.id}>
            <span>{release.version} · {release.scope === 'trial' ? '试玩版' : '完整游戏'} · {release.revision.slice(0, 12)}</span>
            {release.url && <ResourceLink href={release.url} target="_blank" rel="noreferrer" aria-label={`打开版本 ${release.version}`}><ExternalLink size={14} /></ResourceLink>}
            <button type="button" className="icon-button" disabled={!!playerDownload} aria-label={`下载 ${release.version} 玩家包`} onClick={() => void downloadPlayer(release)}><Download size={14}/></button>
            <small>{new Date(release.created_at).toLocaleString('zh-CN')}</small>
          </li>)}</ul>
        </details>}

        <div className="detail-store">
          <div>
            <strong><Store size={15} />独立商店导出</strong>
            <p>
              {!post.project_available ? '原项目已被移除，商店导出已停用。'
                : post.price_cents === null ? '尚未配置商品。到商业化页填写价格与售后联系方式后即可导出。'
                : post.store_ready ? `完整版定价 ${fmtPrice(post.price_cents)}，可导出独立商店包部署收款。`
                : `完整版定价 ${fmtPrice(post.price_cents)}，但工程尚不满足导出条件，请到商业化页查看。`}
            </p>
          </div>
          <div className="detail-actions">
            <button type="button" className="btn" disabled={!post.playable} onClick={() => onOpenProject(post.project_id, 'play')}><Play size={14} />试玩</button>
            <button type="button" className="btn" disabled={!post.project_available} onClick={() => onOpenProject(post.project_id, 'commerce')}><Store size={14} />商业化设置</button>
            <button type="button" className="primary" disabled={!post.store_ready || exporting} onClick={() => void handleExport()}><Download size={14} />{exporting ? '导出中…' : '导出商店'}</button>
          </div>
        </div>

        <div className="detail-footer">
          <button type="button" className={'stat-button' + (post.liked ? ' liked' : '')} aria-pressed={post.liked} onClick={onLike}>
            <Heart size={16} fill={post.liked ? 'currentColor' : 'none'} />{post.liked ? '已赞' : '点赞'}
          </button>
          <div className="detail-manage-actions">
            <button type="button" className="stat-button" onClick={onEdit}><Pencil size={15} />编辑资料</button>
            {canRelease && <button type="button" className="stat-button" onClick={onRelease}><Upload size={15} />发布新版本</button>}
            <button type="button" className="stat-button danger" onClick={onDelete}><Trash2 size={15} />撤下作品</button>
          </div>
        </div>

        <div className="comments-section">
          <h3>评论 ({comments.length})</h3>
          <form onSubmit={handleSubmit} className="comment-form">
            <input type="text" value={commentText} onChange={(e) => setCommentText(e.target.value)} placeholder="记录试玩感受或修改想法..." disabled={submitting} maxLength={500} aria-label="评论内容" />
            <button type="submit" className="primary" disabled={submitting || !commentText.trim()} aria-label="发送评论"><Send size={16} /></button>
          </form>
          <div className="comments-list">
            {comments.map((comment) => (
              <div key={comment.id} className="comment">
                <div className="comment-author">{comment.author}</div>
                <div className="comment-content">{comment.content}</div>
                <div className="comment-time">{new Date(comment.created_at).toLocaleString('zh-CN')}</div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </Modal>
  )
}
