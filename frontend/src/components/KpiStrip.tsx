import { KpiTile, type KpiTileProps } from './KpiTile'

// Faixa de indicadores do padrão de painel (regra 3): 2×2 no celular, 4 lado
// a lado no computador. O título é só para leitor de tela; cada cartão já diz
// o que mede.
export function KpiStrip({ id, heading, tiles }: { id: string; heading: string; tiles: readonly KpiTileProps[] }) {
  return (
    <section aria-labelledby={id}>
      <h2 id={id} className="sr-only">
        {heading}
      </h2>
      <ul className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
        {tiles.map((tile) => (
          <li key={tile.label} className="min-w-0">
            <KpiTile {...tile} />
          </li>
        ))}
      </ul>
    </section>
  )
}
