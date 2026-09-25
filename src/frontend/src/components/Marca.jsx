import { getBranding } from "../services/branding";

// Marca padrão do produto (usada quando a instalação não define um logo próprio):
// um "nó" de circuito (Dominant) com um ponto de sinal âmbar (Automatic).
export function MarcaIcone({ tamanho = 32 }) {
  return (
    <svg width={tamanho} height={tamanho} viewBox="0 0 32 32" role="img" aria-label="PCP" className="marca-svg">
      <rect x="1" y="1" width="30" height="30" rx="6" fill="#0F2038" stroke="#29ABF2" strokeOpacity=".55" />
      <path d="M7 21h6l3-7 3 7h6" fill="none" stroke="#29ABF2" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M7 11h4" stroke="#1E40D8" strokeWidth="1.8" strokeLinecap="round" />
      <circle cx="24" cy="11" r="2.6" fill="#F5B700" />
    </svg>
  );
}

// Logo + nome, respeitando o branding por instalação (logoUrl / ícone / nome).
export default function Marca({ tamanho = 32, comNome = true, className = "" }) {
  const b = getBranding();
  return (
    <div className={"marca " + className}>
      {b.logoUrl
        ? <img className="marca-img" src={b.logoUrl} alt={b.nome} style={{ height: tamanho + 4 }} />
        : (
          <>
            <MarcaIcone tamanho={tamanho} />
            {comNome && <span className="marca-nome">{b.nome}</span>}
          </>
        )}
    </div>
  );
}
