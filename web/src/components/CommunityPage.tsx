import { useEffect, useState } from 'react'
import { Download, Eye, Heart, MessageCircle, Play, Plus, Send, Store, Tag, Trash2 } from 'lucide-react'
import { api, errMsg } from '../api'
import type { CommunityPost, Comment, Project } from '../types'
import { engineIcon, fmtPrice, useToast, type Tab } from '../ui'
import Modal from './Modal'
import './community.css'

type CommunityPageProps = {
  projects: Project[]
  onOpenProject: (pid: string, tab?: Tab) => void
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
  if (post.price_cents === null) return <span className="post-badge muted">未上架</span>
  return <span className={'post-badge' + (post.store_ready ? ' ready' : '')}>完整版 {fmtPrice(post.price_cents)}</span>
}

export default function CommunityPage({ projects, onOpenProject }: CommunityPageProps) {
  const [posts, setPosts] = useState<CommunityPost[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [selectedTag, setSelectedTag] = useState<string | null>(null)
  const [showNewPost, setShowNewPost] = useState(false)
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
    if (!window.confirm(`撤下作品「${post.title}」？评论会一并删除，项目本身不受影响。`)) return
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
        <p>本机作品集：发布做好的游戏，展示试玩与 Vibe Pay 商店状态。数据只保存在这台电脑上。</p>
        <button className="primary" onClick={() => setShowNewPost(true)} disabled={loading || !!error || !projects.length}>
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
          <p>{projects.length ? '还没有发布作品。选一个做好的项目发布，展示给评委和玩家吧！' : '先在首页创作或打开一个示例游戏，再来发布作品。'}</p>
        </div>
      ) : (
        <div className="community-grid">
          {posts.map((post) => {
            const Icon = engineIcon(post.engine ?? 'web')
            return (
              <article key={post.id} className="community-card">
                <button type="button" className="post-cover" onClick={() => void handleViewPost(post)} aria-label={`查看作品「${post.title}」`}>
                  <Icon size={34} strokeWidth={1.3} />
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

      {showNewPost && (
        <NewPostDialog
          projects={projects}
          published={posts}
          onClose={() => setShowNewPost(false)}
          onCreated={(post) => {
            setPosts((prev) => [post, ...prev.filter((p) => p.id !== post.id)])
            setShowNewPost(false)
            notify(post.store_ready ? '作品已发布，商店可以直接导出' : '作品已发布。到商业化页配置商品后即可导出商店')
          }}
        />
      )}

      {selectedPost && (
        <PostDetailDialog
          post={selectedPost}
          comments={comments}
          onClose={() => setSelectedPost(null)}
          onOpenProject={onOpenProject}
          onLike={() => void handleLike(selectedPost)}
          onDelete={() => void handleDelete(selectedPost)}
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

function NewPostDialog({
  projects,
  published,
  onClose,
  onCreated,
}: {
  projects: Project[]
  published: CommunityPost[]
  onClose: () => void
  onCreated: (post: CommunityPost) => void
}) {
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [projectId, setProjectId] = useState('')
  const [tags, setTags] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const existing = published.find((p) => p.project_id === projectId)

  // 选中项目时用项目资料（或已发布的内容）预填，减少重复输入。
  const chooseProject = (pid: string) => {
    setProjectId(pid)
    const post = published.find((p) => p.project_id === pid)
    const project = projects.find((p) => p.id === pid)
    if (post) {
      setTitle(post.title); setDescription(post.description); setTags(post.tags.join(', '))
    } else if (project) {
      setTitle(project.name); setDescription((project.description || '').slice(0, 500))
    }
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!title.trim() || !description.trim() || !projectId) return
    setSubmitting(true)
    setError('')
    try {
      onCreated(await api.createPost({
        title: title.trim(),
        description: description.trim(),
        project_id: projectId,
        tags: tags.split(/[,，]/).map((t) => t.trim()).filter(Boolean),
      }))
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Modal title={existing ? '更新作品' : '发布作品'} onClose={onClose}>
      <form onSubmit={handleSubmit} className="form-stack">
        <label>
          选择项目
          <select value={projectId} onChange={(e) => chooseProject(e.target.value)} required>
            <option value="">请选择项目</option>
            {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </label>
        {existing && <p className="form-hint">该项目已发布，提交后会更新原作品，保留点赞与评论。</p>}

        <label>
          标题
          <input type="text" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="给作品起个名字" required maxLength={100} />
        </label>

        <label>
          描述
          <textarea value={description} onChange={(e) => setDescription(e.target.value)} placeholder="介绍一下这个作品..." rows={4} required maxLength={500} />
        </label>

        <label>
          标签
          <input type="text" value={tags} onChange={(e) => setTags(e.target.value)} placeholder="用逗号分隔，如：休闲,2D,益智（最多 6 个）" maxLength={140} />
        </label>

        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="modal-actions">
          <button type="button" className="secondary" onClick={onClose} disabled={submitting}>取消</button>
          <button type="submit" className="primary" disabled={submitting}>{submitting ? '提交中...' : existing ? '更新' : '发布'}</button>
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
  onCommentAdded,
}: {
  post: CommunityPost
  comments: Comment[]
  onClose: () => void
  onOpenProject: (pid: string, tab?: Tab) => void
  onLike: () => void
  onDelete: () => void
  onCommentAdded: (comment: Comment) => void
}) {
  const [commentText, setCommentText] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [exporting, setExporting] = useState(false)
  const notify = useToast()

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
        <div className="detail-content">
          <p className="detail-description">{post.description}</p>
          <div className="post-tags">{post.tags.map((tag) => <span key={tag} className="tag">{tag}</span>)}</div>
          <div className="detail-meta">
            <span>作者：{post.author}</span>
            <span>发布：{new Date(post.created_at).toLocaleString('zh-CN')}</span>
            <span>{post.views} 次浏览</span>
          </div>
        </div>

        <div className="detail-store">
          <div>
            <strong><Store size={15} />Vibe Pay 商店</strong>
            <p>
              {!post.project_available ? '原项目已被移除，无法试玩或导出商店。'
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
          <button type="button" className="stat-button danger" onClick={onDelete}><Trash2 size={15} />撤下作品</button>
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
