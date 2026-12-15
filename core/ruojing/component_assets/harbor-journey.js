import { mountHeroProfile, mountRelicDraft, mountBattleHud } from './ruojing-ui.js'

// The host provides party data, seeded choices, combat rules and persistence.
export function mountHarborJourney(root, { profile = {}, draft = {}, battleOptions }) {
  if (typeof battleOptions !== 'function') throw new TypeError('请提供 battleOptions(hero, relicId)')
  const shell = document.createElement('div')
  shell.style.cssText = 'width:100%;height:100%;display:grid;grid-template-rows:minmax(0,1fr) auto'
  const stage = document.createElement('div')
  stage.style.cssText = 'min-width:0;min-height:0;overflow:auto'
  const depart = document.createElement('button')
  depart.type = 'button'
  depart.dataset.key = 'depart'
  depart.style.cssText = 'min-height:48px;border:0;color:#ffeac0;background:#1b223d;font:600 16px system-ui;cursor:pointer'
  depart.textContent = draft.chosenId ? '选用当前角色 · 继续战斗' : '选用当前角色 · 前往祝福'
  shell.append(stage, depart)
  root.replaceChildren(shell)
  let panel = mountHeroProfile(stage, profile)
  let phase = 'profile', hero, relicId

  function beginBattle(id) {
    if (phase !== 'draft') return false
    const options = battleOptions(hero, id)
    if (phase !== 'draft') return false
    relicId = id
    phase = 'battle'
    panel.destroy()
    panel = mountBattleHud(stage, {
      heroId: hero.id, name: hero.name, avatar: hero.avatar, level: hero.level,
      health: hero.hp, maxHealth: hero.hp, ...options,
    })
  }

  depart.addEventListener('click', () => {
    if (phase !== 'profile') return
    const party = panel.state()
    hero = party.heroes.find(item => item.id === party.activeId)
    if (!hero) return
    depart.remove()
    phase = 'draft'
    // Restoring a saved blessing must not grant its reward a second time.
    if (draft.chosenId) return beginBattle(draft.chosenId)
    panel.destroy()
    panel = mountRelicDraft(stage, { ...draft, onChoose(id, round) {
      if (draft.onChoose?.(id, round) === false) return false
      return beginBattle(id)
    } })
  })
  return {
    state: () => ({ phase, heroId: hero?.id, relicId }),
    update(patch) {
      if (phase === 'draft' && patch?.chosenId) return beginBattle(patch.chosenId)
      if (phase !== 'closed') panel.update(patch)
    },
    destroy() {
      phase = 'closed'
      panel.destroy()
      shell.remove()
    },
  }
}
