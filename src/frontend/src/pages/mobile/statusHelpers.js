// Mesmo mapeamento de status usado em Overview.jsx/MaquinaDetalhe.jsx, com
// paleta simplificada pra badge mobile (só cor de destaque + fundo).
export const STATUS_MAP = {
  produzindo:               { color: "#16a34a", bg: "#dcfce7", label: "Produzindo" },
  parada:                   { color: "#dc2626", bg: "#fee2e2", label: "Parada" },
  "aguardando manutentor":  { color: "#d97706", bg: "#fef3c7", label: "Ag. Manutentor" },
  "máquina em manutenção":  { color: "#7c3aed", bg: "#ede9fe", label: "Em Manutenção" },
  limpeza:                  { color: "#2563eb", bg: "#dbeafe", label: "Limpeza" },
  "passar padrão":          { color: "#0891b2", bg: "#cffafe", label: "Passar Padrão" },
  "alteração de parâmetros":{ color: "#7c3aed", bg: "#ede9fe", label: "Alt. Parâmetros" },
};

export function getStatus(raw) {
  if (!raw) return { color: "#6b7280", bg: "#f3f4f6", label: "-" };
  const key = String(raw).toLowerCase();
  for (const [k, v] of Object.entries(STATUS_MAP)) {
    if (key.includes(k)) return v;
  }
  return { color: "#6b7280", bg: "#f3f4f6", label: raw };
}

export function oeeColor(val) {
  const n = Number(val);
  if (isNaN(n)) return "#6b7280";
  if (n >= 75) return "#16a34a";
  if (n >= 50) return "#d97706";
  return "#dc2626";
}
