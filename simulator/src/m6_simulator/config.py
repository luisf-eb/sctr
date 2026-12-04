"""Carregamento e validação da configuração do simulador."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

TIPOS_TRIP_VALIDOS = ("TRIP", "100/20")
FUNCOES_PROTECAO_VALIDAS = (50, 51)


@dataclass(frozen=True)
class ConfigRede:
    ip_destino: str
    usar_broadcast_tx: bool
    porta_tx: int
    ip_escuta: str
    porta_rx: int

    @property
    def endereco_envio(self) -> tuple[str, int]:
        destino = "255.255.255.255" if self.usar_broadcast_tx else self.ip_destino
        return (destino, self.porta_tx)


@dataclass(frozen=True)
class ConfigDispositivo:
    id_mu: str
    id_chave: str
    id_mu_estranho: str
    id_chave_estranho: str


@dataclass(frozen=True)
class ConfigProtocolo:
    tipo_trip: str
    origem_m3: str
    funcao_protecao: int
    fases_padrao: tuple[str, ...]
    corrente_falta_a: float


@dataclass(frozen=True)
class ConfigTemporizacao:
    intervalo_rajada_ms: float
    pacotes_rajada_trip_inicio: int
    pacotes_rajada_trip_fim: int
    reenvios_m3_max: int
    intervalo_reenvio_m3_ms: float
    timeout_ack_ms: float
    limite_ack_ms: float
    heartbeat_nominal_ms: float
    heartbeat_tolerancia_ms: float


@dataclass(frozen=True)
class ConfigEnsaios:
    t01_resets: int
    t01_duracao_heartbeat_s: float
    t02_ciclos_alternados: int
    t02_reenvios_duplicados: int
    t04_tentativas_fechar: int
    t04_tentativas_abrir: int
    t06_pacotes_invalidos: int
    t06_intervalo_checagem_valida: int
    t06_pausa_entre_pacotes_ms: float
    t07_duracao_monitor_s: float
    t08_ciclos: int
    t08_pausa_entre_ciclos_ms: float
    t08_supervisao_s: float
    t09_disparos: int
    t09_pausa_entre_disparos_ms: float


@dataclass(frozen=True)
class ConfigSimulador:
    rede: ConfigRede
    dispositivo: ConfigDispositivo
    protocolo: ConfigProtocolo
    temporizacao: ConfigTemporizacao
    ensaios: ConfigEnsaios
    diretorio_logs: Path
    arquivo_origem: Path

    def para_dict(self) -> dict[str, Any]:
        dados = asdict(self)
        dados["diretorio_logs"] = str(self.diretorio_logs)
        dados["arquivo_origem"] = str(self.arquivo_origem)
        dados["protocolo"]["fases_padrao"] = list(self.protocolo.fases_padrao)
        return dados


def _mesclar_dicts(base: dict[str, Any], sobrescrita: dict[str, Any]) -> dict[str, Any]:
    resultado = dict(base)
    for chave, valor in sobrescrita.items():
        if isinstance(valor, dict) and isinstance(resultado.get(chave), dict):
            resultado[chave] = _mesclar_dicts(resultado[chave], valor)
        else:
            resultado[chave] = valor
    return resultado


def localizar_raiz_simulador() -> Path:
    """Encontra o diretório raiz de `simulator/` contendo `config.example.json`."""
    candidatos = [
        Path.cwd(),
        Path(__file__).resolve().parents[2],
    ]
    for pasta in candidatos:
        if (pasta / "config.example.json").is_file() or (pasta / "config.local.json").is_file():
            return pasta
    raise FileNotFoundError(
        "Não foi encontrado 'config.example.json' nem 'config.local.json'. "
        "Execute o comando a partir da pasta 'simulator/'."
    )


def _validar_porta(valor: int, nome: str) -> None:
    if not isinstance(valor, int) or isinstance(valor, bool) or not (1 <= valor <= 65535):
        raise ValueError(f"Configuração inválida em '{nome}': porta deve estar entre 1 e 65535.")


def _validar_positivo(valor: int | float, nome: str, *, permitir_zero: bool = False) -> None:
    invalido = isinstance(valor, bool) or not isinstance(valor, (int, float))
    if invalido or (valor < 0 if permitir_zero else valor <= 0):
        condicao = ">= 0" if permitir_zero else "> 0"
        raise ValueError(f"Configuração inválida em '{nome}': deve ser {condicao}.")


def carregar_configuracao(diretorio_base: Path | None = None) -> ConfigSimulador:
    """Carrega `config.example.json` e aplica sobrescritas de `config.local.json` se existir."""
    raiz = diretorio_base or localizar_raiz_simulador()
    caminho_exemplo = raiz / "config.example.json"
    caminho_local = raiz / "config.local.json"

    dados: dict[str, Any] = {}
    if caminho_exemplo.is_file():
        dados = json.loads(caminho_exemplo.read_text(encoding="utf-8"))

    arquivo_origem = caminho_exemplo
    if caminho_local.is_file():
        sobrescrita = json.loads(caminho_local.read_text(encoding="utf-8"))
        dados = _mesclar_dicts(dados, sobrescrita)
        arquivo_origem = caminho_local
    elif not caminho_exemplo.is_file():
        raise FileNotFoundError(
            f"Nenhum arquivo de configuração encontrado em '{raiz}' "
            "(esperado 'config.local.json' ou 'config.example.json')."
        )

    rede_raw = dados["rede"]
    disp_raw = dados["dispositivo"]
    proto_raw = dados["protocolo"]
    temp_raw = dados["temporizacao"]
    ens_raw = dados["ensaios"]
    logs_raw = dados["logs"]

    rede = ConfigRede(
        ip_destino=str(rede_raw["ip_destino"]).strip(),
        usar_broadcast_tx=bool(rede_raw["usar_broadcast_tx"]),
        porta_tx=int(rede_raw["porta_tx"]),
        ip_escuta=str(rede_raw["ip_escuta"]).strip(),
        porta_rx=int(rede_raw["porta_rx"]),
    )
    _validar_porta(rede.porta_tx, "rede.porta_tx")
    _validar_porta(rede.porta_rx, "rede.porta_rx")
    if not rede.ip_destino:
        raise ValueError("Configuração inválida em 'rede.ip_destino': não pode ser vazio.")

    dispositivo = ConfigDispositivo(
        id_mu=str(disp_raw["id_mu"]).strip(),
        id_chave=str(disp_raw["id_chave"]).strip(),
        id_mu_estranho=str(disp_raw["id_mu_estranho"]).strip(),
        id_chave_estranho=str(disp_raw["id_chave_estranho"]).strip(),
    )
    if not dispositivo.id_mu or not dispositivo.id_chave:
        raise ValueError("'dispositivo.id_mu' e 'dispositivo.id_chave' não podem ser vazios.")

    tipo_trip = str(proto_raw["tipo_trip"]).strip()
    if tipo_trip not in TIPOS_TRIP_VALIDOS:
        raise ValueError(
            f"Configuração inválida em 'protocolo.tipo_trip': '{tipo_trip}'. "
            f"Valores aceitos: {', '.join(TIPOS_TRIP_VALIDOS)}."
        )
    funcao = int(proto_raw["funcao_protecao"])
    if funcao not in FUNCOES_PROTECAO_VALIDAS:
        raise ValueError(
            f"Configuração inválida em 'protocolo.funcao_protecao': {funcao}. Use 50 ou 51."
        )
    protocolo = ConfigProtocolo(
        tipo_trip=tipo_trip,
        origem_m3=str(proto_raw["origem_m3"]).strip(),
        funcao_protecao=funcao,
        fases_padrao=tuple(str(f) for f in proto_raw["fases_padrao"]),
        corrente_falta_a=float(proto_raw["corrente_falta_a"]),
    )

    temporizacao = ConfigTemporizacao(
        intervalo_rajada_ms=float(temp_raw["intervalo_rajada_ms"]),
        pacotes_rajada_trip_inicio=int(temp_raw["pacotes_rajada_trip_inicio"]),
        pacotes_rajada_trip_fim=int(temp_raw["pacotes_rajada_trip_fim"]),
        reenvios_m3_max=int(temp_raw["reenvios_m3_max"]),
        intervalo_reenvio_m3_ms=float(temp_raw["intervalo_reenvio_m3_ms"]),
        timeout_ack_ms=float(temp_raw["timeout_ack_ms"]),
        limite_ack_ms=float(temp_raw["limite_ack_ms"]),
        heartbeat_nominal_ms=float(temp_raw["heartbeat_nominal_ms"]),
        heartbeat_tolerancia_ms=float(temp_raw["heartbeat_tolerancia_ms"]),
    )
    _validar_positivo(
        temporizacao.intervalo_rajada_ms,
        "temporizacao.intervalo_rajada_ms",
        permitir_zero=True,
    )
    _validar_positivo(
        temporizacao.pacotes_rajada_trip_inicio,
        "temporizacao.pacotes_rajada_trip_inicio",
    )
    _validar_positivo(
        temporizacao.pacotes_rajada_trip_fim,
        "temporizacao.pacotes_rajada_trip_fim",
    )
    _validar_positivo(temporizacao.reenvios_m3_max, "temporizacao.reenvios_m3_max")
    _validar_positivo(temporizacao.intervalo_reenvio_m3_ms, "temporizacao.intervalo_reenvio_m3_ms")
    _validar_positivo(temporizacao.timeout_ack_ms, "temporizacao.timeout_ack_ms")
    _validar_positivo(temporizacao.limite_ack_ms, "temporizacao.limite_ack_ms")
    _validar_positivo(temporizacao.heartbeat_nominal_ms, "temporizacao.heartbeat_nominal_ms")
    _validar_positivo(
        temporizacao.heartbeat_tolerancia_ms,
        "temporizacao.heartbeat_tolerancia_ms",
        permitir_zero=True,
    )

    ensaios = ConfigEnsaios(
        t01_resets=int(ens_raw["t01_resets"]),
        t01_duracao_heartbeat_s=float(ens_raw["t01_duracao_heartbeat_s"]),
        t02_ciclos_alternados=int(ens_raw["t02_ciclos_alternados"]),
        t02_reenvios_duplicados=int(ens_raw["t02_reenvios_duplicados"]),
        t04_tentativas_fechar=int(ens_raw["t04_tentativas_fechar"]),
        t04_tentativas_abrir=int(ens_raw["t04_tentativas_abrir"]),
        t06_pacotes_invalidos=int(ens_raw["t06_pacotes_invalidos"]),
        t06_intervalo_checagem_valida=int(ens_raw["t06_intervalo_checagem_valida"]),
        t06_pausa_entre_pacotes_ms=float(ens_raw["t06_pausa_entre_pacotes_ms"]),
        t07_duracao_monitor_s=float(ens_raw["t07_duracao_monitor_s"]),
        t08_ciclos=int(ens_raw["t08_ciclos"]),
        t08_pausa_entre_ciclos_ms=float(ens_raw["t08_pausa_entre_ciclos_ms"]),
        t08_supervisao_s=float(ens_raw["t08_supervisao_s"]),
        t09_disparos=int(ens_raw["t09_disparos"]),
        t09_pausa_entre_disparos_ms=float(ens_raw["t09_pausa_entre_disparos_ms"]),
    )
    _validar_positivo(ensaios.t01_resets, "ensaios.t01_resets")
    _validar_positivo(ensaios.t01_duracao_heartbeat_s, "ensaios.t01_duracao_heartbeat_s")
    _validar_positivo(ensaios.t02_ciclos_alternados, "ensaios.t02_ciclos_alternados")
    _validar_positivo(ensaios.t02_reenvios_duplicados, "ensaios.t02_reenvios_duplicados")
    _validar_positivo(ensaios.t04_tentativas_fechar, "ensaios.t04_tentativas_fechar")
    _validar_positivo(ensaios.t04_tentativas_abrir, "ensaios.t04_tentativas_abrir")
    _validar_positivo(ensaios.t06_pacotes_invalidos, "ensaios.t06_pacotes_invalidos")
    _validar_positivo(
        ensaios.t06_intervalo_checagem_valida,
        "ensaios.t06_intervalo_checagem_valida",
    )
    _validar_positivo(
        ensaios.t06_pausa_entre_pacotes_ms,
        "ensaios.t06_pausa_entre_pacotes_ms",
        permitir_zero=True,
    )
    _validar_positivo(ensaios.t07_duracao_monitor_s, "ensaios.t07_duracao_monitor_s")
    _validar_positivo(ensaios.t08_ciclos, "ensaios.t08_ciclos")
    _validar_positivo(
        ensaios.t08_pausa_entre_ciclos_ms,
        "ensaios.t08_pausa_entre_ciclos_ms",
        permitir_zero=True,
    )
    _validar_positivo(
        ensaios.t08_supervisao_s,
        "ensaios.t08_supervisao_s",
        permitir_zero=True,
    )
    _validar_positivo(ensaios.t09_disparos, "ensaios.t09_disparos")
    _validar_positivo(
        ensaios.t09_pausa_entre_disparos_ms,
        "ensaios.t09_pausa_entre_disparos_ms",
        permitir_zero=True,
    )

    dir_logs = Path(str(logs_raw["diretorio"]))
    if not dir_logs.is_absolute():
        dir_logs = (raiz / dir_logs).resolve()

    return ConfigSimulador(
        rede=rede,
        dispositivo=dispositivo,
        protocolo=protocolo,
        temporizacao=temporizacao,
        ensaios=ensaios,
        diretorio_logs=dir_logs,
        arquivo_origem=arquivo_origem.resolve(),
    )
