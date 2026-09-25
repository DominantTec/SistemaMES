import { useState } from "react";
import { Page, Tabs } from "../ui";
import { useAuth } from "../../context/AuthContext";
import Ordens from "./Ordens";
import Mrp from "./Mrp";
import Programacao from "./Programacao";

export default function Planejamento() {
  const { temPermissao } = useAuth();
  const pode = temPermissao("pcp:gerenciar");
  const [aba, setAba] = useState("programacao");
  return (
    <Page titulo="Planejamento e Controle da Produção" sub="MRP, ordens de produção e programação de capacidade finita — do pedido ao chão de fábrica.">
      <Tabs ativa={aba} onChange={setAba} abas={[{ id: "programacao", rotulo: "Programação" }, { id: "ordens", rotulo: "Ordens de produção" }, { id: "mrp", rotulo: "MRP" }]} />
      {aba === "programacao" && <Programacao pode={pode} />}
      {aba === "ordens" && <Ordens pode={pode} />}
      {aba === "mrp" && <Mrp pode={pode} />}
    </Page>
  );
}
