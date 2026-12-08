import type { DesignDoc, DesignEditor } from '../../canvas-design'
import { newId } from '../../canvas'

export default function DesignGames({ doc, id, mutate }: { doc: DesignDoc; id: string; mutate: DesignEditor }) {
  const games = doc.nodes.filter((n) => n.type === 'game')
  if (!games.length) return null
  return (
    <fieldset>
      <legend>用于游戏</legend>
      {games.map((game) => {
        const matches = (e: DesignDoc['edges'][number]) =>
          e.from === id && e.to === game.id && e.kind !== 'dependency'
        return (
          <label className="cv-quest-game" key={game.id}>
            <input
              type="checkbox"
              checked={doc.edges.some(matches)}
              onChange={(e) => {
                const include = e.target.checked
                mutate((d) => ({
                  ...d,
                  edges: include
                    ? d.edges.some(matches)
                      ? d.edges
                      : [...d.edges, { id: newId('e'), from: id, to: game.id, kind: 'influence' }]
                    : d.edges.filter((edge) => !matches(edge))
                }))
              }}
            />
            {game.name}
          </label>
        )
      })}
    </fieldset>
  )
}
