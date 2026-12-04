"""Estatísticas de pior caso e exportação de evidências (CSV, JSON e Markdown)."""

from __future__ import annotations

import csv
import json
import math
import statistics
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from m6_simulator.config import ConfigSimulador


@dataclass(frozen=True)
class ResumoEstatistico:
    """Estatísticas de uma métrica temporal em milissegundos (foco no pior caso)."""

    n: int
    minimo: float | None
    mediana: float | None
    p95: float | None
    maximo: float | None
    media: float | None


def calcular_estatisticas(valores: list[float]) -> ResumoEstatistico:
    """Calcula mínimo, mediana, p95, máximo (pior caso) e média informativa."""
    if not valores:
        return ResumoEstatistico(
            n=0,
            minimo=None,
            mediana=None,
            p95=None,
            maximo=None,
            media=None,
        )

    ordenados = sorted(valores)
    n = len(ordenados)
    indice_p95 = max(0, min(n - 1, math.ceil(0.95 * n) - 1))
    return ResumoEstatistico(
        n=n,
        minimo=round(ordenados[0], 4),
        mediana=round(statistics.median(ordenados), 4),
        p95=round(ordenados[indice_p95], 4),
        maximo=round(ordenados[-1], 4),
        media=round(statistics.fmean(ordenados), 4),
    )


@dataclass(frozen=True)
class CriterioVerificacao:
    """Critério individual avaliado para o veredito PASS/FAIL de um ensaio."""

    nome: str
    esperado: str
    observado: str
    aprovado: bool


@dataclass(frozen=True)
class AmostraEvento:
    """Linha padronizada para o CSV bruto de evidências."""

    timestamp_iso: str
    ensaio: str
    categoria: str
    enviado: str
    id_correlacao: str = ""
    estado_recebido: str = ""
    bloqueada_trip: str = ""
    rtt_udp_est_chave_ms: str = ""
    delta_batimento_ms: str = ""
    intervalo_rajada_ms: str = ""
    tentativas: str = ""
    resultado: str = ""
    observacao: str = ""


CAMPOS_CSV = [
    "timestamp_iso",
    "ensaio",
    "categoria",
    "enviado",
    "id_correlacao",
    "estado_recebido",
    "bloqueada_trip",
    "rtt_udp_est_chave_ms",
    "delta_batimento_ms",
    "intervalo_rajada_ms",
    "tentativas",
    "resultado",
    "observacao",
]


@dataclass
class ResultadoEnsaio:
    """Resultado consolidado de um ensaio formal (T-01 a T-09)."""

    codigo: str
    titulo: str
    inicio_iso: str
    fim_iso: str
    criterios: list[CriterioVerificacao] = field(default_factory=list)
    estatisticas: dict[str, ResumoEstatistico] = field(default_factory=dict)
    contadores: dict[str, Any] = field(default_factory=dict)
    observacoes: list[str] = field(default_factory=list)
    amostras: list[AmostraEvento] = field(default_factory=list)

    @property
    def aprovado(self) -> bool:
        return bool(self.criterios) and all(c.aprovado for c in self.criterios)

    @property
    def veredito(self) -> str:
        return "PASS" if self.aprovado else "FAIL"


def _fmt_num(valor: float | None) -> str:
    return "-" if valor is None else f"{valor:.3f}"


