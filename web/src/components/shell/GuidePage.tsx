import { ArrowRight, BookOpen, Boxes, Brain, Cpu, Gamepad2, Users, WandSparkles } from 'lucide-react'
import { QUALITY_OPTIONS } from '../../production-quality'
import type { SettingsTab } from '../settings/SettingsPage'
import '../settings/settings.css'

export default function GuidePage({ onStart, onSettings, onSkills }: { onStart: () => void; onSettings: (tab: SettingsTab) => void; onSkills: () => void }) {
  const shortcuts = [
    { icon: Cpu, title: '01 · 连接模型', text: '在设置中填写模型地址、API Key 和模型名称，测试连接后保存。', action: () => onSettings('llm') },
    { icon: Users, title: '02 · 描述创意', text: '说明游戏类型、玩法、视觉风格与验收要求，选择引擎和维度后开始创作。', action: onStart },
    { icon: Gamepad2, title: '03 · 检查与试玩', text: '在专家团查看进度，在资产与工程查看产出，并在试玩中验证游戏。', action: onStart },
  ]

  return <div className="preferences-page">
    <header className="preferences-header">
      <div className="preferences-eyebrow"><BookOpen size={16}/>GETTING STARTED</div>
      <h1>把第一个游戏，做出来。</h1>
      <p>描述创意，让专家团协作完成设计、资源、程序与测试。</p>
    </header>
    <div className="preferences-content" style={{ maxWidth: 960, margin: 'auto' }}>
      <div className="pref-shortcuts">
        {shortcuts.map(({ icon: Icon, title, text, action }) => <button key={title} onClick={action}>
          <Icon size={24}/><strong>{title}</strong><span>{text}</span><ArrowRight size={16}/>
        </button>)}
      </div>
      <section className="preferences-group guide-quality" aria-labelledby="guide-quality-title">
        <div className="preferences-group-head"><div>
          <h2 id="guide-quality-title">网页游戏制作质量</h2>
          <p>在首页「高级设置 → 制作投入」、新建项目窗口或项目「创作」工具栏选择档次。「设置 → 创作偏好」可调整默认值。原型阶段按验证范围使用所选档次，各档次均受你配置的预算约束。</p>
        </div></div>
        <table className="guide-quality-table" aria-labelledby="guide-quality-title">
          <thead><tr><th scope="col">档次</th><th scope="col">制作与验收目标</th></tr></thead>
          <tbody>
            {QUALITY_OPTIONS.map(option => <tr key={option.id}>
              <th scope="row">{option.label}{option.id === 'high' && '（默认）'}</th>
              <td>{option.goal}</td>
            </tr>)}
          </tbody>
        </table>
      </section>
      <div className="pref-callout" style={{ marginTop: 16 }}>
        <WandSparkles size={22}/>
        <div>
          <strong>把库里的特效用进游戏</strong>
          <p>在首页或项目「创作」的输入框点「＋ → 关联特效」。可以预览后直接使用，也可以先写需求，再用 AI 筛选或二次创作。填写触发时机并发送任务，制作时会把特效接到对应的玩法事件。已有特效图集可从「＋ → 我的产物」再次选用。</p>
        </div>
      </div>
      <div className="pref-callout" style={{ marginTop: 24 }}>
        <Brain size={22}/>
        <div>
          <strong>让专家团更了解你的习惯</strong>
          <p>在设置中管理 Skill、长期记忆与知识库。Skill 提供工作方法，记忆记录个人偏好，已发布知识按需求检索并交给新任务。任务详情可查看当时使用的内容与版本。</p>
          <button className="btn small" style={{ marginTop: 12 }} onClick={onSkills}>打开技能中心<ArrowRight size={14}/></button>
        </div>
      </div>
      <div className="pref-callout" style={{ marginTop: 16 }}>
        <Boxes size={22}/>
        <div>
          <strong>按需配置制作工具</strong>
          <p>HTML5 项目可直接在浏览器中试玩。Godot、Unity 等需要本机引擎；参数化 3D 建模需要 Blender。可以在引擎与工具中查看检测状态。</p>
          <button className="btn small" style={{ marginTop: 12 }} onClick={() => onSettings('engines')}>配置引擎与工具<ArrowRight size={14}/></button>
        </div>
      </div>
    </div>
  </div>
}
