import { useEffect, useState } from 'react'
import { Heart, MessageCircle, Eye, Plus, Tag, Send } from 'lucide-react'
import { api, errMsg } from '../api'
import { ResourceImage } from './Resource'
import type { CommunityPost, Comment, Project } from '../types'
import Modal from './Modal'
import './community.css'

export default function CommunityPage({ projects }: { projects: Project[] }) {
  const [posts, setPosts] = useState<CommunityPost[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [selectedTag, setSelectedTag] = useState<string | null>(null)
  const [showNewPost, setShowNewPost] = useState(false)
  const [selectedPost, setSelectedPost] = useState<CommunityPost | null>(null)
  const [comments, setComments] = useState<Comment[]>([])

  const loadPosts = async (tag?: string) => {
    setLoading(true)
    setError('')
    try {
      const data = await api.getCommunityPosts({ tag: tag || undefined, limit: 50 })
      setPosts(data)
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadPosts(selectedTag || undefined)
  }, [selectedTag])

  const handleLike = async (postId: string) => {
    try {
      const result = await api.likePost(postId)
      setPosts((prev) =>
        prev.map((p) => (p.id === postId ? { ...p, likes: result.likes } : p))
      )
    } catch (e) {
      alert(errMsg(e))
    }
  }

  const handleViewPost = async (post: CommunityPost) => {
    setSelectedPost(post)
    try {
      const data = await api.getComments(post.id)
      setComments(data)
    } catch (e) {
      console.error(errMsg(e))
    }
  }

  const allTags = Array.from(new Set(posts.flatMap((p) => p.tags)))

  return (
    <div className="page">
      <div className="page-head">
        <h1>社区</h1>
        <p>分享和探索创意项目</p>
        <button className="primary" onClick={() => setShowNewPost(true)} disabled={loading || !!error}>
          <Plus size={16} />
          发布作品
        </button>
      </div>

      <div className="community-filters">
        <button
          className={selectedTag === null ? 'tag-filter active' : 'tag-filter'}
          onClick={() => setSelectedTag(null)}
        >
          全部
        </button>
        {allTags.map((tag) => (
          <button
            key={tag}
            className={selectedTag === tag ? 'tag-filter active' : 'tag-filter'}
            onClick={() => setSelectedTag(tag)}
          >
            <Tag size={14} />
            {tag}
          </button>
        ))}
      </div>

      {loading ? (
        <div className="empty-state">加载中...</div>
      ) : error ? (
        <div className="empty-state" role="alert">
          <p>{error}</p>
          <button className="btn" onClick={() => void loadPosts(selectedTag || undefined)}>重试</button>
        </div>
      ) : posts.length === 0 ? (
        <div className="empty-state">
          <p>暂无作品，快来发布第一个吧！</p>
        </div>
      ) : (
        <div className="community-grid">
          {posts.map((post) => (
            <div key={post.id} className="community-card" onClick={() => handleViewPost(post)}>
              {post.preview_url && (
                <ResourceImage src={post.preview_url} alt={post.title} className="post-preview" />
              )}
              <div className="post-content">
                <h3>{post.title}</h3>
                <p className="post-description">{post.description}</p>
                <div className="post-meta">
                  <span className="post-author">{post.author}</span>
                  <div className="post-stats">
                    <button
                      className="stat-button"
                      onClick={(e) => {
                        e.stopPropagation()
                        handleLike(post.id)
                      }}
                    >
                      <Heart size={16} />
                      {post.likes}
                    </button>
                    <span className="stat">
                      <MessageCircle size={16} />
                      {post.comments}
                    </span>
                    <span className="stat">
                      <Eye size={16} />
                      {post.views}
                    </span>
                  </div>
                </div>
                <div className="post-tags">
                  {post.tags.map((tag) => (
                    <span key={tag} className="tag">
                      {tag}
                    </span>
                  ))}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {showNewPost && (
        <NewPostDialog
          projects={projects}
          onClose={() => setShowNewPost(false)}
          onCreated={(post) => {
            setPosts([post, ...posts])
            setShowNewPost(false)
          }}
        />
      )}

      {selectedPost && (
        <PostDetailDialog
          post={selectedPost}
          comments={comments}
          onClose={() => {
            setSelectedPost(null)
            setComments([])
          }}
          onCommentAdded={(comment) => {
            setComments([...comments, comment])
            setPosts((prev) =>
              prev.map((p) =>
                p.id === selectedPost.id ? { ...p, comments: p.comments + 1 } : p
              )
            )
          }}
        />
      )}
    </div>
  )
}

function NewPostDialog({
  projects,
  onClose,
  onCreated,
}: {
  projects: Project[]
  onClose: () => void
  onCreated: (post: CommunityPost) => void
}) {
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [projectId, setProjectId] = useState('')
  const [tags, setTags] = useState('')
  const [submitting, setSubmitting] = useState(false)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!title || !description || !projectId) return

    setSubmitting(true)
    try {
      const post = await api.createPost({
        title,
        description,
        project_id: projectId,
        tags: tags.split(',').map((t) => t.trim()).filter(Boolean),
      })
      onCreated(post)
    } catch (e) {
      alert(errMsg(e))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Modal title="发布作品" onClose={onClose}>
      <form onSubmit={handleSubmit} className="form-stack">
        <label>
          标题
          <input
            type="text"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="给作品起个名字"
            required
            maxLength={100}
          />
        </label>

        <label>
          描述
          <textarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="介绍一下这个作品..."
            rows={4}
            required
            maxLength={500}
          />
        </label>

        <label>
          选择项目
          <select value={projectId} onChange={(e) => setProjectId(e.target.value)} required>
            <option value="">请选择项目</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>

        <label>
          标签
          <input
            type="text"
            value={tags}
            onChange={(e) => setTags(e.target.value)}
            placeholder="用逗号分隔，如：游戏,3D,Godot"
            maxLength={100}
          />
        </label>

        <div className="modal-actions">
          <button type="button" className="secondary" onClick={onClose} disabled={submitting}>
            取消
          </button>
          <button type="submit" className="primary" disabled={submitting}>
            {submitting ? '发布中...' : '发布'}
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
  onCommentAdded,
}: {
  post: CommunityPost
  comments: Comment[]
  onClose: () => void
  onCommentAdded: (comment: Comment) => void
}) {
  const [commentText, setCommentText] = useState('')
  const [submitting, setSubmitting] = useState(false)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!commentText.trim()) return

    setSubmitting(true)
    try {
      const comment = await api.addComment(post.id, commentText)
      onCommentAdded(comment)
      setCommentText('')
    } catch (e) {
      alert(errMsg(e))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Modal title={post.title} onClose={onClose} wide>
      <div className="post-detail">
        {post.preview_url && (
          <ResourceImage src={post.preview_url} alt={post.title} className="detail-preview" />
        )}
        <div className="detail-content">
          <p className="detail-description">{post.description}</p>
          <div className="detail-meta">
            <span>作者：{post.author}</span>
            <span>发布时间：{new Date(post.created_at).toLocaleString('zh-CN')}</span>
          </div>
          <div className="post-tags">
            {post.tags.map((tag) => (
              <span key={tag} className="tag">
                {tag}
              </span>
            ))}
          </div>
        </div>

        <div className="comments-section">
          <h3>评论 ({comments.length})</h3>
          <form onSubmit={handleSubmit} className="comment-form">
            <input
              type="text"
              value={commentText}
              onChange={(e) => setCommentText(e.target.value)}
              placeholder="写下你的评论..."
              disabled={submitting}
            />
            <button type="submit" className="primary" disabled={submitting || !commentText.trim()}>
              <Send size={16} />
            </button>
          </form>

          <div className="comments-list">
            {comments.map((comment) => (
              <div key={comment.id} className="comment">
                <div className="comment-author">{comment.author}</div>
                <div className="comment-content">{comment.content}</div>
                <div className="comment-time">
                  {new Date(comment.created_at).toLocaleString('zh-CN')}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </Modal>
  )
}
