import { ChevronRight, Gamepad2, MessageCircle, Music2, Store, Video, type LucideIcon } from 'lucide-react'
import { GAME_RELEASE_PLATFORMS, type GameReleasePlatform } from '../../platform-publishing'
import Modal from '../shared/Modal'
import './publish-platforms.css'

const PLATFORM_ICONS: Record<GameReleasePlatform, LucideIcon> = {
  steam: Gamepad2,
  taptap: Store,
  'wechat-mini-game': MessageCircle,
  'douyin-mini-game': Music2,
  'kuaishou-mini-game': Video,
}

export default function PublishPlatformDialog({ active, onClose, onSelect }: {
  active: boolean
  onClose: () => void
  onSelect: (platform: GameReleasePlatform) => void
}) {
  return <Modal title="选择发布平台" onClose={onClose} footer={
    <button type="button" className="secondary" onClick={onClose}>取消</button>
  }>
    <div className="publish-platform-options">
      {GAME_RELEASE_PLATFORMS.map(platform => {
        const Icon = PLATFORM_ICONS[platform.id]
        return <button key={platform.id} type="button" className="publish-platform-option"
          data-publish-platform={platform.id} disabled={active} onClick={() => onSelect(platform.id)}>
          <Icon size={18} aria-hidden="true"/>
          <span><strong>{platform.name}</strong><small>{platform.detail}</small></span>
          <ChevronRight size={16} aria-hidden="true"/>
        </button>
      })}
    </div>
  </Modal>
}