def formatar_resumo_markdown(resultado: ResultadoEnsaio, config: ConfigSimulador) -> str:
    """Formata o resumo do ensaio em Markdown pronto para conferência e TR-06 v1.1."""
    linhas = [
        f"# {resultado.codigo} — {resultado.titulo}",
        "",
        f"- **Veredito:** `{resultado.veredito}`",
        f"- **Início:** `{resultado.inicio_iso}`",
        f"- **Término:** `{resultado.fim_iso}`",
        f"- **Alvo UDP:** `{config.rede.endereco_envio[0]}:{config.rede.endereco_envio[1]}` "
        f"(escuta `{config.rede.ip_escuta}:{config.rede.porta_rx}`)",
        f"- **Dispositivo:** `idMU={config.dispositivo.id_mu}` / "
        f"`idChave={config.dispositivo.id_chave}` (`tipo_trip={config.protocolo.tipo_trip}`)",
        "",
        "> **Nota metodológica:** toda medição temporal coletada pelo simulador refere-se ao "
        "**RTT UDP até o recebimento de `EST_CHAVE`** na porta `5002` (ou ao espaçamento de envio "
        "da rajada). A latência elétrica unidirecional até `PIN_RELE` é validada no osciloscópio.",
        "",
        "## Critérios de Validação (Pior Caso)",
        "",
        "| Critério | Esperado | Observado | Status |",
        "| :--- | :--- | :--- | :---: |",
    ]
    for crit in resultado.criterios:
        status = "PASS" if crit.aprovado else "FAIL"
        linhas.append(f"| {crit.nome} | {crit.esperado} | {crit.observado} | **{status}** |")

    if resultado.estatisticas:
        linhas.extend(
            [
                "",
                "## Estatísticas Temporais (ms)",
                "",
                "| Métrica | N | Mínimo | Mediana | p95 | **Máximo (Pior Caso)** | Média (info) |",
                "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
            ]
        )
        for nome, est in resultado.estatisticas.items():
            linhas.append(
                f"| {nome} | {est.n} | {_fmt_num(est.minimo)} | {_fmt_num(est.mediana)} | "
                f"{_fmt_num(est.p95)} | **{_fmt_num(est.maximo)}** | {_fmt_num(est.media)} |"
            )

    if resultado.contadores:
        linhas.extend(["", "## Contadores", ""])
        for chave, valor in resultado.contadores.items():
            linhas.append(f"- **{chave}:** `{valor}`")

    if resultado.observacoes:
        linhas.extend(["", "## Observações", ""])
        for obs in resultado.observacoes:
            linhas.append(f"- {obs}")

    linhas.append("")
    return "\n".join(linhas)


def salvar_evidencias(resultado: ResultadoEnsaio, config: ConfigSimulador) -> Path:
    """Salva `amostras.csv`, `resumo.json` e `resumo.md` em `logs/<timestamp>_<ensaio>/`."""
    carimbo = datetime.now().strftime("%Y%m%d_%H%M%S")
    slug = resultado.codigo.lower().replace("-", "")
    pasta = config.diretorio_logs / f"{carimbo}_{slug}"
    pasta.mkdir(parents=True, exist_ok=True)

    caminho_csv = pasta / "amostras.csv"
    with caminho_csv.open("w", encoding="utf-8", newline="") as arq_csv:
        writer = csv.DictWriter(arq_csv, fieldnames=CAMPOS_CSV)
        writer.writeheader()
        for amostra in resultado.amostras:
            writer.writerow(asdict(amostra))

    resumo_dict = {
        "codigo": resultado.codigo,
        "titulo": resultado.titulo,
        "veredito": resultado.veredito,
        "inicio_iso": resultado.inicio_iso,
        "fim_iso": resultado.fim_iso,
        "configuracao": config.para_dict(),
        "criterios": [asdict(c) for c in resultado.criterios],
        "estatisticas_ms": {k: asdict(v) for k, v in resultado.estatisticas.items()},
        "contadores": resultado.contadores,
        "observacoes": resultado.observacoes,
        "total_amostras": len(resultado.amostras),
    }
    (pasta / "resumo.json").write_text(
        json.dumps(resumo_dict, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    markdown = formatar_resumo_markdown(resultado, config)
    (pasta / "resumo.md").write_text(markdown, encoding="utf-8")

    return pasta


def imprimir_resumo_console(resultado: ResultadoEnsaio, pasta_logs: Path) -> None:
    """Imprime o veredito e as estatísticas principais no terminal."""
    print()
    print("=" * 72)
    print(f" {resultado.codigo} — {resultado.titulo} | VEREDITO: {resultado.veredito}")
    print("=" * 72)
    for crit in resultado.criterios:
        marca = "PASS" if crit.aprovado else "FAIL"
        print(f"  [{marca}] {crit.nome}: observado={crit.observado} (esperado: {crit.esperado})")
    if resultado.estatisticas:
        print("-" * 72)
        for nome, est in resultado.estatisticas.items():
            print(
                f"  {nome}: n={est.n} | min={_fmt_num(est.minimo)} ms | "
                f"med={_fmt_num(est.mediana)} ms | p95={_fmt_num(est.p95)} ms | "
                f"MAX={_fmt_num(est.maximo)} ms"
            )
    if resultado.observacoes:
        print("-" * 72)
        for obs in resultado.observacoes:
            print(f"  * {obs}")
    print("-" * 72)
    print(f"  Evidências salvas em: {pasta_logs}")
    print("=" * 72)
