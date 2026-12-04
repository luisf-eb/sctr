"""Contratos JSON/UDP do Módulo 6 (TRIP 101/1, CMD_CHAVE 103/2 e EST_CHAVE 103/1)."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any

ESTADOS_TRIP_VALIDOS = ("INICIO", "FIM")
ACOES_CMD_VALIDAS = ("ABRIR", "FECHAR")
ESTADOS_FISICOS_VALIDOS = ("ABERTA", "FECHADA")
TIPOS_TRIP_VALIDOS = ("TRIP", "100/20")


def timestamp_ms_atual() -> int:
    """Retorna o instante atual em milissegundos (época Unix)."""
    return int(time.time() * 1000)


def montar_trip(
    *,
    id_evento: int,
    id_mu: str,
    estado: str,
    tipo: str = "TRIP",
    funcao: int = 50,
    fases: tuple[str, ...] | list[str] = ("A",),
    corrente: float = 15.4,
    timestamp_ms: int | None = None,
) -> dict[str, Any]:
    """Monta o pacote 101/1 (Disparo de Proteção / TRIP) do Módulo 2."""
    if estado not in ESTADOS_TRIP_VALIDOS:
        raise ValueError(f"Estado de TRIP inválido: '{estado}'. Use INICIO ou FIM.")
    if tipo not in TIPOS_TRIP_VALIDOS:
        raise ValueError(f"Tipo de TRIP inválido: '{tipo}'. Use TRIP ou 100/20.")

    return {
        "tipo": tipo,
        "idEvento": int(id_evento),
        "idMU": id_mu,
        "funcao": int(funcao),
        "fases": list(fases),
        "corrente": float(corrente),
        "estado": estado,
        "timestampMs": timestamp_ms_atual() if timestamp_ms is None else int(timestamp_ms),
    }


def montar_cmd_chave(
    *,
    id_chave: str,
    acao: str,
    id_requisicao: int,
    origem: str = "MODULO3",
    timestamp_ms: int | None = None,
) -> dict[str, Any]:
    """Monta o pacote 103/2 (Manobra Manual / CMD_CHAVE) do Módulo 3."""
    if acao not in ACOES_CMD_VALIDAS:
        raise ValueError(f"Ação de CMD_CHAVE inválida: '{acao}'. Use ABRIR ou FECHAR.")

    return {
        "tipo": "CMD_CHAVE",
        "origem": origem,
        "idChave": id_chave,
        "acao": acao,
        "idRequisicao": int(id_requisicao),
        "timestampMs": timestamp_ms_atual() if timestamp_ms is None else int(timestamp_ms),
    }


def serializar_pacote(payload: dict[str, Any]) -> bytes:
    """Serializa um dicionário de contrato em JSON UTF-8 compacto."""
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


@dataclass(frozen=True)
class EstadoChaveRecebido:
    """Representação validada de um pacote EST_CHAVE (103/1) recebido via UDP."""

    tipo: str
    id_chave: str
    estado: str
    bloqueada_trip: bool | None
    id_requisicao: int
    timestamp_ms: int
    ip_origem: str
    porta_origem: int
    recebido_ns: int
    recebido_iso: str
    tamanho_bytes: int
    payload_bruto: str


def _eh_inteiro_estrito(valor: Any) -> bool:
    return isinstance(valor, int) and not isinstance(valor, bool)


def validar_est_chave(
    dados: bytes,
    *,
    ip_origem: str,
    porta_origem: int,
    recebido_ns: int,
    recebido_iso: str,
) -> tuple[EstadoChaveRecebido | None, str | None]:
    """Valida um datagrama UDP segundo o contrato EST_CHAVE (103/1) do TR-06."""
    try:
        texto = dados.decode("utf-8")
    except UnicodeDecodeError as exc:
        return None, f"UTF-8 inválido: {exc}"

    try:
        obj = json.loads(texto)
    except json.JSONDecodeError as exc:
        return None, f"JSON malformado: {exc.msg}"

    if not isinstance(obj, dict):
        return None, "Payload JSON não é um objeto."

    tipo = obj.get("tipo")
    if tipo != "EST_CHAVE":
        return None, f"Campo 'tipo' inesperado: {tipo!r}"

    id_chave = obj.get("idChave")
    if not isinstance(id_chave, str) or not id_chave.strip():
        return None, f"Campo 'idChave' inválido: {id_chave!r}"

    estado = obj.get("estado")
    if estado not in ESTADOS_FISICOS_VALIDOS:
        return None, f"Campo 'estado' inválido: {estado!r}"

    bloqueada_raw = obj.get("bloqueadaTrip")
    if bloqueada_raw is not None and not isinstance(bloqueada_raw, bool):
        return None, f"Campo 'bloqueadaTrip' deve ser booleano: {bloqueada_raw!r}"

    id_req = obj.get("idRequisicao")
    if not _eh_inteiro_estrito(id_req):
        return None, f"Campo 'idRequisicao' deve ser inteiro: {id_req!r}"

    ts_ms = obj.get("timestampMs")
    if not _eh_inteiro_estrito(ts_ms):
        return None, f"Campo 'timestampMs' deve ser inteiro: {ts_ms!r}"

    pacote = EstadoChaveRecebido(
        tipo=tipo,
        id_chave=id_chave,
        estado=estado,
        bloqueada_trip=bloqueada_raw,
        id_requisicao=id_req,
        timestamp_ms=ts_ms,
        ip_origem=ip_origem,
        porta_origem=porta_origem,
        recebido_ns=recebido_ns,
        recebido_iso=recebido_iso,
        tamanho_bytes=len(dados),
        payload_bruto=texto,
    )
    return pacote, None


def gerar_corpus_malformado(
    total: int,
    *,
    id_mu_local: str,
    id_chave_local: str,
    id_mu_estranho: str,
    id_chave_estranho: str,
    tipo_trip: str = "TRIP",
) -> list[tuple[str, bytes]]:
    """Gera o conjunto de pacotes inválidos e de outros dispositivos para o ensaio T-06."""
    payload_grande = serializar_pacote(
        {
            "tipo": "CMD_CHAVE",
            "origem": "MODULO3",
            "idChave": id_chave_local,
            "acao": "FECHAR",
            "idRequisicao": 9999,
            "timestampMs": 0,
            "enchimento": "X" * 600,
        }
    )

    modelos: list[tuple[str, bytes]] = [
        ("json_truncado", f'{{"tipo":"CMD_CHAVE","idChave":"{id_chave_local}"'.encode()),
        ("utf8_invalido", b'\xff\xfe\xfd{"tipo":"TRIP"}'),
        ("payload_acima_512b", payload_grande),
        ("campos_ausentes_trip", serializar_pacote({"tipo": tipo_trip, "idMU": id_mu_local})),
        (
            "campos_ausentes_cmd",
            serializar_pacote({"tipo": "CMD_CHAVE", "idChave": id_chave_local}),
        ),
        (
            "tipos_errados",
            serializar_pacote({"tipo": tipo_trip, "idEvento": "abc", "idMU": 123, "estado": True}),
        ),
        (
            "acao_desconhecida",
            serializar_pacote(
                {
                    "tipo": "CMD_CHAVE",
                    "origem": "MODULO3",
                    "idChave": id_chave_local,
                    "acao": "INVALIDA",
                    "idRequisicao": 8888,
                    "timestampMs": 0,
                }
            ),
        ),
        (
            "tipo_desconhecido",
            serializar_pacote({"tipo": "DESCONHECIDO", "idChave": id_chave_local}),
        ),
        (
            "trip_outra_mu",
            serializar_pacote(
                montar_trip(
                    id_evento=7001,
                    id_mu=id_mu_estranho,
                    estado="INICIO",
                    tipo=tipo_trip,
                    timestamp_ms=0,
                )
            ),
        ),
        (
            "cmd_outra_chave",
            serializar_pacote(
                montar_cmd_chave(
                    id_chave=id_chave_estranho,
                    acao="FECHAR",
                    id_requisicao=7002,
                    timestamp_ms=0,
                )
            ),
        ),
    ]

    corpus: list[tuple[str, bytes]] = []
    for indice in range(total):
        categoria, payload = modelos[indice % len(modelos)]
        corpus.append((categoria, payload))
    return corpus
