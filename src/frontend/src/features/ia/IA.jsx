import { useState } from "react";
import { Page, Tabs } from "../ui";
import { useAuth } from "../../context/AuthContext";
import Assistente from "./Assistente";
import { Acoes, Agentes } from "./AcoesEAgentes";

export default function IA() {
  const { temPermissao } = useAuth();
  const [aba, setAba] = useState("assistente");
  const abas = [{ id: "assistente", rotulo: "Assistente" }, { id: "acoes", rotulo: "Ações propostas" }, ...(temPermissao("ia:ver") ? [{ id: "agentes", rotulo: "Agentes e autonomia" }] : [])];
  return (
    <Page titulo="Inteligência Artificial" sub="Agentes que conhecem a produção: consultam o sistema, simulam no gêmeo digital, preveem e propõem — você decide.">
      <Tabs ativa={aba} onChange={setAba} abas={abas} />
      {aba === "assistente" && <Assistente />}
      {aba === "acoes" && <Acoes />}
      {aba === "agentes" && <Agentes />}
    </Page>
  );
}
