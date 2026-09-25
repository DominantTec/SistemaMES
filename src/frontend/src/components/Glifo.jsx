import {
  Activity, AlertTriangle, BarChart3, Bell, CheckCircle2, ClipboardList, Cog, Crosshair, Factory, FileDown,
  FileText, Gauge, HardHat, Hourglass, MapPin, PackageSearch, Package, RefreshCw, ScanSearch, Settings, TrendingDown,
  TrendingUp, Timer, Wrench, XCircle, Zap, Clock, X, Check,
} from "lucide-react";

// Telas antigas passam emoji como "ícone" (props, textos). Este mapa troca cada emoji por um ícone de linha
// no mesmo lugar, sem reescrever a lógica das telas. Emoji desconhecido é mostrado como veio.
const MAPA = {
  "📊": BarChart3, "📈": TrendingUp, "📉": TrendingDown, "📋": ClipboardList, "📄": FileText, "📍": MapPin,
  "🏭": Factory, "⚙️": Cog, "⚙": Cog, "🔧": Wrench, "🔄": RefreshCw, "🔍": ScanSearch, "🎯": Crosshair,
  "⚡": Zap, "✅": CheckCircle2, "❌": XCircle, "🔔": Bell, "🕐": Clock, "⏳": Hourglass, "👷": HardHat,
  "📦": Package, "🔎": PackageSearch, "⚠": AlertTriangle, "⚠️": AlertTriangle, "⏱": Timer, "🛠": Settings,
  "✓": Check, "✗": X, "✕": X, "📥": FileDown, "◉": Activity, "🎚": Gauge,
};

export default function Glifo({ e, size = "1em", className = "" }) {
  const Ico = MAPA[e];
  if (!Ico) return <span className={className}>{e}</span>;
  return <Ico size={size} strokeWidth={1.75} className={"glifo " + className} aria-hidden="true" style={{ verticalAlign: "-0.14em", flex: "none" }} />;
}
