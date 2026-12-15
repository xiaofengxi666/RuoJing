import { mountTidelineCrew } from './ruojing-ui.js'

// Loaded only in a new copy of Tideline. The host stays paused until selection.
export function addCrewDialog(menus, state, cap, select) {
  const open = document.createElement('button')
  open.type = 'button'
  open.id = 'crew-profile'
  open.className = 'setting'
  open.textContent = '队员档案 · 查看范围与选用'
  menus.prepend(open)
  open.addEventListener('click', () => {
    const dialog = document.createElement('dialog')
    dialog.setAttribute('aria-label', '队员档案')
    dialog.style.cssText = 'padding:0;border:0;border-radius:12px;background:#102335;color:#ecfaff;width:min(96vw,880px);max-width:none;max-height:96dvh;touch-action:pan-y'
    const back = document.createElement('button')
    back.type = 'button'
    back.id = 'crew-back'
    back.textContent = '‹ 返回作战设置'
    back.style.cssText = 'min-height:44px;padding:0 16px;color:inherit;font-size:15px'
    back.onclick = () => dialog.close()
    const root = document.createElement('div')
    root.style.height = 'clamp(480px, calc(96dvh - 44px), 565px)'
    dialog.append(back, root)
    document.body.append(dialog)
    const available = state.crew.length >= cap ? [] : state.cool.flatMap((cool, id) =>
      !cool && !state.crew.some(unit => unit.id === id) ? [id] : [])
    const crew = mountTidelineCrew(root, {
      activeId: available[0] ?? 0, budget: state.dp, available,
      onChoose(id, dir) {
        dialog.close()
        select(id, dir)
      },
    })
    dialog.addEventListener('keydown', event => event.stopPropagation())
    dialog.addEventListener('close', () => {
      crew.destroy()
      dialog.remove()
    }, { once: true })
    dialog.showModal()
  })
}
